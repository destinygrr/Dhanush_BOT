# ============================================================
# DHANUSH BOT — paper_trader.py
# Paper Trading Engine:
# - 1 lot (65 qty) per trade
# - 2 trades per day max
# - 1 open position at a time
# - 15% SL on premium
# - Trail SL: lock ₹1,100 MTM when reached
# - Peak MTM tracking
# - Expiry day: buy next week expiry
# - Entry at lowest Ask (5-level), Exit at highest Bid (5-level)
# ============================================================

import logging
from datetime import datetime, time as dtime
from config import (
    PAPER_CAPITAL, LOT_SIZE, MAX_TRADES_PER_DAY,
    SL_PERCENT, TRAIL_SL_TRIGGER, MARKET_CLOSE,
    NO_NEW_TRADE_AFTER, EXPIRY_SL_PERCENT
)

logger = logging.getLogger("DhanushBOT.PaperTrader")


class Position:
    """Represents a single open paper trade position."""

    def __init__(
        self,
        option_type:  str,
        strike:       int,
        expiry:       str,
        entry_price:  float,
        entry_time:   datetime,
        greeks:       dict,
        iv:           float,
        spot_at_entry:float,
        oi_signal:    str,
        reason:       str,
        is_expiry_day:bool = False
    ):
        self.option_type   = option_type
        self.strike        = strike
        self.expiry        = expiry
        self.entry_price   = entry_price
        self.entry_time    = entry_time
        self.qty           = LOT_SIZE

        # Greeks
        self.delta  = greeks.get("delta", 0)
        self.gamma  = greeks.get("gamma", 0)
        self.theta  = greeks.get("theta", 0)
        self.vega   = greeks.get("vega", 0)
        self.iv     = iv

        # Context
        self.spot_at_entry = spot_at_entry
        self.oi_signal     = oi_signal
        self.reason        = reason

        # SL calculation
        sl_pct         = EXPIRY_SL_PERCENT if is_expiry_day else SL_PERCENT
        self.sl_pct    = sl_pct
        self.sl_price  = round(entry_price * (1 - sl_pct / 100), 2)

        # Trail SL
        self.trail_sl_triggered = False
        self.trail_sl_price     = None
        self.trail_sl_locked    = 0.0

        # Peak MTM tracking
        self.peak_mtm       = 0.0
        self.peak_mtm_price = entry_price
        self.current_mtm    = 0.0

    def update_mtm(self, current_price: float) -> dict:
        """
        Update MTM and check trail SL / regular SL.

        Returns:
            {
                "action":    "HOLD" | "EXIT_SL" | "EXIT_TRAIL_SL",
                "mtm":       float,
                "peak_mtm":  float,
                "sl_price":  float
            }
        """
        self.current_mtm = round(
            (current_price - self.entry_price) * self.qty, 2
        )

        # Update peak MTM
        if self.current_mtm > self.peak_mtm:
            self.peak_mtm       = self.current_mtm
            self.peak_mtm_price = current_price

        # ─── Trail SL Logic ──────────────────────────────────
        if (not self.trail_sl_triggered and
                self.current_mtm >= TRAIL_SL_TRIGGER):
            self.trail_sl_triggered = True
            self.trail_sl_locked    = TRAIL_SL_TRIGGER
            # Set trail SL price to the option price that gives ₹1,100 P&L
            locked_per_unit        = TRAIL_SL_TRIGGER / self.qty
            self.trail_sl_price    = round(self.entry_price + locked_per_unit, 2)
            logger.info(
                f"[TRAIL SL] Triggered! MTM=₹{self.current_mtm} ≥ ₹{TRAIL_SL_TRIGGER} | "
                f"Trail SL set at option price ₹{self.trail_sl_price} | "
                f"Locked P&L=₹{self.trail_sl_locked}"
            )
            return {
                "action":          "TRAIL_SL_TRIGGERED",
                "mtm":             self.current_mtm,
                "peak_mtm":        self.peak_mtm,
                "peak_mtm_price":  self.peak_mtm_price,
                "sl_price":        self.trail_sl_price,
                "trail_sl_locked": self.trail_sl_locked
            }

        # ─── Check Trail SL Exit ─────────────────────────────
        if self.trail_sl_triggered and self.trail_sl_price:
            if current_price <= self.trail_sl_price:
                logger.info(
                    f"[EXIT] Trail SL hit at ₹{current_price} | "
                    f"Trail SL price=₹{self.trail_sl_price} | "
                    f"Peak MTM=₹{self.peak_mtm}"
                )
                return {
                    "action":          "EXIT_TRAIL_SL",
                    "mtm":             self.current_mtm,
                    "peak_mtm":        self.peak_mtm,
                    "peak_mtm_price":  self.peak_mtm_price,
                    "sl_price":        self.trail_sl_price
                }

        # ─── Check Regular SL Exit ───────────────────────────
        if current_price <= self.sl_price:
            logger.info(
                f"[EXIT] SL hit at ₹{current_price} | "
                f"SL price=₹{self.sl_price} ({self.sl_pct}%) | "
                f"Peak MTM=₹{self.peak_mtm}"
            )
            return {
                "action":         "EXIT_SL",
                "mtm":            self.current_mtm,
                "peak_mtm":       self.peak_mtm,
                "peak_mtm_price": self.peak_mtm_price,
                "sl_price":       self.sl_price
            }

        return {
            "action":         "HOLD",
            "mtm":            self.current_mtm,
            "peak_mtm":       self.peak_mtm,
            "peak_mtm_price": self.peak_mtm_price,
            "sl_price":       self.sl_price if not self.trail_sl_triggered
                              else self.trail_sl_price
        }


