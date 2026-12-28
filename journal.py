# ============================================================
# DHANUSH BOT — journal.py
# Trade journal: records every trade, peak MTM, greeks, etc.
# Friday EOD: sends CSV to Telegram with cumulative stats
# ============================================================

import csv
import os
import logging
from datetime import datetime
from config import JOURNAL_FILE, LOT_SIZE

logger = logging.getLogger("DhanushBOT.Journal")

JOURNAL_HEADERS = [
    "trade_no",
    "date",
    "day",
    "entry_time",
    "exit_time",
    "option_type",        # CE or PE
    "strike",
    "expiry",
    "entry_ask_price",    # Actual fill price (lowest Ask from 5 levels)
    "exit_bid_price",     # Actual fill price (highest Bid from 5 levels)
    "lot_size",
    "qty",                # lot_size × lots (always 65)
    "entry_value",        # entry_price × qty
    "exit_value",         # exit_price × qty
    "gross_pnl",          # (exit - entry) × qty
    "brokerage",
    "net_pnl",
    "sl_price",           # Computed SL price
    "sl_pct",             # SL %
    "trail_sl_triggered", # True/False
    "trail_sl_locked",    # Locked P&L when trail SL triggered
    "peak_mtm",           # Highest MTM reached during trade (₹)
    "peak_mtm_price",     # Option price at peak MTM
    "exit_reason",        # SL_HIT / TARGET / TRAIL_SL / TIME_EXIT / EOD_CLOSE
    "delta_at_entry",
    "gamma_at_entry",
    "theta_at_entry",
    "vega_at_entry",
    "iv_at_entry",
    "oi_signal_type",     # CE_OI_SURGE / PE_OI_SURGE
    "nifty_spot_at_entry",
    "trade_duration_mins",
    "cumulative_pnl",
    "cumulative_wins",
    "cumulative_losses",
    "cumulative_win_rate_pct",
    "cumulative_max_drawdown",
    "notes"
]


