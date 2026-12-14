"""MMM inputs, loaded from data/mmm_input.json. Frozen so agents cannot change them."""
import hashlib
import json
import pathlib
from dataclasses import dataclass

DATA_FILE = pathlib.Path(__file__).parent / "data" / "mmm_input.json"


@dataclass(frozen=True)
class Channel:
    name: str
    spend: float        # INR lakh
    roas: float
    ci_low: float       # 90% credible interval
    ci_high: float
    mroas: float        # marginal ROAS


def load_channels(path=DATA_FILE):
    with open(path, encoding="utf-8") as f:
        return tuple(Channel(**row) for row in json.load(f)["channels"])


CHANNELS = load_channels()


def current_allocation():
    return {c.name: c.spend for c in CHANNELS}


def input_hash(channels=CHANNELS) -> str:
    """Fingerprint of the model inputs. Checked before and after the run."""
    raw = json.dumps([c.__dict__ for c in channels], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()