class PaperTrader:
    """
    Manages paper trading:
    - Capital tracking
    - Position lifecycle
    - Daily trade limits
    """

    def __init__(self, telegram, journal):
        self.telegram        = telegram
        self.journal         = journal
        self.capital         = PAPER_CAPITAL
        self.open_position   = None          # Only 1 at a time
        self.trades_today    = 0
        self.today_pnl       = 0.0
        self.today_date      = datetime.now().date()
        self._trail_notified = False

    def _reset_daily_counters(self):
        """Reset daily counters at start of new trading day."""
        today = datetime.now().date()
        if today != self.today_date:
            self.trades_today    = 0
            self.today_pnl       = 0.0
            self.today_date      = today
            self._trail_notified = False
            logger.info(f"[PAPER] Daily counters reset for {today}")

    def can_trade(self) -> tuple[bool, str]:
        """
        Check if a new trade can be placed.
        Returns (bool, reason_string)
        """
        self._reset_daily_counters()

        now_time = datetime.now().time()
        cutoff   = dtime(14, 30)
        close    = dtime(15, 15)

        if now_time >= close:
            return False, "Market closing time reached (15:15)"
        if now_time >= cutoff:
            return False, "No new entries after 14:30"
        if self.open_position is not None:
            return False, "Position already open (1 at a time)"
        if self.trades_today >= MAX_TRADES_PER_DAY:
            return False, f"Max trades/day ({MAX_TRADES_PER_DAY}) reached"
        if self.capital < (LOT_SIZE * 10):
            return False, f"Insufficient capital: ₹{self.capital}"

        return True, "OK"

    def enter_trade(
        self,
        option_type:   str,
        strike:        int,
        expiry:        str,
        entry_price:   float,
        greeks:        dict,
        iv:            float,
        spot:          float,
        oi_signal:     str,
        reason:        str,
        is_expiry_day: bool = False
    ) -> bool:
        """
        Open a new paper trade position.
        Entry price = lowest Ask from 5-level depth (provided by WS).
        """
        can, msg = self.can_trade()
        if not can:
            logger.info(f"[PAPER] Trade blocked: {msg}")
            return False

        if entry_price <= 0:
            logger.warning(f"[PAPER] Invalid entry price: ₹{entry_price}")
            return False

        self.open_position = Position(
            option_type   = option_type,
            strike        = strike,
            expiry        = expiry,
            entry_price   = entry_price,
            entry_time    = datetime.now(),
            greeks        = greeks,
            iv            = iv,
            spot_at_entry = spot,
            oi_signal     = oi_signal,
            reason        = reason,
            is_expiry_day = is_expiry_day
        )

        self.trades_today    += 1
        self._trail_notified  = False

        trade_dict = {
            "option_type":   option_type,
            "strike":        strike,
            "expiry":        expiry,
            "entry_price":   entry_price,
            "sl_price":      self.open_position.sl_price,
            "spot_at_entry": spot,
            "delta":         greeks.get("delta"),
            "gamma":         greeks.get("gamma"),
            "theta":         greeks.get("theta"),
            "vega":          greeks.get("vega"),
            "iv":            iv,
            "oi_signal_type":oi_signal,
            "reason":        reason
        }

        logger.info(
            f"[PAPER] ENTERED {option_type} | Strike={strike} | "
            f"Expiry={expiry} | Entry=₹{entry_price} | "
            f"SL=₹{self.open_position.sl_price} | "
            f"Trade #{self.trades_today} today"
        )

        self.telegram.alert_entry(trade_dict)
        return True

    def process_tick(self, current_price: float, symbol: str) -> bool:
        """
        Process each price tick for open position.
        Checks SL and trail SL.
        Returns True if position was closed.
        """
        if self.open_position is None:
            return False

        result = self.open_position.update_mtm(current_price)
        action = result["action"]

        # Trail SL triggered — notify once
        if action == "TRAIL_SL_TRIGGERED" and not self._trail_notified:
            self._trail_notified = True
            self.telegram.alert_trail_sl_triggered(
                trade={
                    "option_type":     self.open_position.option_type,
                    "strike":          self.open_position.strike,
                    "trail_sl_price":  result["sl_price"]
                },
                locked_pnl    = result["trail_sl_locked"],
                current_price = current_price
            )
            logger.info(
                f"[PAPER] Trail SL locked at ₹{result['trail_sl_locked']} | "
                f"New SL price=₹{result['sl_price']}"
            )

        # Exit conditions
        elif action in ("EXIT_SL", "EXIT_TRAIL_SL"):
            exit_reason = "SL_HIT" if action == "EXIT_SL" else "TRAIL_SL_HIT"
            self._close_position(current_price, exit_reason, result)
            return True

        return False

    def force_close(self, exit_price: float, reason: str = "EOD_CLOSE") -> bool:
        """Force close position at EOD or on time cutoff."""
        if self.open_position is None:
            return False
        result = {
            "peak_mtm":       self.open_position.peak_mtm,
            "peak_mtm_price": self.open_position.peak_mtm_price,
            "sl_price":       self.open_position.sl_price,
            "mtm":            self.open_position.current_mtm
        }
        self._close_position(exit_price, reason, result)
        return True

    def _close_position(self, exit_price: float, reason: str, mtm_data: dict):
        """Internal: close position, record journal, send alerts."""
        pos       = self.open_position
        gross_pnl = round((exit_price - pos.entry_price) * pos.qty, 2)

        # Brokerage
        brokerage = self.journal._compute_brokerage(pos.entry_price, exit_price, pos.qty)
        net_pnl   = round(gross_pnl - brokerage, 2)

        self.capital      += net_pnl
        self.today_pnl    += net_pnl

        trade_record = {
            "entry_time":          pos.entry_time,
            "exit_time":           datetime.now(),
            "option_type":         pos.option_type,
            "strike":              pos.strike,
            "expiry":              pos.expiry,
            "entry_price":         pos.entry_price,
            "exit_price":          exit_price,
            "lot_size":            pos.qty,
            "gross_pnl":           gross_pnl,
            "brokerage":           brokerage,
            "net_pnl":             net_pnl,
            "sl_price":            pos.sl_price,
            "sl_pct":              pos.sl_pct,
            "trail_sl_triggered":  pos.trail_sl_triggered,
            "trail_sl_locked":     pos.trail_sl_locked,
            "peak_mtm":            mtm_data.get("peak_mtm", 0),
            "peak_mtm_price":      mtm_data.get("peak_mtm_price", 0),
            "exit_reason":         reason,
            "delta":               pos.delta,
            "gamma":               pos.gamma,
            "theta":               pos.theta,
            "vega":                pos.vega,
            "iv":                  pos.iv,
            "oi_signal_type":      pos.oi_signal,
            "spot_at_entry":       pos.spot_at_entry,
            "capital_remaining":   round(self.capital, 2)
        }

        # Record in journal
        self.journal.record_trade(trade_record)

        # Send appropriate Telegram alert
        if reason in ("SL_HIT", "TRAIL_SL_HIT"):
            self.telegram.alert_sl_hit(trade_record, net_pnl)
        else:
            self.telegram.alert_exit(trade_record, net_pnl, reason)

        logger.info(
            f"[PAPER] CLOSED {pos.option_type} {pos.strike} | "
            f"Exit=₹{exit_price} | NetPnL=₹{net_pnl} | "
            f"Reason={reason} | Capital=₹{round(self.capital,2)} | "
            f"PeakMTM=₹{mtm_data.get('peak_mtm',0)}"
        )

        self.open_position = None
