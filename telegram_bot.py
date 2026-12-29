# ============================================================
# DHANUSH BOT — telegram_bot.py
# All Telegram alerts:
#   - Entry alert
#   - Exit alert
#   - SL Hit alert (with Peak MTM)
#   - Trail SL triggered alert
#   - EOD Summary
#   - Friday EOD: Journal CSV
# ============================================================

import logging
import requests
from datetime import datetime
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, JOURNAL_FILE

logger = logging.getLogger("DhanushBOT.Telegram")

BOT_HEADER = "🏹 *DHANUSH BOT*"


def _send_message(text: str, parse_mode: str = "Markdown") -> bool:
    """Core Telegram message sender."""
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id":    TELEGRAM_CHAT_ID,
            "text":       text,
            "parse_mode": parse_mode
        }
        resp = requests.post(url, json=payload, timeout=10)
        if resp.status_code == 200:
            return True
        else:
            logger.error(f"[TELEGRAM] Failed: {resp.status_code} | {resp.text}")
            return False
    except Exception as e:
        logger.error(f"[TELEGRAM] Exception: {e}")
        return False


def _send_document(file_path: str, caption: str = "") -> bool:
    """Send a file/document to Telegram chat."""
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
        with open(file_path, "rb") as f:
            resp = requests.post(
                url,
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption},
                files={"document": f},
                timeout=30
            )
        return resp.status_code == 200
    except Exception as e:
        logger.error(f"[TELEGRAM] Document send failed: {e}")
        return False


# ─── ALERT: BOT STARTED ──────────────────────────────────────
def alert_bot_started():
    now = datetime.now().strftime("%d %b %Y | %H:%M:%S IST")
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ *BOT STARTED*\n"
        f"📅 {now}\n"
        f"📊 Instrument: *NIFTY OPTIONS*\n"
        f"💼 Paper Capital: *₹20,000*\n"
        f"📦 Lot Size: *65*\n"
        f"🔁 Max Trades/Day: *2*\n"
        f"🛑 SL: *15%* on premium\n"
        f"🎯 Trail SL: *₹1,100 MTM lock*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Scanning market... 🔍"
    )
    _send_message(msg)


# ─── ALERT: TRADE ENTRY ──────────────────────────────────────
def alert_entry(trade: dict):
    now = datetime.now().strftime("%H:%M:%S")
    sl  = trade.get("sl_price", 0)
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🟢 *PAPER TRADE ENTRY*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⏰ Time:        `{now}`\n"
        f"📌 Signal:      *{trade.get('option_type')}*\n"
        f"🎯 Strike:      *{trade.get('strike')}*\n"
        f"📅 Expiry:      `{trade.get('expiry')}`\n"
        f"📈 Nifty Spot:  `{trade.get('spot_at_entry')}`\n"
        f"💰 Entry Ask:   *₹{trade.get('entry_price')}*  _(5-level fill)_\n"
        f"📦 Qty:         *65 shares (1 lot)*\n"
        f"🔴 SL Price:    *₹{sl}*  _(−15%)_\n"
        f"💎 Trail SL:    *₹1,100 MTM*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 *Greeks at Entry*\n"
        f"  Δ Delta:  `{trade.get('delta')}`\n"
        f"  Γ Gamma:  `{trade.get('gamma')}`\n"
        f"  Θ Theta:  `{trade.get('theta')}`\n"
        f"  ν Vega:   `{trade.get('vega')}`\n"
        f"  IV:       `{round(trade.get('iv', 0)*100, 1)}%`\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📡 *OI Signal:* {trade.get('oi_signal_type')}\n"
        f"📝 Reason: _{trade.get('reason', '')}_"
    )
    _send_message(msg)


