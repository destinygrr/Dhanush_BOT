# ============================================================
# DHANUSH BOT — config.py
# All constants, thresholds, risk parameters
# ============================================================

import os
from dotenv import load_dotenv

load_dotenv()

# ─── BROKER CREDENTIALS ─────────────────────────────────────
UPSTOX_API_KEY       = os.getenv("UPSTOX_API_KEY")
UPSTOX_API_SECRET    = os.getenv("UPSTOX_API_SECRET")
UPSTOX_ACCESS_TOKEN  = os.getenv("UPSTOX_ACCESS_TOKEN")

# ─── TELEGRAM ───────────────────────────────────────────────
TELEGRAM_BOT_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID     = os.getenv("TELEGRAM_CHAT_ID")

# ─── INSTRUMENT ─────────────────────────────────────────────
INDEX_NAME           = "NIFTY"
EXCHANGE             = "NSE_INDEX"
INDEX_SYMBOL         = "NSE_INDEX|Nifty 50"
OPTION_EXCHANGE      = "NSE_FO"

# ─── PAPER TRADING ──────────────────────────────────────────
PAPER_CAPITAL        = 20_000.0        # ₹20,000 paper capital
LOT_SIZE             = 65              # Nifty lot size
MAX_TRADES_PER_DAY   = 2              # Maximum trades per day
MAX_OPEN_POSITIONS   = 1              # Only 1 open trade at a time

# ─── RISK MANAGEMENT ────────────────────────────────────────
SL_PERCENT           = 15.0           # 15% SL on premium paid
TRAIL_SL_TRIGGER     = 1_100.0        # Trail SL when MTM hits ₹1,100
EXPIRY_SL_PERCENT    = 15.0           # Same SL on expiry day
NEXT_EXPIRY_ON_EXP   = True           # Buy next week expiry on expiry day

# ─── STRATEGY THRESHOLDS ────────────────────────────────────
OI_CHANGE_10MIN      = 10.0           # OI velocity: 10% in 10 mins
OI_CHANGE_15MIN      = 15.0           # OI velocity: 15% in 15 mins
OI_CHANGE_30MIN      = 25.0           # OI velocity: 25% in 30 mins
ATM_STRIKES_RANGE    = 2              # ATM ± 2 strikes to monitor
STRIKE_STEP          = 50             # Nifty strike step = 50
GAMMA_THRESHOLD      = 0.03           # Min Gamma to confirm acceleration
DELTA_POSITIVE_MIN   = 0.35          # Min Delta for CE buy
DELTA_NEGATIVE_MAX   = -0.35         # Max Delta for PE buy

# ─── TIMING ─────────────────────────────────────────────────
MARKET_OPEN          = "09:20"        # Start scanning
MARKET_CLOSE         = "15:15"        # Force close all positions
NO_NEW_TRADE_AFTER   = "14:30"        # No new entry after this time
RISK_FREE_RATE       = 0.065          # 6.5% risk-free rate (Indian repo)

# ─── BID/ASK LEVELS ─────────────────────────────────────────
BID_ASK_LEVELS       = 5             # 5 levels depth

# ─── FILES ──────────────────────────────────────────────────
JOURNAL_FILE         = "dhanush_journal.csv"
LOG_FILE             = "dhanush_bot.log"
