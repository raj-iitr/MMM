"""All business rules in one place - easy to change live."""
import os

from dotenv import load_dotenv

load_dotenv()

RULES = {
    "total_budget": 300.0,
    "min_spend": {"Television": 80.0},
    "max_change_pct": 0.25,
    "tolerance": 1e-6,
    # Uncertainty criterion: relative CI width above this, or CI lower bound below 1.0 (break-even)
    "max_rel_ci_width": 0.5,
    "breakeven_roas": 1.0,
}

MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
BASE_URL = "https://openrouter.ai/api/v1"
AUDIT_FILE = "audit.log"  # override with env AUDIT_FILE
DEFAULT_REQUEST = "Reallocate my budget to improve marketing effectiveness without increasing total expenditure."

LIMITATIONS = [
    "Marginal ROAS is a local estimate; moves of up to 25% go beyond where it is reliable.",
    "No credible interval is given for marginal ROAS; the ROAS interval is used as a proxy.",
    "No response curves, channel interactions, seasonality or time period were supplied.",
    "ROAS definition (revenue vs profit) is not stated.",
    "This is a directional recommendation, not a forecast. No uplift figure is claimed.",
]
