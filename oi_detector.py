# ============================================================
# DHANUSH BOT — oi_detector.py
# OI Velocity Detection — based on Raahi's Gamma Blast logic
# Tracks OI build-up velocity across ATM ± 2 strikes
# Runs DAILY (not just expiry) — extended from original 0DTE
# ============================================================

import time
import logging
from collections import defaultdict, deque
from datetime import datetime
from config import (
    OI_CHANGE_10MIN, OI_CHANGE_15MIN, OI_CHANGE_30MIN,
    ATM_STRIKES_RANGE, STRIKE_STEP
)

logger = logging.getLogger("DhanushBOT.OIDetector")


class OISnapshot:
    """Stores a timestamped OI reading for a specific strike and type."""
    def __init__(self, strike: int, option_type: str, oi: int, ts: datetime):
        self.strike      = strike
        self.option_type = option_type   # 'CE' or 'PE'
        self.oi          = oi
        self.timestamp   = ts


class OIVelocityDetector:
    """
    Tracks OI velocity across ATM ± N strikes.
    Raises signals when OI change exceeds Raahi's thresholds:
      - 10% in 10 mins
      - 15% in 15 mins
      - 25% in 30 mins

    Extended for DAILY use (not just expiry day).
    """

    def __init__(self):
        # Stores deque of OISnapshot per (strike, type) key
        self.history: dict[tuple, deque] = defaultdict(
            lambda: deque(maxlen=100)
        )
        # Latest OI readings
        self.latest_oi: dict[tuple, int] = {}
        # Alert state to avoid duplicate signals
        self.alerted: dict[tuple, str] = {}

    def update_oi(self, strike: int, option_type: str, oi: int):
        """Feed new OI reading into detector."""
        key = (strike, option_type)
        snapshot = OISnapshot(strike, option_type, oi, datetime.now())
        self.history[key].append(snapshot)
        self.latest_oi[key] = oi

    def get_oi_change_pct(
        self, strike: int, option_type: str, minutes: int
    ) -> float:
        """
        Returns % OI change over last `minutes` minutes.
        Returns 0.0 if insufficient history.
        """
        key = (strike, option_type)
        if key not in self.history:
            return 0.0

        now       = datetime.now()
        snapshots = list(self.history[key])
        current_oi = snapshots[-1].oi if snapshots else 0

        # Find the OI reading closest to `minutes` ago
        target_snapshots = [
            s for s in snapshots
            if (now - s.timestamp).total_seconds() / 60 >= minutes
        ]
        if not target_snapshots:
            return 0.0

        past_oi = target_snapshots[-1].oi
        if past_oi == 0:
            return 0.0

        return round(((current_oi - past_oi) / past_oi) * 100, 2)

    def check_velocity_signal(
        self, strike: int, option_type: str
    ) -> dict:
        """
        Returns signal dict if OI velocity exceeds Raahi's thresholds.
        """
        c10 = self.get_oi_change_pct(strike, option_type, 10)
        c15 = self.get_oi_change_pct(strike, option_type, 15)
        c30 = self.get_oi_change_pct(strike, option_type, 30)

        triggered = (
            c10 >= OI_CHANGE_10MIN or
            c15 >= OI_CHANGE_15MIN or
            c30 >= OI_CHANGE_30MIN
        )

        return {
            "strike":      strike,
            "type":        option_type,
            "oi_10m_pct":  c10,
            "oi_15m_pct":  c15,
            "oi_30m_pct":  c30,
            "triggered":   triggered,
            "alert_level": (
                "🔴 EXTREME" if c10 >= OI_CHANGE_10MIN and c15 >= OI_CHANGE_15MIN
                else "🟠 HIGH"  if c15 >= OI_CHANGE_15MIN
                else "🟡 MODERATE" if c30 >= OI_CHANGE_30MIN
                else "🟢 NORMAL"
            )
        }

    def scan_all_strikes(
        self, atm_strike: int
    ) -> list[dict]:
        """
        Scans ATM ± N strikes for both CE and PE.
        Returns list of triggered signals only.
        """
        signals = []
        for offset in range(-ATM_STRIKES_RANGE, ATM_STRIKES_RANGE + 1):
            strike = atm_strike + (offset * STRIKE_STEP)
            for opt_type in ["CE", "PE"]:
                result = self.check_velocity_signal(strike, opt_type)
                if result["triggered"]:
                    signals.append(result)
                    logger.info(
                        f"[OI SIGNAL] Strike {strike} {opt_type} | "
                        f"10m: {result['oi_10m_pct']}% | "
                        f"15m: {result['oi_15m_pct']}% | "
                        f"30m: {result['oi_30m_pct']}% | "
                        f"{result['alert_level']}"
                    )
        return signals
