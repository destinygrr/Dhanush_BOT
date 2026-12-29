# ============================================================
# DHANUSH BOT — dhanush_bot.py
# Main Orchestrator — Entry Point
# ============================================================

import os
import sys
import time
import logging
import schedule
from datetime import datetime, time as dtime

import pytz
import holidays

from config import (
    INDEX_SYMBOL,
    MARKET_OPEN, MARKET_CLOSE,
    STRIKE_STEP, LOT_SIZE, JOURNAL_FILE
)
from oi_detector     import OIVelocityDetector
from strategy        import SignalEngine
from upstox_ws       import UpstoxWebSocket
from paper_trader    import PaperTrader
from journal         import TradeJournal
from instruments     import InstrumentMaster
import telegram_bot  as tg

# ─── Logging Setup ───────────────────────────────────────────
logging.basicConfig(
    level    = logging.INFO,
    format   = "%(asctime)s | %(name)s | %(levelname)s | %(message)s",
    handlers = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("dhanush_bot.log")
    ]
)
logger = logging.getLogger("DhanushBOT.Main")

IST = pytz.timezone("Asia/Kolkata")


# ─── Helpers ─────────────────────────────────────────────────

def get_atm_strike(spot: float) -> int:
    return int(round(spot / STRIKE_STEP) * STRIKE_STEP)


def is_market_holiday() -> bool:
    nse_holidays = holidays.India(years=datetime.now().year)
    return datetime.now(IST).date() in nse_holidays


def is_market_hours() -> bool:
    now     = datetime.now(IST).time()
    open_t  = dtime(9, 20)
    close_t = dtime(15, 15)
    return open_t <= now <= close_t


# ─── Global State ────────────────────────────────────────────
ws_client         = None
paper_trader      = None
signal_engine     = None
journal           = None
instrument_master = None
symbol_map        = {}     # "CE" → instrument_key, "PE" → instrument_key
_trail_notified   = False
_blocked_alert_key = None  # key of the last blocked entry we sent an alert for


# ─── WebSocket Callbacks ──────────────────────────────────────

def on_tick(symbol: str, ltp: float, oi: int, greeks: dict):
    """
    Called on every WebSocket tick.
    - Feeds OI into OI velocity detector
    - Feeds live Greeks directly into strategy filter
    - Checks SL/Trail SL for open position
    """
    # Feed OI into OI detector (for all subscribed option strikes)
    if ws_client.spot_price > 0:
        atm = get_atm_strike(ws_client.spot_price)
        for opt_type, instr_key in symbol_map.items():
            if instr_key == symbol:
                signal_engine.feed_oi(atm, opt_type, oi)

    # Process tick for open position
    if paper_trader and paper_trader.open_position:
        pos = paper_trader.open_position
        for opt_type, instr_key in symbol_map.items():
            if (
                instr_key == symbol
                and opt_type == pos.option_type
            ):
                # Exit fill price = highest bid from 5 levels
                current_price = ws_client.get_best_bid(symbol) or ltp
                closed = paper_trader.process_tick(current_price, symbol)
                if closed:
                    logger.info("[MAIN] Position closed via SL/Trail SL.")


def on_depth(symbol: str, bids: list, asks: list):
    """Called on each order book depth update."""
    best_bid = bids[0]["price"] if bids else 0
    best_ask = asks[0]["price"] if asks else 0
    logger.debug(
        f"[DEPTH] {symbol} | "
        f"BestBid=₹{best_bid} BestAsk=₹{best_ask} | "
        f"Bids={len(bids)} Asks={len(asks)}"
    )


# ─── Main Strategy Scan (every 1 min) ────────────────────────