# ─── ALERT: TRADE EXIT ───────────────────────────────────────
def alert_exit(trade: dict, net_pnl: float, exit_reason: str):
    now    = datetime.now().strftime("%H:%M:%S")
    emoji  = "🟢" if net_pnl >= 0 else "🔴"
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{emoji} *PAPER TRADE EXIT*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⏰ Exit Time:   `{now}`\n"
        f"📌 Option:      *{trade.get('option_type')} {trade.get('strike')}*\n"
        f"📅 Expiry:      `{trade.get('expiry')}`\n"
        f"💰 Entry Price: *₹{trade.get('entry_price')}*\n"
        f"💰 Exit Bid:    *₹{trade.get('exit_price')}*  _(5-level fill)_\n"
        f"📦 Qty:         *65 shares*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 Gross P&L:   *₹{trade.get('gross_pnl', 0)}*\n"
        f"🧾 Brokerage:   ₹{trade.get('brokerage', 0)}\n"
        f"{'🟢' if net_pnl>=0 else '🔴'} Net P&L:     *₹{net_pnl}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Peak MTM:    *₹{trade.get('peak_mtm', 0)}*\n"
        f"🏁 Exit Reason: *{exit_reason}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💼 Capital Remaining: *₹{trade.get('capital_remaining', 0)}*"
    )
    _send_message(msg)


# ─── ALERT: SL HIT ───────────────────────────────────────────
def alert_sl_hit(trade: dict, net_pnl: float):
    now = datetime.now().strftime("%H:%M:%S")
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🛑 *STOP LOSS HIT*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⏰ Time:         `{now}`\n"
        f"📌 Option:       *{trade.get('option_type')} {trade.get('strike')}*\n"
        f"💰 Entry Price:  *₹{trade.get('entry_price')}*\n"
        f"🛑 SL Price:     *₹{trade.get('sl_price')}*  _(−15%)_\n"
        f"💰 Exit Price:   *₹{trade.get('exit_price')}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 *PEAK MTM ANALYSIS*\n"
        f"  🏆 Peak MTM:       *₹{trade.get('peak_mtm', 0)}*\n"
        f"  📈 Peak Price:     *₹{trade.get('peak_mtm_price', 0)}*\n"
        f"  📉 Gave Back:      *₹{round(trade.get('peak_mtm',0) - net_pnl, 2)}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🔴 Net P&L:      *₹{net_pnl}*\n"
        f"💡 _Study peak MTM to adjust SL after 30 sessions_"
    )
    _send_message(msg)


# ─── ALERT: TRAIL SL TRIGGERED ───────────────────────────────
def alert_trail_sl_triggered(trade: dict, locked_pnl: float, current_price: float):
    now = datetime.now().strftime("%H:%M:%S")
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🔒 *TRAIL SL LOCKED*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⏰ Time:          `{now}`\n"
        f"📌 Option:        *{trade.get('option_type')} {trade.get('strike')}*\n"
        f"💰 Current Price: *₹{current_price}*\n"
        f"🔒 MTM Locked:    *₹{locked_pnl}*  _(min profit secured)_\n"
        f"🎯 New SL Level:  *₹{trade.get('trail_sl_price')}* _(option price)_\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📈 Letting profits run... 🚀"
    )
    _send_message(msg)


# ─── ALERT: EOD SUMMARY ──────────────────────────────────────
def alert_eod_summary(summary: dict, cum_stats: dict):
    now  = datetime.now().strftime("%d %b %Y")
    day  = datetime.now().strftime("%A")
    pnl  = summary.get("pnl", 0)
    emoji = "🟢" if pnl >= 0 else "🔴"
    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 *EOD SUMMARY — {day}, {now}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Today's Trades:   *{summary.get('trades', 0)}*\n"
        f"🟢 Wins:             *{summary.get('wins', 0)}*\n"
        f"🔴 Losses:           *{summary.get('losses', 0)}*\n"
        f"{emoji} Today's Net P&L:  *₹{pnl}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📈 *CUMULATIVE STATS*\n"
        f"  💰 Total P&L:   *₹{cum_stats.get('cum_pnl', 0)}*\n"
        f"  🎯 Win Rate:    *{cum_stats.get('win_rate', 0)}%*\n"
        f"  📉 Max DD:      *₹{cum_stats.get('max_dd', 0)}*\n"
        f"  🏆 Total Wins:  *{cum_stats.get('wins', 0)}*\n"
        f"  ❌ Total Loss:  *{cum_stats.get('losses', 0)}*\n"
        f"  📦 Total Trades: *{cum_stats.get('total', 0)}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💼 Paper Capital: *₹{cum_stats.get('capital', 20000)}*\n"
        f"🌙 Market Closed. See you tomorrow! 🏹"
    )
    _send_message(msg)


