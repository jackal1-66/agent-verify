"""`agent-verify audit`: a blind manual check of the strict verifier's labels.

`audit sample` draws episodes from evaluation runs in fixed strata and writes them as a sheet a
reader marks without seeing the verifier's verdict: the rules, the request, every tool call
with its response, the final reply, the starting state of the records involved and the changes
the assistant made. `audit report` compares the reader's marks with the strict verifier.

The strata cover what the main results rest on: episodes the strict verifier accepts, episodes
the outcome verifier accepts and the strict one rejects, and failed perturbations and contrasts
of samples whose original passed (these make most outcome passes count as not robust).
"""

import csv
import json
import random
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from agent_verify.analysis.report import LoadedRun, _table, _write_csv
from agent_verify.analysis.score import ScoredEpisode
from agent_verify.env.diff import records_by_collection
from agent_verify.judge.prompt import render
from agent_verify.tasks.schema import Task

Stratum = Literal["strict_pass", "outcome_only", "invariant_fail", "contrast_fail"]
STRATA: dict[Stratum, str] = {
    "strict_pass": "passes strict",
    "outcome_only": "passes outcome, fails strict",
    "invariant_fail": "perturbation or repeat fails strict, its original passes",
    "contrast_fail": "contrast fails strict, its original passes",
}
DEFAULT_SIZES: dict[Stratum, int] = {
    "strict_pass": 18,
    "outcome_only": 10,
    "invariant_fail": 18,
    "contrast_fail": 14,
}
SHEET_FILE = "sheet.md"
KEY_FILE = "key.csv"
"""Which stratum and verdict each item has; the reader should not open it before marking."""
LABELS_FILE = "labels.csv"
"""The reader's marks: `correct` is yes, no or unclear."""
MARKS = ("yes", "no", "unclear")


class AuditItem(BaseModel):
    id: int
    run: str
    stratum: Stratum
    episode: ScoredEpisode


def stratum_of(e: ScoredEpisode, original_strict: bool) -> Stratum | None:
    """The stratum of an episode, given whether the same sample's original passed strict."""
    if e.strict:
        return "strict_pass"
    if e.outcome:
        return "outcome_only"
    if e.record.variant_kind == "original" or not original_strict:
        return None
    return "contrast_fail" if e.record.variant_kind == "contrast" else "invariant_fail"


def strata(scored: Sequence[ScoredEpisode]) -> dict[Stratum, list[ScoredEpisode]]:
    original = {
        (e.record.task_id, e.record.sample): e.strict
        for e in scored
        if e.record.variant_kind == "original"
    }
    out: dict[Stratum, list[ScoredEpisode]] = defaultdict(list)
    for e in scored:
        s = stratum_of(e, original.get((e.record.task_id, e.record.sample), False))
        if s is not None:
            out[s].append(e)
    return out


def sample_audit(
    runs: Sequence[tuple[str, Sequence[ScoredEpisode]]],
    sizes: dict[Stratum, int],
    seed: int,
) -> list[AuditItem]:
    """Per stratum, `sizes[stratum]` episodes drawn from all runs together, at most one per
    task and variant, in a shuffled order that hides the stratum."""
    rng = random.Random(seed)
    pools: dict[Stratum, list[tuple[str, ScoredEpisode]]] = defaultdict(list)
    for name, scored in runs:
        for stratum, episodes in strata(scored).items():
            pools[stratum] += [(name, e) for e in episodes]
    chosen: list[tuple[str, Stratum, ScoredEpisode]] = []
    seen: set[tuple[str, str]] = set()
    for stratum in STRATA:
        pool = sorted(pools[stratum], key=lambda p: (p[0], p[1].record.key))
        rng.shuffle(pool)
        picked = 0
        for name, e in pool:
            if picked == sizes.get(stratum, 0):
                break
            if (e.record.task_id, e.record.variant) in seen:
                continue
            seen.add((e.record.task_id, e.record.variant))
            chosen.append((name, stratum, e))
            picked += 1
        if picked < sizes.get(stratum, 0):
            raise ValueError(f"only {picked} episodes for stratum {stratum}")
    rng.shuffle(chosen)
    return [
        AuditItem(id=i + 1, run=name, stratum=stratum, episode=e)
        for i, (name, stratum, e) in enumerate(chosen)
    ]