def strategy_scan():
    """
    1. Check market hours
    2. Get live Nifty spot from WebSocket
    3. Build ATM strike + subscribe options if not already
    4. Call signal_engine.evaluate() with ws_client (live Greeks inside)
    5. Enter paper trade if signal generated
    """
    global symbol_map

    if not is_market_hours():
        return
    if is_market_holiday():
        logger.info("[MAIN] Market holiday — skipping scan.")
        return

    # Live Nifty spot from WebSocket
    spot = ws_client.spot_price
    if spot == 0:
        logger.warning("[MAIN] Nifty spot = 0. Waiting for WS data...")
        return

    atm = get_atm_strike(spot)
    today = datetime.now(IST).date()
    instrument_master.refresh_if_needed(today)
    expiry_str, is_expiry_day, days_to_expiry, expiry_date = \
        instrument_master.get_expiry_info(today)

    logger.info(
        f"[SCAN] Spot={spot} | ATM={atm} | "
        f"Expiry={expiry_str} | DTE={days_to_expiry} | "
        f"ExpiryDay={is_expiry_day}"
    )

    # ── Look up real instrument keys (ATM & ATM ± 2 strikes) ─
    ce_key = instrument_master.get_key(atm, "CE", expiry_date)
    pe_key = instrument_master.get_key(atm, "PE", expiry_date)
    if not ce_key or not pe_key:
        logger.warning(
            f"[SCAN] No instrument key for ATM {atm} {expiry_str} in master."
        )
        return
    symbol_map = {"CE": ce_key, "PE": pe_key}

    all_keys = [INDEX_SYMBOL]
    for offset in range(-2, 3):
        s = atm + (offset * STRIKE_STEP)
        for opt_type in ("CE", "PE"):
            key = instrument_master.get_key(s, opt_type, expiry_date)
            if key:
                all_keys.append(key)
    ws_client.subscribe(all_keys)

    # ── Get live Bid/Ask from WebSocket ───────────────────────
    ce_ask = ws_client.get_best_ask(ce_key)
    pe_ask = ws_client.get_best_ask(pe_key)

    if ce_ask == 0 or pe_ask == 0:
        logger.info("[SCAN] Waiting for option prices from WebSocket...")
        return

    # ── Evaluate Strategy ─────────────────────────────────────
    # Greeks come from ws_client.get_greeks() inside signal_engine
    signal = signal_engine.evaluate(
        spot      = spot,
        ws_client = ws_client,
        ce_symbol = ce_key,
        pe_symbol = pe_key
    )

    global _blocked_alert_key

    logger.info(f"[SIGNAL] {signal['signal']} | {signal.get('reason', '')}")

    # ── Guard Checks ──────────────────────────────────────────
    if signal["signal"] == "NO_SIGNAL":
        if signal.get("blocked_by_greeks"):
            # Alert once per blocked entry (same ATM + same OI triggers).
            oi_data = signal.get("oi_data", []) or []
            key = (
                atm,
                expiry_str,
                tuple(sorted((s.get("strike"), s.get("type")) for s in oi_data))
            )
            if key != _blocked_alert_key:
                _blocked_alert_key = key
                details = {
                    "strike":   signal.get("strike"),
                    "expiry":   expiry_str,
                    "spot":     spot,
                    "reason":   signal.get("reason", ""),
                    "greeks_ce": signal.get("greeks_ce", {}),
                    "greeks_pe": signal.get("greeks_pe", {}),
                    "oi_data":  oi_data
                }
                tg.alert_greeks_blocked(details)
        else:
            # No OI trigger now: reset so the next blocked entry alerts again.
            _blocked_alert_key = None
        return
    if paper_trader.open_position is not None:
        logger.info("[MAIN] Signal received but position already open.")
        return
    if paper_trader.trades_today >= 2:
        logger.info("[MAIN] Max 2 trades/day reached.")
        return
    if datetime.now(IST).time() >= dtime(14, 30):
        logger.info("[MAIN] No new entries after 14:30.")
        return

    # A real signal passed the filter: reset blocked-alert tracking.
    _blocked_alert_key = None

    # ── Execute Paper Trade ───────────────────────────────────
    if signal["signal"] == "BUY_CE":
        entry_price = ws_client.get_best_ask(ce_key)   # Lowest Ask fill
        greeks      = signal.get("greeks", {})
        paper_trader.enter_trade(
            option_type   = "CE",
            strike        = atm,
            expiry        = expiry_str,
            entry_price   = entry_price,
            greeks        = greeks,          # ← Live Upstox Greeks
            iv            = greeks.get("iv", 0),
            spot          = spot,
            oi_signal     = "PE_OI_SURGE",
            reason        = signal.get("reason", ""),
            is_expiry_day = is_expiry_day
        )

    elif signal["signal"] == "BUY_PE":
        entry_price = ws_client.get_best_ask(pe_key)   # Lowest Ask fill
        greeks      = signal.get("greeks", {})
        paper_trader.enter_trade(
            option_type   = "PE",
            strike        = atm,
            expiry        = expiry_str,
            entry_price   = entry_price,
            greeks        = greeks,          # ← Live Upstox Greeks
            iv            = greeks.get("iv", 0),
            spot          = spot,
            oi_signal     = "CE_OI_SURGE",
            reason        = signal.get("reason", ""),
            is_expiry_day = is_expiry_day
        )


