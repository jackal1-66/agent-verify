from pathlib import Path

import pytest
from pydantic import ValidationError

from agent_verify.agent.backend import SamplingParams, Usage
from agent_verify.run.config import RunConfig, load_config
from agent_verify.run.runner import make_backend
from agent_verify.run.traces import TraceRecord, TraceWriter, read_traces

CONFIG = """
[run]
name = "t"
tasks_dir = "tasks/v1"
output_dir = "runs/t"
split = "dev"
samples = 2

[model]
backend = "vllm"
name = "org/model"
revision = "abc"

[sampling]
temperature = 0.5
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.toml"
    path.write_text(text)
    return path


def test_load_valid_config(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, CONFIG))
    assert config.run.samples == 2 and config.sampling.temperature == 0.5
    assert config.sampling.top_p == SamplingParams().top_p


@pytest.mark.parametrize(
    "broken",
    [
        CONFIG.replace('split = "dev"', 'split = "test"'),
        CONFIG.replace("samples = 2", "samples = 0"),
        CONFIG + "\n[extra]\nx = 1\n",
        CONFIG.replace("temperature = 0.5", "temprature = 0.5"),
        CONFIG.replace('revision = "abc"', 'revision = "abc"\nfake_failure_rate = 0.5'),
        CONFIG.replace('backend = "vllm"', 'backend = "api"'),
        CONFIG.replace('revision = "abc"', 'revision = "abc"\napi_key_env = "K"'),
    ],
)
def test_invalid_configs_are_rejected(tmp_path: Path, broken: str) -> None:
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, broken))


def test_fingerprint_ignores_workers_only(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, CONFIG))
    more_workers = config.model_copy(deep=True)
    more_workers.run.workers = 99
    hotter = config.model_copy(deep=True)
    hotter.sampling.temperature = 1.0
    assert config.fingerprint() == more_workers.fingerprint()
    assert config.fingerprint() != hotter.fingerprint()
    assert isinstance(config, RunConfig)


def record(sample: int) -> TraceRecord:
    return TraceRecord(
        run="r",
        task_id="t-000",
        family="f",
        split="dev",
        variant="original",
        variant_kind="original",
        sample=sample,
        seed=1,
        model="m",
        revision="r",
        backend="fake",
        sampling=SamplingParams(),
        code_version="abc",
        task_set="def",
        messages=[],
        termination="final_answer",
        steps=1,
        retries=0,
        backend_errors=[],
        usage=Usage(),
        changes=[],
        started_at="2026-01-01T00:00:00+00:00",
        duration_s=0.1,
    )


def test_trace_round_trip_and_truncated_tail(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    writer = TraceWriter(path)
    writer.write(record(0))
    writer.write(record(1))
    assert [r.key for r in read_traces(path)] == [
        ("t-000", "original", 0),
        ("t-000", "original", 1),
    ]
    with path.open("a") as handle:
        handle.write('{"schema_version": 1, "run": "r", "task_')
    assert len(read_traces(path)) == 2


def test_corruption_in_the_middle_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text("{}\n" + record(0).model_dump_json() + "\n")
    with pytest.raises(ValidationError):
        read_traces(path)


def test_missing_trace_file_is_empty(tmp_path: Path) -> None:
    assert read_traces(tmp_path / "none.jsonl") == []


def test_api_backend_reads_its_endpoint_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = CONFIG.replace('backend = "vllm"', 'backend = "api"').replace(
        'revision = "abc"', 'revision = "abc"\nbase_url_env = "AV_URL"\napi_key_env = "AV_KEY"'
    )
    config = load_config(write(tmp_path, text))
    monkeypatch.delenv("AV_URL", raising=False)
    monkeypatch.setenv("AV_KEY", "k")
    with pytest.raises(ValueError, match="AV_URL"):
        make_backend(config.model)
    # The variable names, not their values, are part of the fingerprint.
    renamed = config.model_copy(deep=True)
    renamed.model.api_key_env = "OTHER"
    assert renamed.fingerprint() != config.fingerprint()