class TradeJournal:

    def __init__(self):
        self.trade_no   = 0
        self.cum_pnl    = 0.0
        self.cum_wins   = 0
        self.cum_losses = 0
        self.peak_cum   = 0.0
        self.max_dd     = 0.0
        self._init_file()

    def _init_file(self):
        """Create journal CSV with headers if it doesn't exist."""
        if not os.path.exists(JOURNAL_FILE):
            with open(JOURNAL_FILE, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=JOURNAL_HEADERS)
                writer.writeheader()
            logger.info(f"[JOURNAL] Created new journal: {JOURNAL_FILE}")
        else:
            # Load existing data to restore cumulative stats
            self._restore_cumulative_stats()

    def _restore_cumulative_stats(self):
        """Restore cumulative stats from existing journal on restart."""
        try:
            with open(JOURNAL_FILE, "r") as f:
                rows = list(csv.DictReader(f))
            if rows:
                last = rows[-1]
                self.trade_no   = int(last.get("trade_no", 0))
                self.cum_pnl    = float(last.get("cumulative_pnl", 0))
                self.cum_wins   = int(last.get("cumulative_wins", 0))
                self.cum_losses = int(last.get("cumulative_losses", 0))
                self.max_dd     = float(last.get("cumulative_max_drawdown", 0))
                logger.info(
                    f"[JOURNAL] Restored: Trade#{self.trade_no} | "
                    f"CumPnL=₹{self.cum_pnl} | Wins={self.cum_wins} | "
                    f"Losses={self.cum_losses}"
                )
        except Exception as e:
            logger.warning(f"[JOURNAL] Could not restore stats: {e}")

    def _compute_brokerage(self, entry_price, exit_price, qty) -> float:
        """
        Compute realistic Indian F&O brokerage:
        - Upstox flat ₹20 per order = ₹40 round trip
        - STT: 0.1% on sell side only (options)
        - Exchange + SEBI + GST
        """
        entry_val = entry_price * qty
        exit_val  = exit_price  * qty
        brokerage = 40.0
        stt       = exit_val * 0.001          # STT on sell side
        exchange  = (entry_val + exit_val) * 0.0005
        sebi      = (entry_val + exit_val) * 0.000001
        gst       = (brokerage + exchange) * 0.18
        total     = brokerage + stt + exchange + sebi + gst
        return round(total, 2)

    def record_trade(self, trade: dict) -> dict:
        """
        Record a completed trade to journal CSV.
        Returns the full row dict with all cumulative stats.
        """
        self.trade_no += 1
        lot_size   = trade.get("lot_size", LOT_SIZE)
        qty        = lot_size
        entry_px   = trade["entry_price"]
        exit_px    = trade["exit_price"]
        gross_pnl  = round((exit_px - entry_px) * qty, 2)
        brokerage  = self._compute_brokerage(entry_px, exit_px, qty)
        net_pnl    = round(gross_pnl - brokerage, 2)

        # Cumulative stats
        self.cum_pnl += net_pnl
        if net_pnl >= 0:
            self.cum_wins += 1
        else:
            self.cum_losses += 1

        total_trades = self.cum_wins + self.cum_losses
        win_rate     = round((self.cum_wins / total_trades) * 100, 2) if total_trades else 0

        # Drawdown
        if self.cum_pnl > self.peak_cum:
            self.peak_cum = self.cum_pnl
        dd = round(self.peak_cum - self.cum_pnl, 2)
        if dd > self.max_dd:
            self.max_dd = dd

        entry_time = trade["entry_time"]
        exit_time  = trade["exit_time"]
        duration   = round(
            (exit_time - entry_time).total_seconds() / 60, 1
        )

        row = {
            "trade_no":               self.trade_no,
            "date":                   entry_time.strftime("%Y-%m-%d"),
            "day":                    entry_time.strftime("%A"),
            "entry_time":             entry_time.strftime("%H:%M:%S"),
            "exit_time":              exit_time.strftime("%H:%M:%S"),
            "option_type":            trade.get("option_type"),
            "strike":                 trade.get("strike"),
            "expiry":                 trade.get("expiry"),
            "entry_ask_price":        entry_px,
            "exit_bid_price":         exit_px,
            "lot_size":               lot_size,
            "qty":                    qty,
            "entry_value":            round(entry_px * qty, 2),
            "exit_value":             round(exit_px * qty, 2),
            "gross_pnl":              gross_pnl,
            "brokerage":              brokerage,
            "net_pnl":                net_pnl,
            "sl_price":               trade.get("sl_price"),
            "sl_pct":                 trade.get("sl_pct", 15),
            "trail_sl_triggered":     trade.get("trail_sl_triggered", False),
            "trail_sl_locked":        trade.get("trail_sl_locked", 0),
            "peak_mtm":               trade.get("peak_mtm", 0),
            "peak_mtm_price":         trade.get("peak_mtm_price", 0),
            "exit_reason":            trade.get("exit_reason"),
            "delta_at_entry":         trade.get("delta", ""),
            "gamma_at_entry":         trade.get("gamma", ""),
            "theta_at_entry":         trade.get("theta", ""),
            "vega_at_entry":          trade.get("vega", ""),
            "iv_at_entry":            trade.get("iv", ""),
            "oi_signal_type":         trade.get("oi_signal_type", ""),
            "nifty_spot_at_entry":    trade.get("spot_at_entry", ""),
            "trade_duration_mins":    duration,
            "cumulative_pnl":         round(self.cum_pnl, 2),
            "cumulative_wins":        self.cum_wins,
            "cumulative_losses":      self.cum_losses,
            "cumulative_win_rate_pct": win_rate,
            "cumulative_max_drawdown": round(self.max_dd, 2),
            "notes":                  trade.get("notes", "")
        }

        with open(JOURNAL_FILE, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=JOURNAL_HEADERS)
            writer.writerow(row)

        logger.info(
            f"[JOURNAL] Trade#{self.trade_no} recorded | "
            f"NetPnL=₹{net_pnl} | CumPnL=₹{round(self.cum_pnl,2)} | "
            f"WinRate={win_rate}%"
        )
        return row

    def get_eod_summary(self, date_str: str) -> dict:
        """Get today's summary from journal."""
        rows = []
        try:
            with open(JOURNAL_FILE, "r") as f:
                for row in csv.DictReader(f):
                    if row["date"] == date_str:
                        rows.append(row)
        except FileNotFoundError:
            pass

        if not rows:
            return {"trades": 0, "pnl": 0, "wins": 0, "losses": 0}

        pnl    = sum(float(r["net_pnl"]) for r in rows)
        wins   = sum(1 for r in rows if float(r["net_pnl"]) >= 0)
        losses = len(rows) - wins

        return {
            "trades":  len(rows),
            "pnl":     round(pnl, 2),
            "wins":    wins,
            "losses":  losses,
            "details": rows
        }
