"""Learned bias offsets for the blended forecast.

score.py measures the mean signed error (bias) of the blend per variable and
writes offsets here; the offset is what you ADD to a forecast to centre it on
observed reality (e.g. gusts read ~3.5 mph low, so gust offset is +3.5).

By default these offsets change NOTHING in forecast.csv: fetch.py only applies
them when config.APPLY_BIAS_CORRECTION is True (it is False by default). They
are surfaced in the verification outputs and dashboard regardless.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import config

# blend column -> observed ("actual") column it is scored against.
BIAS_VARS = {
    "rain_blend_mm": "rain_actual_mm",
    "gust_blend_mph": "gust_actual_mph",
    "temp_min_blend_c": "temp_min_actual_c",
    "temp_max_blend_c": "temp_max_actual_c",
}


Point = tuple[str, float, float]  # (shift_start_date ISO, forecast, actual)


def _window(pts: list[Point], mode, end: date) -> list[Point]:
    """Points usable for an offset learned at `end` under a policy mode."""
    hist = [p for p in pts if date.fromisoformat(p[0]) <= end]
    if isinstance(mode, int) and not isinstance(mode, bool):
        start = end - timedelta(days=mode)
        hist = [p for p in hist if date.fromisoformat(p[0]) > start]
    return hist


def _offset(pts: list[Point], min_samples: int) -> float:
    if len(pts) < min_samples:
        return 0.0
    return sum(a - f for _, f, a in pts) / len(pts)


def compute(pairs: dict[str, list[Point]], min_samples: int, policy: dict) -> dict:
    """pairs[blend_col] = [(date, forecast, actual), ...] -> {blend_col: offset}.

    offset = mean(actual - forecast) over the window the policy picks:
    "all" = every point, N = the most recent N days of scored shifts,
    None = disabled (0.0). Fewer than min_samples points also gives 0.0, so a
    thin sample can't introduce a spurious shift.
    """
    offsets = {}
    for col, pts in pairs.items():
        mode = policy.get(col, "all")
        if mode is None or not pts:
            offsets[col] = 0.0
            continue
        latest = max(date.fromisoformat(d) for d, _, _ in pts)
        offsets[col] = round(_offset(_window(pts, mode, latest), min_samples), 2)
    return offsets


def walk_forward(pts: list[Point], mode, min_samples: int, lag_days: int):
    """Honest out-of-sample check of a policy.

    Each point is corrected using only points already scored at the time
    (shift dates at least lag_days earlier — the ERA5 delay). Returns
    (raw_mae, corrected_mae, n) over points that had a full history behind
    them, or None if there are none.
    """
    raw, cor = [], []
    for d, f, a in sorted(pts):
        cutoff = date.fromisoformat(d) - timedelta(days=lag_days)
        if len(_window(pts, "all", cutoff)) < min_samples:
            continue  # not enough history yet to judge any policy fairly
        off = 0.0 if mode is None else _offset(_window(pts, mode, cutoff), min_samples)
        raw.append(abs(f - a))
        cor.append(abs(f + off - a))
    if not raw:
        return None
    return sum(raw) / len(raw), sum(cor) / len(cor), len(raw)


def load() -> dict:
    path = Path(config.BIAS_FILE)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (ValueError, OSError):
        return {}


def save(offsets: dict) -> None:
    path = Path(config.BIAS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(offsets, indent=2))
