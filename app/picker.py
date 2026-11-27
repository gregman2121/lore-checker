"""Auto engine picker, the same rules as job-finder's letters.py pick_model: % of the weekly Claude limit left per
day picks the model, and a nearly full 5-hour window means gemini."""
import json
from pathlib import Path

APP = Path(__file__).resolve().parent


def load_config():
    cfg = json.loads((APP / "config.json").read_text(encoding="utf-8"))
    mine = APP / "my_config.json"  # git-ignored local overrides
    if mine.exists():
        cfg.update(json.loads(mine.read_text(encoding="utf-8")))
    return cfg


CFG = load_config()
USAGE = APP.parent / CFG["usage_file"]  # an absolute usage_file replaces the whole path


def read_usage(path=None):
    try:
        return json.loads(Path(path or USAGE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


FRESH_WEEK = 100 / 7  # % per day when nothing is used yet, or no usage numbers are known


def budget_per_day(usage, now):
    """% of the weekly Claude limit left per day until it resets (14.3 = a full, untouched week)."""
    week = usage.get("seven_day")
    if not week or week["resetsAt"] <= now:
        return FRESH_WEEK
    days_left = max((week["resetsAt"] - now) / 86400, 0.25)  # under 6 hours left: treat as 6 hours
    return (1 - week["utilization"]) * 100 / days_left


def pick_model(usage=None, now=None):
    """(model, reason). The first rule whose min_per_day the budget still covers wins."""
    import time
    usage = read_usage() if usage is None else usage
    now = time.time() if now is None else now
    hours5 = usage.get("five_hour")
    cutoff = CFG.get("auto_five_hour_cutoff", 95)
    if hours5 and hours5["resetsAt"] > now and hours5["utilization"] * 100 >= cutoff:
        return "gemini", f"5-hour window at {hours5['utilization'] * 100:.0f}% -> gemini"
    per_day = round(budget_per_day(usage, now), 9)  # (1-0.9)*100 is 9.999..., which would miss the 5%/day rule
    for rule in sorted(CFG["auto_rules"], key=lambda r: -float(r["min_per_day"])):
        if per_day >= float(rule["min_per_day"]):
            return rule["model"], f"{per_day:.1f}%/day left -> {rule['model']}"
    return "gemini", f"{per_day:.1f}%/day left -> gemini"
