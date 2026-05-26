import os
from urllib.parse import quote_plus
from dotenv import load_dotenv

load_dotenv()

_mongo_user = os.getenv("MONGO_USER")
_mongo_password = os.getenv("MONGO_PASSWORD")
_mongo_base = os.getenv("MONGO_URI", "mongodb://localhost:27017")

if _mongo_user and _mongo_password:
    # Strip any existing userinfo from the URI, then inject encoded credentials
    # Handles: mongodb+srv://host, mongodb+srv://@host, mongodb+srv://user:pass@host
    _scheme = "mongodb+srv://" if _mongo_base.startswith("mongodb+srv://") else "mongodb://"
    _after_scheme = _mongo_base[len(_scheme):]
    _host_part = _after_scheme.split("@", 1)[-1]  # take everything after last @
    _creds = f"{quote_plus(_mongo_user)}:{quote_plus(_mongo_password)}"
    MONGO_URI = f"{_scheme}{_creds}@{_host_part}"
else:
    MONGO_URI = _mongo_base
DB_NAME = "NBAR2D2"

ODDS_API_KEY = os.getenv("ODDS_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
BANKROLL = float(os.getenv("BANKROLL", "1000"))

# Model constants
EDGE_THRESHOLD = 0.12   # raised from 0.05 — covers house vig + model error margin
BACK_TO_BACK_PENALTY = 0.10
LOOKBACK_GAMES = 10
KELLY_FRACTION = 0.25
MAX_BET_PCT = 0.05

# NBA.com anti-bot headers
NBA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.nba.com/",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "application/json, text/plain, */*",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
    "Origin": "https://www.nba.com",
    "Connection": "keep-alive",
}

ODDS_API_BASE = "https://api.the-odds-api.com/v4"
ODDS_MARKETS = "player_points,player_rebounds,player_assists"
ODDS_REGIONS = "us"

ESPN_INJURIES_URL = "https://www.espn.com/nba/injuries"

# Bet quality filters
BET_FILTERS = {
    "min_edge": 0.12,
    "min_confidence": 5.0,
    "max_bets_per_player_stat_side": 1,  # strict deduplication
}

# Strings ESPN returns that mean "player will not play"
INJURY_OUT_STATUSES = {"out", "inactive", "did not play", "dnp", "doubtful"}

# Actuals collection (post-game box scores)
ACTUALS_CONFIG = {
    "collection_hour_et": 23,          # 11PM ET
    "retry_interval_min": 30,
    "max_retries": 4,                  # retries until 2AM ET
    "outlier_std_threshold": 2.5,      # stat > 2.5 std_dev = outlier
    "outlier_weight": 0.5,             # reduced weight for outliers in avg
    "overtime_weight": 0.7,            # reduced weight for OT games in minutes
    "bias_min_games": 3,               # minimum games before BiasCorrector activates
    "bias_max_correction": 0.25,       # max ±25% bias correction
}

# Variance penalty for confidence score
VARIANCE_PENALTY_CONFIG = {
    "high_cv_threshold":   0.40,
    "medium_cv_threshold": 0.25,
    "high_cv_penalty":     0.75,
    "medium_cv_penalty":   0.88,
}

ALERTING_CONFIG = {
    "enabled": True,
    "on_run_failure": True,    # alert when a scheduler job raises an exception
    "on_no_games": False,      # do NOT alert when there are no games (normal off-season)
    "on_no_value_bets": False, # do NOT alert when no value bets found
}

MODEL_LIMITATIONS = {
    "unpredictable": [
        "Outlier games beyond 2.5 historical std_dev",
        "Unannounced DNP by coach decision",
        "Injuries during warmup post injury report",
        "Overtime games — distorts minutes and counting stats",
        "Last-minute lineup changes not reported",
        "Isolated catastrophic shooting nights (e.g. Harden 2-10 FG)",
    ],
    "mitigated_by": {
        "injury_status_normalization": "Blocks OUT/Inactive/DNP with string normalization",
        "variance_penalty": "Reduces confidence for high-variance players",
        "min_edge_0.12": "Filters props without real expected value vs house vig",
        "min_confidence_5.0": "Blocks low-confidence bets even with high edge",
        "deduplication_by_side": "1 optimal line per player/stat/side",
        "bias_corrector": "Corrects systematic biases after 3+ games of data",
        "blowout_filter": "Reduces projection + confidence when spread > 10pts",
        "6pm_accionable_only": "Injury/lineup confirmed before bet recommendation",
        "dnp_risk_detector": "High minute variance → confidence penalty",
    },
}

# Blowout adjustment config — based on day 7 evidence (SAS +21, Vassell LOSS)
BLOWOUT_CONFIG = {
    "thresholds": {
        "comfortable":   8.0,   # spread 8-10 → minor adjustment
        "blowout_risk":  10.0,  # spread > 10 → BLOWOUT_RISK (day 7 was +21)
        "massacre_risk": 18.0,  # spread > 18 → extreme — filter all pts bets
    },
    # Players averaging < 25 min are more exposed to garbage time
    "low_minutes_extra_penalty_threshold": 25.0,
    "low_minutes_extra_penalty": 0.03,
    # Underdog: loses minutes in Q4 (reduced stats)
    "underdog_factors": {
        "comfortable":   {"pts": 0.97, "reb": 0.98, "ast": 0.98},
        "blowout_risk":  {"pts": 0.88, "reb": 0.92, "ast": 0.95},
        "massacre_risk": {"pts": 0.80, "reb": 0.85, "ast": 0.90},
    },
    # Favorite: reduces offensive intensity when winning big (day 7 Vassell evidence)
    "favorite_factors": {
        "comfortable":   {"pts": 1.00, "reb": 1.00, "ast": 1.02},
        "blowout_risk":  {"pts": 0.95, "reb": 0.98, "ast": 1.03},
        "massacre_risk": {"pts": 0.88, "reb": 0.94, "ast": 1.05},
    },
    "confidence_modifiers": {
        "underdog": {
            "comfortable": 0.95,
            "blowout_risk": 0.80,
            "massacre_risk": 0.65,
        },
        "favorite": {
            "comfortable": 0.98,
            "blowout_risk": 0.88,
            "massacre_risk": 0.78,
        },
    },
}

# Minutes adjustment config
MINUTES_CONFIG = {
    "dnp_threshold_min": 5,         # logs with min < 5 treated as DNP, excluded
    "role_thresholds": {"starter": 30, "rotation": 18},  # < 18 → bench
    "confidence_modifiers": {"starter": 1.00, "rotation": 0.88, "bench": 0.70},
    "injury_modifiers": {
        "Active": 1.00, "Probable": 1.00,
        "Questionable": 0.85, "Doubtful": 0.65, "Out": 0.00,
    },
    "high_variance_std_threshold": 8.0,
    "high_variance_confidence_penalty": 0.85,
}

# Shooting efficiency adjustment config (pts only)
SHOOTING_CONFIG = {
    "min_sample_games": 5,      # minimum logs needed to apply adjustment
    "recent_window": 5,         # L5 games for recent ts_pct
    "thresholds": {
        "hot_streak":  0.05,    # ts_deviation > +0.05
        "cold_streak": -0.05,   # ts_deviation < -0.05
        "slump":       -0.10,   # ts_deviation < -0.10
    },
    "pts_modifiers": {
        "hot_streak": 1.05, "normal": 1.00, "cold_streak": 0.92, "slump": 0.85,
    },
    "confidence_modifiers": {
        "hot_streak": 1.00, "normal": 1.00, "cold_streak": 0.92, "slump": 0.82,
    },
}
