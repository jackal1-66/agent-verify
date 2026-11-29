"""A fake run judged by a scripted judge, then `judge-report` through the CLI."""

import csv
import json
from pathlib import Path

from agent_verify.agent.backend import ChatMessage, Completion, SamplingParams
from agent_verify.cli import main
from agent_verify.judge.runner import JudgeConfig, run_judge
from tests.integration.test_fake_run import write_config


class AcceptsAnyChange:
    """A lenient judge: PASS whenever the transcript shows a tool call."""

    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        acted = "(no tool calls)" not in (messages[-1].content or "")
        return Completion(content=f"VERDICT: {'PASS' if acted else 'FAIL'}", tool_calls=[])


def test_judge_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    assert main(["run", str(write_config(tmp_path, output_dir=str(run_dir)))]) == 0
    config = JudgeConfig.model_validate(
        {
            "judge": {"name": "j", "output_dir": tmp_path / "judge", "runs": [run_dir]},
            "model": {"backend": "vllm", "name": "lenient", "revision": "none"},
        }
    )
    assert run_judge(config, AcceptsAnyChange()) > 0
    out = tmp_path / "judge-results"
    args = ["judge-report", str(run_dir), "--judge", str(tmp_path / "judge"), "--out", str(out)]
    assert main(args) == 0
    (m,) = json.loads((out / "summary.json").read_text())
    assert m["judge"] == "lenient" and m["no_verdict"] == 0
    assert set(m["scores"]) == {"outcome", "judge", "judge, all variants"}
    with (out / "judge.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert [r["verifier"] for r in rows] == ["outcome", "judge", "judge, all variants"]
    assert rows[2]["P(accept | strict fails)"] == ""
    assert (out / "report.md").read_text().startswith("# LLM judge")
    for line in (out / "judge_false_accepts.jsonl").read_text().splitlines():
        assert json.loads(line)["judge_answer"].startswith("VERDICT: PASS")
