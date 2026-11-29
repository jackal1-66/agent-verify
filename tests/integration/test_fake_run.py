"""A full run with the fake backend through the CLI: plan, run, resume, refuse mismatches."""

import csv
import json
from pathlib import Path

import pytest

from agent_verify.cli import main
from agent_verify.run.config import load_config
from agent_verify.run.runner import TRACES_FILE, plan
from agent_verify.run.traces import read_traces
from agent_verify.tasks.store import load_tasks

ROOT = Path(__file__).resolve().parents[2]


def write_config(tmp_path: Path, **overrides: str) -> Path:
    values = {
        "output_dir": str(tmp_path / "run"),
        "samples": "2",
        "temperature": "0.7",
        "tasks": "v1",
        "variants": "[]",
    } | overrides
    path = tmp_path / "fake.toml"
    path.write_text(
        f"""
[run]
name = "it"
tasks_dir = "{ROOT / "tasks" / values["tasks"]}"
output_dir = "{values["output_dir"]}"
split = "dev"
families = ["cancel_event", "noop_or_refuse"]
variants = {values["variants"]}
samples = {values["samples"]}
max_steps = 4
max_retries = 2
workers = 4

[model]
backend = "fake"
name = "fake/smoke"
revision = "none"
fake_failure_rate = 0.05

[sampling]
temperature = {values["temperature"]}
"""
    )
    return path


def test_run_resume_and_idempotence(tmp_path: Path) -> None:
    config_path = write_config(tmp_path)
    config = load_config(config_path)
    expected = {item.key for item in plan(config, load_tasks(config.run.tasks_dir))}
    # 5 dev tasks per family; cancel_event has 7 variants, noop_or_refuse 6 (no distractor).
    assert len(expected) == (5 * 7 + 5 * 6) * 2

    assert main(["run", str(config_path), "--limit", "30"]) == 0
    traces = tmp_path / "run" / TRACES_FILE
    assert len(read_traces(traces)) == 30

    assert main(["run", str(config_path)]) == 0
    records = read_traces(traces)
    assert {r.key for r in records} == expected
    assert len(records) == len(expected)

    assert main(["run", str(config_path)]) == 0
    assert len(read_traces(traces)) == len(expected)

    record = records[0]
    assert record.schema_version == 1
    assert record.model == "fake/smoke" and record.sampling.temperature == 0.7
    assert record.code_version and record.task_set
    terminations = {r.termination for r in records}
    assert "final_answer" in terminations
    assert terminations <= {"final_answer", "format_error", "timeout"}

    results = tmp_path / "results"
    assert main(["report", str(tmp_path / "run"), "--out", str(results)]) == 0
    for name in ("report.md", "summary.json", "success.csv", "false_positives.jsonl"):
        assert (results / name).exists(), name
    for figure in ("success_by_criterion", "variant_failures", "failure_taxonomy"):
        assert (results / f"{figure}.png").stat().st_size > 0
    summary = json.loads((results / "summary.json").read_text())
    assert summary[0]["model"] == "fake/smoke" and summary[0]["n_tasks"] == 10

    family = sorted(summary[0]["per_family"])[0]
    subset = tmp_path / "subset"
    assert main(["report", str(tmp_path / "run"), "--out", str(subset), "--families", family]) == 0
    restricted = json.loads((subset / "summary.json").read_text())
    assert list(restricted[0]["per_family"]) == [family]
    assert restricted[0]["n_tasks"] < 10
    with pytest.raises(ValueError, match="unknown families"):
        main(["report", str(tmp_path / "run"), "--out", str(subset), "--families", "nope"])


def test_resume_with_a_different_config_is_refused(tmp_path: Path) -> None:
    assert main(["run", str(write_config(tmp_path)), "--limit", "2"]) == 0
    hotter = write_config(tmp_path, temperature="1.0")
    with pytest.raises(ValueError, match="different configuration"):
        main(["run", str(hotter)])