# ─── ALERT: FRIDAY EOD — Send Journal CSV ────────────────────
def send_friday_journal(cum_stats: dict):
    now = datetime.now().strftime("%d %b %Y")
    caption = (
        f"🏹 DHANUSH BOT | Weekly Journal\n"
        f"📅 Week ending: {now}\n"
        f"💰 Cumulative P&L: ₹{cum_stats.get('cum_pnl', 0)}\n"
        f"🎯 Win Rate: {cum_stats.get('win_rate', 0)}%\n"
        f"📉 Max Drawdown: ₹{cum_stats.get('max_dd', 0)}\n"
        f"📊 Total Trades: {cum_stats.get('total', 0)}"
    )
    success = _send_document(JOURNAL_FILE, caption)
    if success:
        logger.info("[TELEGRAM] Friday journal CSV sent successfully.")
    else:
        logger.error("[TELEGRAM] Failed to send Friday journal CSV.")
    return success


# ─── ALERT: GREEKS FILTER BLOCKED ENTRY ─────────────────────
def alert_greeks_blocked(details: dict):
    """Alert when OI triggers but the Greeks filter blocks the trade."""
    from config import GAMMA_THRESHOLD, DELTA_POSITIVE_MIN, DELTA_NEGATIVE_MAX
    now = datetime.now().strftime("%H:%M:%S")
    ce = details.get("greeks_ce", {})
    pe = details.get("greeks_pe", {})
    oi_rows = details.get("oi_data", []) or []

    oi_lines = ""
    for s in oi_rows:
        oi_lines += (
            f"  • {s.get('strike')} {s.get('type')} | "
            f"10m: {s.get('oi_10m_pct', 0)}% "
            f"15m: {s.get('oi_15m_pct', 0)}% "
            f"30m: {s.get('oi_30m_pct', 0)}% | "
            f"{s.get('alert_level', '')}\n"
        )
    if not oi_lines:
        oi_lines = "  • (none)\n"

    ce_ok = ce.get("gamma", 0) >= GAMMA_THRESHOLD and ce.get("delta", 0) >= DELTA_POSITIVE_MIN
    pe_ok = pe.get("gamma", 0) >= GAMMA_THRESHOLD and pe.get("delta", 0) <= DELTA_NEGATIVE_MAX

    msg = (
        f"{BOT_HEADER}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⚠️ *GREEKS FILTER BLOCKED ENTRY*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⏰ Time:   `{now}`\n"
        f"🎯 ATM:    *{details.get('strike')}*  Expiry: `{details.get('expiry')}`\n"
        f"📈 Spot:   `{details.get('spot')}`\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📡 *OI Triggers*\n{oi_lines}"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💎 *Greeks Filter*\n"
        f"  Rule for CE: Γ ≥ {GAMMA_THRESHOLD} and Δ ≥ {DELTA_POSITIVE_MIN}\n"
        f"  Rule for PE: Γ ≥ {GAMMA_THRESHOLD} and Δ ≤ {DELTA_NEGATIVE_MAX}\n"
        f"  CE: Γ={ce.get('gamma')} Δ={ce.get('delta')} IV={round(ce.get('iv', 0)*100, 1)}% → {'✅' if ce_ok else '❌'}\n"
        f"  PE: Γ={pe.get('gamma')} Δ={pe.get('delta')} IV={round(pe.get('iv', 0)*100, 1)}% → {'✅' if pe_ok else '❌'}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 *Blocked because:* _{details.get('reason', '')}_\n"
        f"🤔 _Review: was this filter right, or did we miss a good trade?_"
    )
    _send_message(msg)


# ─── ALERT: NO SIGNAL DAY ────────────────────────────────────
def alert_no_signal():
    now = datetime.now().strftime("%d %b %Y")
    msg = (
        f"{BOT_HEADER}\n"
        f"📋 *EOD | {now}*\n"
        f"💤 No trade signals generated today.\n"
        f"Market conditions did not meet strategy criteria.\n"
        f"🏹 Dhanush BOT standing by..."
    )
    _send_message(msg)
