"""Dummy MMM results (from the brief). Frozen so agents cannot change them."""
import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Channel:
    name: str
    spend: float        # INR lakh
    roas: float
    ci_low: float       # 90% credible interval
    ci_high: float
    mroas: float        # marginal ROAS


CHANNELS = (
    Channel("Television", 100, 2.4, 2.0, 2.8, 1.8),
    Channel("YouTube", 60, 3.2, 2.1, 4.3, 2.6),
    Channel("Meta", 50, 3.8, 0.8, 6.8, 2.9),
    Channel("Search", 40, 5.1, 4.6, 5.6, 1.2),
    Channel("Programmatic", 50, 1.6, 1.3, 1.9, 0.9),
)


def current_allocation():
    return {c.name: c.spend for c in CHANNELS}


def input_hash(channels=CHANNELS) -> str:
    """Fingerprint of the model inputs. Checked before and after the run."""
    raw = json.dumps([c.__dict__ for c in channels], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()