# ─── EOD Routine ─────────────────────────────────────────────

def eod_routine():
    """Run at 15:15 IST — close all positions + send EOD summary."""
    logger.info("[EOD] Running EOD routine...")

    if paper_trader.open_position:
        pos     = paper_trader.open_position
        opt_key = symbol_map.get(pos.option_type, "")
        exit_px = ws_client.get_best_bid(opt_key) if opt_key else 0
        if not exit_px:
            exit_px = pos.entry_price
        paper_trader.force_close(exit_px, "EOD_CLOSE")

    today_str = datetime.now(IST).strftime("%Y-%m-%d")
    summary   = journal.get_eod_summary(today_str)

    total_trades = journal.cum_wins + journal.cum_losses
    cum_stats = {
        "cum_pnl":  round(journal.cum_pnl, 2),
        "win_rate": round(
            (journal.cum_wins / max(total_trades, 1)) * 100, 2
        ),
        "max_dd":   round(journal.max_dd, 2),
        "wins":     journal.cum_wins,
        "losses":   journal.cum_losses,
        "total":    total_trades,
        "capital":  round(paper_trader.capital, 2)
    }

    if summary["trades"] == 0:
        tg.alert_no_signal()
    else:
        tg.alert_eod_summary(summary, cum_stats)

    # Friday: Send journal CSV to Telegram
    if datetime.now(IST).weekday() == 4:
        tg.send_friday_journal(cum_stats)

    logger.info(
        f"[EOD] Done | TodayPnL=₹{summary.get('pnl',0)} | "
        f"CumPnL=₹{cum_stats['cum_pnl']} | "
        f"WinRate={cum_stats['win_rate']}%"
    )


# ─── Main Entry ──────────────────────────────────────────────

def main():
    global ws_client, paper_trader, signal_engine, journal, instrument_master

    logger.info("=" * 60)
    logger.info("   🏹  DHANUSH BOT — STARTING UP")
    logger.info("=" * 60)

    if is_market_holiday():
        logger.info("[MAIN] Market holiday today. Exiting.")
        sys.exit(0)

    # Initialise components
    journal        = TradeJournal()
    signal_engine  = SignalEngine()
    paper_trader   = PaperTrader(telegram=tg, journal=journal)

    # Load real expiry dates + instrument keys from Upstox
    instrument_master = InstrumentMaster()
    try:
        instrument_master.load()
    except Exception as e:
        logger.error(f"[MAIN] Could not load instrument master: {e}")
        sys.exit(1)

    # Start WebSocket (V3 SDK)
    ws_client = UpstoxWebSocket(
        on_tick_callback  = on_tick,
        on_depth_callback = on_depth
    )
    ws_client.subscribe([INDEX_SYMBOL])
    ws_client.connect()

    # Startup Telegram alert
    tg.alert_bot_started()

    # Schedule strategy scan every 1 minute
    schedule.every(1).minutes.do(strategy_scan)

    logger.info("[MAIN] Scheduler running. Scanning every 1 minute...")
    logger.info("[MAIN] Market session: 09:20 → 15:15 IST")

    eod_done = False

    # Main loop (EOD trigger uses IST time, not the machine clock)
    while True:
        schedule.run_pending()
        time.sleep(1)
        now = datetime.now(IST).time()
        if now >= dtime(15, 15) and not eod_done:
            eod_done = True
            try:
                eod_routine()
            except Exception as e:
                logger.error(f"[EOD] Routine failed: {e}", exc_info=True)
        if now >= dtime(15, 30):
            logger.info("[MAIN] Post-market. Shutting down for today.")
            ws_client.close()
            break


if __name__ == "__main__":
    main()