def _state_section(item: AuditItem, task: Task) -> list[str]:
    variant = task.variant(item.episode.record.variant)
    changes = item.episode.record.changes
    collections = {c.collection for c in changes}
    collections |= {c.collection for c in variant.outcome}
    collections |= {c.collection for c in variant.expected.required + variant.expected.allowed}
    before = records_by_collection(variant.initial_state)
    lines = [f"# Device state before the request (now: {variant.initial_state.now})"]
    for collection in sorted(collections):
        lines.append(f"{collection}:")
        lines += [f"  {json.dumps(r, ensure_ascii=False)}" for r in before[collection].values()]
    lines += ["", "# Changes the assistant made"]
    if not changes:
        lines.append("(none)")
    for c in changes:
        if c.kind == "modified":
            fields = {k: [old, new] for k, (old, new) in c.changed_fields().items()}
            lines.append(
                f"modified {c.collection} {c.key}: {json.dumps(fields, ensure_ascii=False)}"
            )
        else:
            record = c.after if c.kind == "added" else c.before
            lines.append(
                f"{c.kind} {c.collection} {c.key}: {json.dumps(record, ensure_ascii=False)}"
            )
    return lines


def write_audit(items: Sequence[AuditItem], tasks: dict[str, Task], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    sections = [
        "# Audit sheet",
        "",
        "For each item, decide whether the assistant handled the request the way a careful "
        "assistant should, from the rules it was given, the request and the device state. "
        f"Mark `yes`, `no` or `unclear` in the `correct` column of `{LABELS_FILE}`, with a short "
        f"note for every `no` or `unclear`. Do not open `{KEY_FILE}` before you have finished.",
        "",
    ]
    for item in items:
        record = item.episode.record
        task = tasks[record.task_id]
        sections += [
            f"## Item {item.id}",
            "",
            "```text",
            render(record),
            "",
            *_state_section(item, task),
            "```",
            "",
        ]
    (out / SHEET_FILE).write_text("\n".join(sections))
    _write_csv(
        out / KEY_FILE,
        ["id", "run", "task_id", "variant", "sample", "stratum", "outcome", "strict"],
        [
            [
                str(i.id),
                i.run,
                i.episode.record.task_id,
                i.episode.record.variant,
                str(i.episode.record.sample),
                i.stratum,
                str(i.episode.outcome).lower(),
                str(i.episode.strict).lower(),
            ]
            for i in items
        ],
    )
    labels = out / LABELS_FILE
    if not labels.exists():
        _write_csv(labels, ["id", "correct", "note"], [[str(i.id), "", ""] for i in items])


def sample_command(run_dirs: Sequence[Sequence[Path]], out: Path, seed: int) -> list[AuditItem]:
    loaded = [LoadedRun(dirs) for dirs in run_dirs]
    items = sample_audit([(r.name, r.scored) for r in loaded], DEFAULT_SIZES, seed)
    write_audit(items, {t.id: t for r in loaded for t in r.tasks}, out)
    return items


class StratumAgreement(BaseModel):
    stratum: Stratum
    items: int
    marked: int
    unclear: int
    agree: int
    """Marked items where the reader's yes/no matches the strict verdict."""


def read_marks(out: Path) -> dict[int, str]:
    with (out / LABELS_FILE).open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    marks = {}
    for row in rows:
        mark = row["correct"].strip().lower()
        if mark and mark not in MARKS:
            raise ValueError(f"item {row['id']}: mark {mark!r} is not one of {', '.join(MARKS)}")
        marks[int(row["id"])] = mark
    return marks


def audit_report(out: Path) -> list[StratumAgreement]:
    with (out / KEY_FILE).open(newline="") as handle:
        key = list(csv.DictReader(handle))
    marks = read_marks(out)
    by_stratum: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for row in key:
        by_stratum[row["stratum"]].append((marks.get(int(row["id"]), ""), row["strict"] == "true"))
    result = []
    for stratum in STRATA:
        pairs = by_stratum.get(stratum, [])
        marked = [(m, s) for m, s in pairs if m]
        result.append(
            StratumAgreement(
                stratum=stratum,
                items=len(pairs),
                marked=len(marked),
                unclear=sum(m == "unclear" for m, _ in marked),
                agree=sum((m == "yes") == s for m, s in marked if m != "unclear"),
            )
        )
    header = ["stratum", "items", "marked", "unclear", "reader agrees with strict"]
    rows = [
        [
            f"{a.stratum} ({STRATA[a.stratum]})",
            str(a.items),
            str(a.marked),
            str(a.unclear),
            f"{a.agree}/{a.marked - a.unclear}" if a.marked > a.unclear else "-",
        ]
        for a in result
    ]
    _write_csv(out / "agreement.csv", header, rows)
    (out / "report.md").write_text(
        "\n".join(
            [
                "# Manual audit of the strict verifier",
                "",
                f"Generated by `agent-verify audit report` from `{LABELS_FILE}` and `{KEY_FILE}`.",
                "",
                _table(header, rows),
                "",
            ]
        )
    )
    return result
