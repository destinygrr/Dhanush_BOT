# ============================================================
# DHANUSH BOT — upstox_ws.py
# Upstox V3 MarketDataStreamerV3 (Official Python SDK)
# 
# TWO-SOURCE GREEKS STRATEGY:
#   PRIMARY   → MarketDataStreamerV3 "full" mode
#               Delivers: LTP + 5-level Bid/Ask + OI + Greeks
#               in REAL-TIME via WebSocket tick
#
#   FALLBACK  → REST GET /v3/market-quote/option-greek
#               Called every 30s if WebSocket Greeks are missing
#               or stale (e.g., illiquid strikes)
#
# V2 WebSocket is DISCONTINUED (Aug 22 2025) — V3 SDK only.
# ============================================================

import time
import logging
import threading
import requests
from datetime import datetime

import upstox_client

from config import (
    UPSTOX_ACCESS_TOKEN,
    INDEX_SYMBOL,
    BID_ASK_LEVELS
)

logger = logging.getLogger("DhanushBOT.WebSocket")

# ─── REST Greeks endpoint (V3) ───────────────────────────────
GREEKS_REST_URL = "https://api.upstox.com/v3/market-quote/option-greek"
GREEKS_POLL_INTERVAL = 30   # seconds between REST Greeks fallback poll


