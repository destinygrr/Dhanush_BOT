# ============================================================
# DHANUSH BOT — instruments.py
# Loads Upstox instrument master for NIFTY options.
# Gives:
#   - real expiry dates (from exchange, not guessed weekdays)
#   - real instrument keys (NSE_FO|<token>, e.g. NSE_FO|63920)
# ============================================================

import gzip
import json
import logging
from datetime import datetime, timezone, timedelta, date

import requests

logger = logging.getLogger("DhanushBOT.Instruments")

INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
IST = timezone(timedelta(hours=5, minutes=30))


class InstrumentMaster:
    """NIFTY option instrument lookup loaded from Upstox instrument file."""

    def __init__(self):
        self.by_expiry = {}      # date -> {(strike, opt_type): instrument_key}
        self.expiry_dates = []   # sorted list of date
        self.loaded = False

    def load(self):
        logger.info("[INSTR] Downloading Upstox instrument master...")
        resp = requests.get(INSTRUMENTS_URL, timeout=30)
        resp.raise_for_status()
        content = resp.content
        if content[:2] == b"\x1f\x8b":
            content = gzip.decompress(content)
        rows = json.loads(content)

        by_expiry = {}
        for row in rows:
            if row.get("segment") != "NSE_FO":
                continue
            if (row.get("asset_symbol") or row.get("name")) != "NIFTY":
                continue
            opt_type = row.get("instrument_type")
            if opt_type not in ("CE", "PE"):
                continue
            exp_ms = row.get("expiry")
            strike = row.get("strike_price")
            key = row.get("instrument_key")
            if exp_ms is None or strike is None or not key:
                continue
            exp_date = datetime.fromtimestamp(exp_ms / 1000, IST).date()
            by_expiry.setdefault(exp_date, {})[
                (int(round(float(strike))), opt_type)
            ] = key

        if not by_expiry:
            raise RuntimeError("No NIFTY options found in instrument master")

        self.by_expiry = by_expiry
        self.expiry_dates = sorted(by_expiry.keys())
        self.loaded = True
        logger.info(
            f"[INSTR] Loaded {len(self.expiry_dates)} expiries. "
            f"Next: {self.expiry_dates[0].strftime('%d%b%y').upper()}"
        )

    def refresh_if_needed(self, today: date):
        """Reload the master when the nearest expiry has passed."""
        if not self.loaded or not self.expiry_dates:
            self.load()
            return
        today_exp = [d for d in self.expiry_dates if d >= today]
        if not today_exp:
            self.load()

    def get_expiry_info(self, today: date, roll_on_expiry: bool = True):
        """
        Returns (expiry_str, is_expiry_day, days_to_expiry, expiry_date).
        Uses real expiry dates from the exchange.
        On expiry day, rolls to the next expiry when roll_on_expiry=True.
        """
        future = [d for d in self.expiry_dates if d >= today]
        if not future:
            raise RuntimeError("No future NIFTY expiry in instrument master")

        expiry_date = future[0]
        is_expiry_day = (expiry_date == today)
        if is_expiry_day and roll_on_expiry and len(future) > 1:
            expiry_date = future[1]

        days_to_expiry = (expiry_date - today).days
        expiry_str = expiry_date.strftime("%d%b%y").upper()
        return expiry_str, is_expiry_day, days_to_expiry, expiry_date

    def get_key(self, strike: int, opt_type: str, expiry_date: date):
        """Return Upstox instrument key, or None if not found."""
        return self.by_expiry.get(expiry_date, {}).get((int(strike), opt_type))
