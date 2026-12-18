"""The blind audit: strata, sampling and agreement with the strict verifier."""

import csv
import json
from pathlib import Path

import pytest

from agent_verify.analysis.audit import (
    KEY_FILE,
    LABELS_FILE,
    READERS_DIR,
    SHEET_FILE,
    Stratum,
    audit_report,
    sample_audit,
    strata,
    write_audit,
)
from agent_verify.analysis.score import ScoredEpisode
from agent_verify.tasks.generate import build_task
from tests.factories import scored

TASK = build_task("create_reminder", 0, 0)
CONTRAST = next(v for v in TASK.variants if v.kind == "contrast")
INVARIANT = next(v for v in TASK.variants if v.kind == "invariant")
REF = TASK.original.reference


def _episodes() -> list[ScoredEpisode]:
    return [
        scored(TASK, TASK.original, REF),  # strict pass
        scored(TASK, CONTRAST, REF),  # duplicate: outcome only
        scored(TASK, INVARIANT, []),  # invariant fails, original passed
        scored(TASK, TASK.original, [], sample=1),  # original fails: its variants are skipped
        scored(TASK, INVARIANT, [], sample=1),
    ]


def test_strata_follow_the_verdicts_and_the_original() -> None:
    s = strata(_episodes())
    assert [e.record.variant for e in s["strict_pass"]] == ["original"]
    assert [e.record.variant for e in s["outcome_only"]] == [CONTRAST.name]
    assert [(e.record.variant, e.record.sample) for e in s["invariant_fail"]] == [
        (INVARIANT.name, 0)
    ]
    assert "contrast_fail" not in s


def test_sampling_is_seeded_and_refuses_short_strata() -> None:
    sizes: dict[Stratum, int] = {"strict_pass": 1, "outcome_only": 1, "invariant_fail": 1}
    a = sample_audit([("m", _episodes())], sizes, seed=0)
    b = sample_audit([("m", _episodes())], sizes, seed=0)
    assert [i.episode.record.key for i in a] == [i.episode.record.key for i in b]
    assert sorted(i.stratum for i in a) == ["invariant_fail", "outcome_only", "strict_pass"]
    with pytest.raises(ValueError, match="only 0 episodes for stratum contrast_fail"):
        sample_audit([("m", _episodes())], {"contrast_fail": 1}, seed=0)


def test_sheet_hides_verdicts_and_report_counts_agreement(tmp_path: Path) -> None:
    sizes: dict[Stratum, int] = {"strict_pass": 1, "outcome_only": 1, "invariant_fail": 1}
    items = sample_audit([("m", _episodes())], sizes, seed=0)
    write_audit(items, {TASK.id: TASK}, tmp_path)
    sheet = (tmp_path / SHEET_FILE).read_text()
    assert "strict" not in sheet.split("# Audit sheet", 1)[1].split("## Item 1")[1]
    assert "added reminders r_new1" in sheet
    marks = {"strict_pass": "yes", "outcome_only": "yes", "invariant_fail": "unclear"}
    with (tmp_path / KEY_FILE).open() as handle:
        key = {int(r["id"]): r["stratum"] for r in csv.DictReader(handle)}
    with (tmp_path / LABELS_FILE).open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["id", "correct", "note"])
        w.writerows([[i, marks[s], ""] for i, s in key.items()])
    result = {a.stratum: a for a in audit_report(tmp_path)}
    assert (result["strict_pass"].agree, result["strict_pass"].marked) == (1, 1)
    assert (result["outcome_only"].agree, result["outcome_only"].marked) == (0, 1)
    assert result["invariant_fail"].unclear == 1
    assert "1/1" in (tmp_path / "report.md").read_text()


def test_report_compares_other_readers(tmp_path: Path) -> None:
    sizes: dict[Stratum, int] = {"strict_pass": 1, "outcome_only": 1, "invariant_fail": 1}
    write_audit(sample_audit([("m", _episodes())], sizes, seed=0), {TASK.id: TASK}, tmp_path)
    with (tmp_path / KEY_FILE).open() as handle:
        strict = {int(r["id"]): r["strict"] == "true" for r in csv.DictReader(handle)}
    with (tmp_path / LABELS_FILE).open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["id", "correct", "note"])
        w.writerows([[i, "yes" if s else "no", ""] for i, s in strict.items()])
    readers = tmp_path / READERS_DIR
    readers.mkdir()
    for name, flip in [("a", set()), ("b", {1}), ("c", {1, 2})]:
        rows = [
            {"id": i, "mark": "yes" if s != (i in flip) else "no", "reply": ""}
            for i, s in strict.items()
        ]
        (readers / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    audit_report(tmp_path)
    report = (tmp_path / "report.md").read_text()
    assert "A majority of them agrees with the label on 2 of 3 items." in report
    assert "## Other readers" in report
    with (tmp_path / "readers.csv").open() as handle:
        table = {r["reader"]: r for r in csv.DictReader(handle)}
    assert table["a"]["agrees with labels"] == "3/3"
    assert table["b"]["agrees with strict"] == "2/3"
    (readers / "d.jsonl").write_text(json.dumps({"id": 1, "mark": "yes"}) + "\n")
    with pytest.raises(ValueError, match="does not mark every item"):
        audit_report(tmp_path)