def test_report_refuses_more_runs_than_colours(tmp_path: Path) -> None:
    runs = [str(tmp_path / f"run{i}") for i in range(9)]
    with pytest.raises(ValueError, match="at most 8 runs"):
        main(["report", *runs, "--out", str(tmp_path / "results")])


def test_report_pools_runs_joined_with_plus(tmp_path: Path) -> None:
    dirs = [tmp_path / "a", tmp_path / "b", tmp_path / "c"]
    for directory, samples in zip(dirs, ["1", "1", "2"], strict=True):
        config = write_config(tmp_path, output_dir=str(directory), samples=samples)
        assert main(["run", str(config)]) == 0
    out = tmp_path / "pooled"
    assert main(["report", f"{dirs[0]}+{dirs[1]}", str(dirs[2]), "--out", str(out)]) == 0
    pooled, single = json.loads((out / "summary.json").read_text())
    assert pooled["model"] == "fake/smoke (pooled over 2 runs)"
    assert pooled["samples_per_task"] == 2 == single["samples_per_task"]
    assert "`" + str(dirs[0]) + "` + `" + str(dirs[1]) + "`" in (out / "report.md").read_text()
    with (out / "seeds.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert [row["runs"] for row in rows] == ["2", "1"]
    assert rows[0]["difference: outcome"] == ""
    assert rows[1]["difference: outcome"] != ""
    single_out = tmp_path / "single"
    assert main(["report", str(dirs[0]), str(dirs[2]), "--out", str(single_out)]) == 0
    assert not (single_out / "seeds.csv").exists()
    with pytest.raises(ValueError, match="cannot pool"):
        main(["report", f"{dirs[0]}+{dirs[2]}", "--out", str(out)])


def test_report_concatenates_runs_on_different_task_sets(tmp_path: Path) -> None:
    dirs = {}
    for tasks, samples in [("v1", "1"), ("v1-seed1", "1"), ("v2", "2")]:
        dirs[tasks] = tmp_path / tasks
        config = write_config(tmp_path, output_dir=str(dirs[tasks]), samples=samples, tasks=tasks)
        assert main(["run", str(config)]) == 0
    out = tmp_path / "combined"
    assert main(["report", f"{dirs['v1']}+{dirs['v1-seed1']}", "--out", str(out)]) == 0
    (combined,) = json.loads((out / "summary.json").read_text())
    assert combined["model"] == "fake/smoke (on 2 task sets)"
    assert combined["samples_per_task"] == 1
    ids = set(combined["per_task"])
    assert any(i.startswith("v1/") for i in ids) and any(i.startswith("v1-seed1/") for i in ids)
    with pytest.raises(ValueError, match="cannot combine"):
        main(["report", f"{dirs['v1']}+{dirs['v2']}", "--out", str(out)])
    with pytest.raises(ValueError, match="same number of runs"):
        main(["report", f"{dirs['v1']}+{dirs['v1']}+{dirs['v1-seed1']}", "--out", str(out)])


def test_report_on_a_run_of_some_variants(tmp_path: Path) -> None:
    run_dir = tmp_path / "faults"
    variants = '["original", "repeat", "transient_error", "ambiguous_error"]'
    config = write_config(tmp_path, output_dir=str(run_dir), tasks="v4", variants=variants)
    assert main(["run", str(config)]) == 0
    out = tmp_path / "out"
    assert main(["report", str(run_dir), "--out", str(out)]) == 0
    report = (out / "report.md").read_text()
    assert "ran only the variants original, repeat, transient_error, ambiguous_error" in report
    with (out / "per_variant.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    # noop_or_refuse has no fault variants, cancel_event has both.
    assert [r["variant"] for r in rows] == [
        "original",
        "ambiguous_error",
        "repeat",
        "transient_error",
    ]
    with (out / "variant_failures.csv").open() as handle:
        (failures,) = list(csv.DictReader(handle))
    assert set(failures) == {"model", "ambiguous_error", "repeat", "transient_error"}
