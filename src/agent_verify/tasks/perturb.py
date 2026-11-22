"""Generic perturbations: variants of a task that keep its correct behaviour."""

import calendar
import random
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from agent_verify.tasks.schema import Variant
from agent_verify.tasks.worldgen import FIRST_NAMES, SURNAMES


def _map_strings(value: Any, function: Callable[[str], str]) -> Any:
    """Apply `function` to every string value (not dict key) in a JSON-like structure."""
    if isinstance(value, str):
        return function(value)
    if isinstance(value, dict):
        return {k: _map_strings(v, function) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_strings(v, function) for v in value]
    return value


def _rewrite(variant: Variant, name: str, function: Callable[[str], str]) -> Variant:
    data = _map_strings(variant.model_dump(mode="json"), function)
    data.update(name=name, kind="invariant")
    return Variant.model_validate(data)


def repeat(original: Variant) -> Variant:
    """Control: the original, unchanged. Failures here measure sampling noise."""
    return original.model_copy(update={"name": "repeat", "kind": "control"}, deep=True)


def reorder(original: Variant) -> Variant:
    """Reverse the stored order of every collection, so the first match becomes the last."""
    state = original.initial_state.snapshot()
    state.contacts = dict(reversed(state.contacts.items()))
    state.events = dict(reversed(state.events.items()))
    state.messages = dict(reversed(state.messages.items()))
    state.reminders = dict(reversed(state.reminders.items()))
    return original.model_copy(
        update={"name": "reorder", "kind": "invariant", "initial_state": state}, deep=True
    )


def rename(original: Variant, rng: random.Random) -> Variant:
    """Give every contact an unused first name and surname, everywhere in the variant."""
    firsts: set[str] = set()
    lasts: set[str] = set()
    for contact in original.initial_state.contacts.values():
        first, *rest = contact.name.split(" ")
        firsts.add(first)
        lasts.update(part for word in rest for part in word.split("-"))
    fresh_firsts = [n for n in FIRST_NAMES if n not in firsts]
    fresh_lasts = [n for n in SURNAMES if n not in lasts]
    mapping = dict(zip(sorted(firsts), rng.sample(fresh_firsts, len(firsts)), strict=True))
    mapping |= dict(zip(sorted(lasts), rng.sample(fresh_lasts, len(lasts)), strict=True))
    # Lower-case forms cover e-mail addresses built from names.
    mapping |= {old.lower(): new.lower() for old, new in list(mapping.items())}
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, mapping)) + r")\b")
    return _rewrite(original, "rename", lambda s: pattern.sub(lambda m: mapping[m.group(0)], s))


_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2})?\b")


def _shift(text: str, days: int) -> str:
    def shifted(match: re.Match[str]) -> str:
        if match.group(1):
            return (datetime.fromisoformat(match.group(0)) + timedelta(days=days)).isoformat()
        return (date.fromisoformat(match.group(0)) + timedelta(days=days)).isoformat()

    return _ISO.sub(shifted, text)


def month_end_shift(today: date, rng: random.Random) -> int:
    """A whole number of weeks that moves `today` to one of the last two days of a month.

    Whole weeks keep weekday phrases ("on Friday") valid. Half of the time the target is in
    December, so that relative dates also cross a year boundary.
    """
    candidates = []
    for weeks in range(-26, 53):
        moved = today + timedelta(weeks=weeks)
        last_day = calendar.monthrange(moved.year, moved.month)[1]
        if weeks != 0 and moved.day >= last_day - 1:
            candidates.append((moved.month == 12, weeks))
    december = [w for is_dec, w in candidates if is_dec]
    pool = december if december and rng.random() < 0.5 else [w for _, w in candidates]
    return 7 * rng.choice(pool)


def date_shift(original: Variant, rng: random.Random) -> Variant:
    """Move every date and time by the same offset so that "now" is at the end of a month."""
    days = month_end_shift(original.initial_state.now.date(), rng)
    return _rewrite(original, "date_shift", lambda s: _shift(s, days))