class UpstoxWebSocket:
    """
    Manages Upstox V3 WebSocket via official MarketDataStreamerV3 SDK.

    Tick data structure per symbol stored in self.last_ticks[symbol]:
    {
        "ltp":    float,       — Last Traded Price
        "oi":     int,         — Open Interest
        "iv":     float,       — Implied Volatility
        "delta":  float,       — Live Delta from Upstox
        "gamma":  float,       — Live Gamma from Upstox
        "theta":  float,       — Live Theta from Upstox
        "vega":   float,       — Live Vega from Upstox
        "bids":   list[dict],  — Up to 5 bid levels [{price, qty}, ...]
        "asks":   list[dict],  — Up to 5 ask levels [{price, qty}, ...]
        "ts":     datetime     — Last update timestamp
    }
    """

    def __init__(self, on_tick_callback, on_depth_callback):
        """
        Args:
            on_tick_callback  : fn(symbol, ltp, oi, greeks_dict)
            on_depth_callback : fn(symbol, bids, asks)
        """
        self.on_tick        = on_tick_callback
        self.on_depth       = on_depth_callback
        self.streamer       = None
        self.subscriptions  = set()
        self.connected      = False
        self.spot_price     = 0.0
        self.last_ticks     = {}     # symbol → tick dict
        self._greeks_thread = None

        # Upstox SDK configuration
        self._config               = upstox_client.Configuration()
        self._config.access_token  = UPSTOX_ACCESS_TOKEN
        self._api_client           = upstox_client.ApiClient(self._config)

    # ─── WebSocket Event Handlers ─────────────────────────────

    def _on_open(self):
        logger.info("[WS] Connected to Upstox V3 MarketDataStreamerV3.")
        self.connected = True
        # Subscribe to all registered instruments
        if self.subscriptions:
            keys = list(self.subscriptions)
            self.streamer.subscribe(keys, "full")
            logger.info(f"[WS] Subscribed {len(keys)} instruments in 'full' mode.")

    def _on_message(self, message: dict):
        """
        Parse V3 SDK message dictionary.
        V3 SDK auto-decodes protobuf → delivers clean Python dict.

        Message structure (full mode):
        {
          "feeds": {
            "NSE_FO|...": {
              "ff": {
                "marketFF": {
                  "ltpc":        {"ltp": 150.0, ...},
                  "eFeedDetails":{"oi": 123456, ...},
                  "marketLevel": {
                    "bidAskQuote": [
                      {"bidP": 149.5, "askP": 150.5, "bidQ": 100, "askQ": 50},
                      ...  (5 levels)
                    ]
                  },
                  "optionGreeks": {
                    "delta": 0.5078,
                    "gamma": 0.0007,
                    "theta": -8.5499,
                    "vega":  16.7691,
                    "iv":    0.1523
                  }
                }
              }
            }
          }
        }
        """
        try:
            feeds = message.get("feeds", {})

            for symbol, feed_data in feeds.items():

                market_ff = (
                    feed_data
                    .get("ff", {})
                    .get("marketFF", {})
                )

                # ── LTP ──────────────────────────────────────
                ltp = (
                    market_ff
                    .get("ltpc", {})
                    .get("ltp", 0.0)
                )

                # ── OI ───────────────────────────────────────
                oi = (
                    market_ff
                    .get("eFeedDetails", {})
                    .get("oi", 0)
                )

                # ── Live Greeks from Upstox ───────────────────
                greeks_raw = market_ff.get("optionGreeks", {})
                greeks = {
                    "delta": greeks_raw.get("delta", 0.0),
                    "gamma": greeks_raw.get("gamma", 0.0),
                    "theta": greeks_raw.get("theta", 0.0),
                    "vega":  greeks_raw.get("vega",  0.0),
                    "iv":    greeks_raw.get("iv",    0.0),
                }

                # ── 5-Level Bid/Ask Depth ─────────────────────
                depth_levels = (
                    market_ff
                    .get("marketLevel", {})
                    .get("bidAskQuote", [])
                )

                bids = []
                asks = []
                for level in depth_levels[:BID_ASK_LEVELS]:
                    bid_p = level.get("bidP", 0)
                    ask_p = level.get("askP", 0)
                    bid_q = level.get("bidQ", 0)
                    ask_q = level.get("askQ", 0)
                    if bid_p:
                        bids.append({"price": bid_p, "qty": bid_q})
                    if ask_p:
                        asks.append({"price": ask_p, "qty": ask_q})

                # ── Store Latest Data ─────────────────────────
                self.last_ticks[symbol] = {
                    "ltp":   ltp,
                    "oi":    oi,
                    "iv":    greeks["iv"],
                    "delta": greeks["delta"],
                    "gamma": greeks["gamma"],
                    "theta": greeks["theta"],
                    "vega":  greeks["vega"],
                    "bids":  bids,
                    "asks":  asks,
                    "ts":    datetime.now()
                }

                # ── Update Spot Price if Nifty Index ──────────
                if "Nifty 50" in symbol or INDEX_SYMBOL == symbol:
                    self.spot_price = ltp

                # ── Fire Callbacks ────────────────────────────
                self.on_tick(symbol, ltp, oi, greeks)
                if bids or asks:
                    self.on_depth(symbol, bids, asks)

                # ── Log Greeks (debug only) ───────────────────
                if greeks["delta"] != 0:
                    logger.debug(
                        f"[TICK] {symbol} | LTP={ltp} | OI={oi} | "
                        f"Δ={greeks['delta']} Γ={greeks['gamma']} "
                        f"Θ={greeks['theta']} ν={greeks['vega']} "
                        f"IV={round(greeks['iv']*100,1)}%"
                    )

        except Exception as e:
            logger.error(f"[WS] Message parse error: {e}", exc_info=True)

    def _on_error(self, error):
        logger.error(f"[WS] Stream error: {error}")
        self.connected = False

    def _on_close(self):
        logger.warning("[WS] Stream closed. Will attempt reconnect...")
        self.connected = False
        time.sleep(5)
        self.connect()

    # ─── REST Greeks Fallback (every 30s) ────────────────────

    def _greeks_rest_poll(self):
        """
        Background thread: polls REST Greeks endpoint every 30s.
        Fills in Greeks for any symbol missing them from WebSocket.
        Rate limit: 50 req/sec, 500/min — 1 req/30s is well within.
        """
        headers = {
            "Authorization": f"Bearer {UPSTOX_ACCESS_TOKEN}",
            "Accept":        "application/json"
        }
        while self.connected:
            try:
                # Only poll option symbols (not index)
                option_symbols = [
                    s for s in self.subscriptions
                    if "NSE_FO" in s
                ]
                if option_symbols:
                    # Upstox API uses comma-separated instrument keys
                    keys_param = ",".join(option_symbols[:50])
                    resp = requests.get(
                        GREEKS_REST_URL,
                        headers=headers,
                        params={"instrument_key": keys_param},
                        timeout=5
                    )
                    if resp.status_code == 200:
                        data = resp.json().get("data", {})
                        for symbol, g_data in data.items():
                            if symbol in self.last_ticks:
                                tick = self.last_ticks[symbol]
                                # Only update if WebSocket Greeks are zero/stale
                                if tick.get("delta", 0) == 0:
                                    tick["delta"] = g_data.get("delta", 0)
                                    tick["gamma"] = g_data.get("gamma", 0)
                                    tick["theta"] = g_data.get("theta", 0)
                                    tick["vega"]  = g_data.get("vega",  0)
                                    tick["iv"]    = g_data.get("iv",    0)
                                    logger.info(
                                        f"[REST GREEKS] Updated {symbol} | "
                                        f"Δ={tick['delta']} Γ={tick['gamma']} "
                                        f"Θ={tick['theta']} ν={tick['vega']}"
                                    )
                    else:
                        logger.warning(
                            f"[REST GREEKS] HTTP {resp.status_code}: {resp.text[:100]}"
                        )
            except Exception as e:
                logger.error(f"[REST GREEKS] Poll error: {e}")

            time.sleep(GREEKS_POLL_INTERVAL)

    # ─── Subscribe ────────────────────────────────────────────

    def subscribe(self, instrument_keys: list):
        """Add instruments and subscribe in full mode."""
        new_keys = [k for k in instrument_keys if k not in self.subscriptions]
        for key in new_keys:
            self.subscriptions.add(key)

        if self.connected and self.streamer and new_keys:
            self.streamer.subscribe(new_keys, "full")
            logger.info(f"[WS] Subscribed {len(new_keys)} new instruments.")

    # ─── Connect ──────────────────────────────────────────────

    def connect(self):
        """
        Establish V3 WebSocket via official Upstox Python SDK.
        Uses MarketDataStreamerV3 — handles protobuf decoding internally.
        """
        try:
            logger.info("[WS] Initialising MarketDataStreamerV3...")

            self.streamer = upstox_client.MarketDataStreamerV3(
                api_client      = self._api_client,
                instrument_keys = list(self.subscriptions) or [INDEX_SYMBOL],
                mode            = "full"
            )

            # Register event handlers
            self.streamer.on("open",    self._on_open)
            self.streamer.on("message", self._on_message)
            self.streamer.on("error",   self._on_error)
            self.streamer.on("close",   self._on_close)

            # Connect in background thread
            ws_thread = threading.Thread(
                target = self.streamer.connect,
                daemon = True,
                name   = "DhanushWS"
            )
            ws_thread.start()
            logger.info("[WS] WebSocket thread started (MarketDataStreamerV3).")

            # Wait for connection to establish
            time.sleep(3)

            # Start REST Greeks fallback poller
            self._greeks_thread = threading.Thread(
                target = self._greeks_rest_poll,
                daemon = True,
                name   = "DhanushGreeksPoller"
            )
            self._greeks_thread.start()
            logger.info("[WS] REST Greeks fallback poller started.")

        except Exception as e:
            logger.error(f"[WS] Connection failed: {e}", exc_info=True)
            raise

    # ─── Data Accessors ───────────────────────────────────────

    def get_best_ask(self, symbol: str) -> float:
        """
        LOWEST ask from 5 levels → used for entry fill.
        Falls back to LTP if no depth available.
        """
        tick  = self.last_ticks.get(symbol, {})
        asks  = tick.get("asks", [])
        if asks:
            return min(a["price"] for a in asks)
        return tick.get("ltp", 0.0)

    def get_best_bid(self, symbol: str) -> float:
        """
        HIGHEST bid from 5 levels → used for exit fill and MTM.
        Falls back to LTP if no depth available.
        """
        tick  = self.last_ticks.get(symbol, {})
        bids  = tick.get("bids", [])
        if bids:
            return max(b["price"] for b in bids)
        return tick.get("ltp", 0.0)

    def get_ltp(self, symbol: str) -> float:
        """Last traded price."""
        return self.last_ticks.get(symbol, {}).get("ltp", 0.0)

    def get_oi(self, symbol: str) -> int:
        """Open interest."""
        return self.last_ticks.get(symbol, {}).get("oi", 0)

    def get_greeks(self, symbol: str) -> dict:
        """
        Returns live Greeks dict for symbol.
        {delta, gamma, theta, vega, iv}
        Primary: WebSocket tick.
        Fallback: REST poller updates same dict every 30s.
        """
        tick = self.last_ticks.get(symbol, {})
        return {
            "delta": tick.get("delta", 0.0),
            "gamma": tick.get("gamma", 0.0),
            "theta": tick.get("theta", 0.0),
            "vega":  tick.get("vega",  0.0),
            "iv":    tick.get("iv",    0.0),
        }

    def get_full_tick(self, symbol: str) -> dict:
        """
        Returns complete tick data for a symbol.
        """
        return self.last_ticks.get(symbol, {})

    def close(self):
        """Gracefully close WebSocket."""
        try:
            if self.streamer:
                self.streamer.disconnect()
        except Exception:
            pass
        self.connected = False
        logger.info("[WS] WebSocket closed.")
