# ============================================================
# DHANUSH BOT — strategy.py
# Combined Signal Engine:
#   OI Velocity (Raahi's logic) + LIVE Upstox Greeks filter
#
# Greeks source: ws_client.get_greeks(symbol) — live from Upstox
# No Black-Scholes math here anymore.
# ============================================================

import logging
from oi_detector import OIVelocityDetector
from config import (
    GAMMA_THRESHOLD,
    DELTA_POSITIVE_MIN,
    DELTA_NEGATIVE_MAX,
    STRIKE_STEP,
    ATM_STRIKES_RANGE
)

logger = logging.getLogger("DhanushBOT.Strategy")


class SignalEngine:
    """
    Generates BUY CE / BUY PE signals using:

    LAYER 1 — OI Velocity Detection (Raahi's Gamma Blast logic)
        Scans ATM ± 2 strikes every minute.
        Flags when OI spikes > 10% in 10min / 15% in 15min / 25% in 30min.

    LAYER 2 — Live Greeks Filter (from Upstox WebSocket directly)
        Uses Upstox-computed Delta and Gamma live values.
        No manual Black-Scholes calculation needed.

    SIGNAL RULES:
        BUY CE → PE OI surge + CE Gamma ≥ threshold + CE Delta ≥ +0.35
        BUY PE → CE OI surge + PE Gamma ≥ threshold + PE Delta ≤ −0.35
    """

    def __init__(self):
        self.oi_detector = OIVelocityDetector()

    def feed_oi(self, strike: int, option_type: str, oi: int):
        """Feed live OI from WebSocket tick into OI detector."""
        self.oi_detector.update_oi(strike, option_type, oi)

    def get_atm_strike(self, spot: float) -> int:
        """Round Nifty spot to nearest 50 for ATM strike."""
        return int(round(spot / STRIKE_STEP) * STRIKE_STEP)

    def evaluate(
        self,
        spot:       float,
        ws_client,              # UpstoxWebSocket instance
        ce_symbol:  str,        # Upstox instrument key for ATM CE
        pe_symbol:  str,        # Upstox instrument key for ATM PE
    ) -> dict:
        """
        Main strategy evaluation.

        Args:
            spot      : Live Nifty 50 spot price from WebSocket
            ws_client : UpstoxWebSocket instance (Greeks + depth live)
            ce_symbol : Instrument key for ATM CE e.g. NSE_FO|NIFTY...CE
            pe_symbol : Instrument key for ATM PE e.g. NSE_FO|NIFTY...PE

        Returns:
            {
              "signal":  "BUY_CE" | "BUY_PE" | "NO_SIGNAL",
              "strike":  int,
              "reason":  str,
              "greeks":  dict,   ← live from Upstox
              "iv":      float,  ← live IV from Upstox
              "oi_data": list
            }
        """
        atm = self.get_atm_strike(spot)

        # ─── LAYER 1: OI Velocity Scan ────────────────────────
        oi_signals = self.oi_detector.scan_all_strikes(atm)

        if not oi_signals:
            return {
                "signal": "NO_SIGNAL",
                "reason": "⛔ No OI velocity trigger across ATM ± 2 strikes"
            }

        # Determine where the OI is building up
        ce_oi_surge = any(s["type"] == "CE" for s in oi_signals)
        pe_oi_surge = any(s["type"] == "PE" for s in oi_signals)

        # ─── LAYER 2: Live Greeks from Upstox ────────────────
        greeks_ce = ws_client.get_greeks(ce_symbol)
        greeks_pe = ws_client.get_greeks(pe_symbol)

        logger.info(
            f"[GREEKS LIVE CE] Δ={greeks_ce['delta']} "
            f"Γ={greeks_ce['gamma']} "
            f"Θ={greeks_ce['theta']} "
            f"ν={greeks_ce['vega']} "
            f"IV={round(greeks_ce['iv']*100,1)}%"
        )
        logger.info(
            f"[GREEKS LIVE PE] Δ={greeks_pe['delta']} "
            f"Γ={greeks_pe['gamma']} "
            f"Θ={greeks_pe['theta']} "
            f"ν={greeks_pe['vega']} "
            f"IV={round(greeks_pe['iv']*100,1)}%"
        )

        # ─── SIGNAL: BUY CE ──────────────────────────────────
        # Condition: PE OI is surging (bearish OI build)
        # + CE Gamma accelerating (momentum building)
        # + CE Delta confirms bullish direction
        if (
            pe_oi_surge
            and greeks_ce["gamma"] >= GAMMA_THRESHOLD
            and greeks_ce["delta"] >= DELTA_POSITIVE_MIN
        ):
            pe_signals = [s for s in oi_signals if s["type"] == "PE"]
            top_pe     = pe_signals[0] if pe_signals else {}
            return {
                "signal": "BUY_CE",
                "strike": atm,
                "reason": (
                    f"🟢 PE OI surge @ {top_pe.get('strike',atm)} "
                    f"({top_pe.get('alert_level','')}) | "
                    f"CE Γ={greeks_ce['gamma']} ≥ {GAMMA_THRESHOLD} | "
                    f"CE Δ={greeks_ce['delta']} ≥ {DELTA_POSITIVE_MIN} "
                    f"→ Bullish Momentum"
                ),
                "greeks":  greeks_ce,
                "iv":      greeks_ce["iv"],
                "oi_data": pe_signals
            }

        # ─── SIGNAL: BUY PE ──────────────────────────────────
        # Condition: CE OI is surging (bullish OI build)
        # + PE Gamma accelerating
        # + PE Delta confirms bearish direction
        if (
            ce_oi_surge
            and greeks_pe["gamma"] >= GAMMA_THRESHOLD
            and greeks_pe["delta"] <= DELTA_NEGATIVE_MAX
        ):
            ce_signals = [s for s in oi_signals if s["type"] == "CE"]
            top_ce     = ce_signals[0] if ce_signals else {}
            return {
                "signal": "BUY_PE",
                "strike": atm,
                "reason": (
                    f"🔴 CE OI surge @ {top_ce.get('strike',atm)} "
                    f"({top_ce.get('alert_level','')}) | "
                    f"PE Γ={greeks_pe['gamma']} ≥ {GAMMA_THRESHOLD} | "
                    f"PE Δ={greeks_pe['delta']} ≤ {DELTA_NEGATIVE_MAX} "
                    f"→ Bearish Momentum"
                ),
                "greeks":  greeks_pe,
                "iv":      greeks_pe["iv"],
                "oi_data": ce_signals
            }

        # ─── NO SIGNAL ────────────────────────────────────────
        return {
            "signal": "NO_SIGNAL",
            "blocked_by_greeks": True,
            "strike": atm,
            "reason": (
                f"⛔ OI triggered but Greeks filter blocked entry | "
                f"CE: Γ={greeks_ce['gamma']} Δ={greeks_ce['delta']} | "
                f"PE: Γ={greeks_pe['gamma']} Δ={greeks_pe['delta']}"
            ),
            "greeks_ce": greeks_ce,
            "greeks_pe": greeks_pe,
            "oi_data": oi_signals
        }
