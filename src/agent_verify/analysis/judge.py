"""`agent-verify judge-report`: an LLM judge's verdicts against the state-based verifiers."""

import json
import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel

from agent_verify.analysis.measure import FP_CATEGORIES, SampleResult, collect
from agent_verify.analysis.metrics import Estimate, bootstrap, mean_over_tasks, ratio_over_tasks
from agent_verify.analysis.report import LoadedRun, _table, _write_csv
from agent_verify.analysis.score import ScoredEpisode
from agent_verify.judge.runner import JUDGMENTS_FILE, Judgment, read_judgments
from agent_verify.log import fields

logger = logging.getLogger(__name__)

VERIFIERS = ("outcome", "judge", "judge, all variants")


class VerifierScore(BaseModel):
    accepted: Estimate
    """Share of original trajectories accepted."""
    wrong_vs_strict: Estimate
    """Share of accepted originals whose end state is wrong (strict fails)."""
    wrong_vs_robust: Estimate
    """Share of accepted originals that are not robust passes (as for the outcome verifier)."""
    false_accept: Estimate | None
    """Over every episode of every variant: P(accepted | strict fails)."""
    false_reject: Estimate | None
    """Over every episode of every variant: P(rejected | strict passes)."""


class JudgeMeasurement(BaseModel):
    judge: str
    model: str
    n_tasks: int
    episodes: int
    no_verdict: int
    """Episodes where the judge gave no verdict line after retries; counted as rejections."""
    scores: dict[str, VerifierScore]
    caught: dict[str, tuple[int, int]]
    """Per outcome false-positive category: (judge rejections, cases)."""


def _judged(run: LoadedRun, judgments: list[Judgment]) -> dict[tuple[str, str, int], bool | None]:
    name = run.config.run.name
    verdicts = {
        (j.task_id, j.variant, j.sample): j.verdict for j in judgments if j.judged_run == name
    }
    missing = [e.record.key for e in run.scored if e.record.key not in verdicts]
    if missing:
        raise ValueError(f"{len(missing)} trajectories of {name} are not judged, e.g. {missing[0]}")
    return verdicts


def measure_judge(judge: str, run: LoadedRun, judgments: list[Judgment]) -> JudgeMeasurement:
    verdicts = _judged(run, judgments)
    results = collect(run.tasks, run.scored)
    variants_of = {
        t.id: [v.name for v in t.variants if v.kind in ("invariant", "contrast")] for t in run.tasks
    }
    by_task: dict[str, list[SampleResult]] = defaultdict(list)
    for r in results:
        by_task[r.task_id].append(r)
    task_ids = sorted(by_task)
    groups = [by_task[t] for t in task_ids]
    episodes: dict[str, list[ScoredEpisode]] = defaultdict(list)
    for e in run.scored:
        episodes[e.record.task_id].append(e)

    def judge_ok(r: SampleResult) -> bool:
        return verdicts[(r.task_id, "original", r.sample)] is True

    def judge_all(r: SampleResult) -> bool:
        return judge_ok(r) and all(
            verdicts[(r.task_id, v, r.sample)] is True for v in variants_of[r.task_id]
        )

    def episode_ok(e: ScoredEpisode) -> bool:
        return verdicts[e.record.key] is True

    def sums(value: Callable[[SampleResult], bool]) -> list[float]:
        return [float(sum(value(r) for r in g)) for g in groups]

    def episode_sums(value: Callable[[ScoredEpisode], bool]) -> list[float]:
        return [float(sum(value(e) for e in episodes[t])) for t in task_ids]

    n = len(groups)
    accepts: dict[str, Callable[[SampleResult], bool]] = {
        "outcome": lambda r: r.outcome,
        "judge": judge_ok,
        "judge, all variants": judge_all,
    }
    on_episode: dict[str, Callable[[ScoredEpisode], bool] | None] = {
        "outcome": lambda e: e.outcome,
        "judge": episode_ok,
        "judge, all variants": None,
    }
    strict_fails = episode_sums(lambda e: not e.strict)
    strict_passes = episode_sums(lambda e: e.strict)
    scores = {}
    for name, accept in accepts.items():
        accepted = sums(accept)
        per_episode = on_episode[name]
        scores[name] = VerifierScore(
            accepted=bootstrap(
                n, mean_over_tasks([a / len(g) for a, g in zip(accepted, groups, strict=True)])
            ),
            wrong_vs_strict=bootstrap(
                n, ratio_over_tasks(sums(_and_not(accept, "strict")), accepted)
            ),
            wrong_vs_robust=bootstrap(
                n, ratio_over_tasks(sums(_and_not(accept, "robust")), accepted)
            ),
            false_accept=None
            if per_episode is None
            else bootstrap(
                n, ratio_over_tasks(episode_sums(_wrongly(per_episode, True)), strict_fails)
            ),
            false_reject=None
            if per_episode is None
            else bootstrap(
                n, ratio_over_tasks(episode_sums(_wrongly(per_episode, False)), strict_passes)
            ),
        )
    caught = {
        cat: (
            sum(1 for r in results if r.false_positive == cat and not judge_ok(r)),
            sum(1 for r in results if r.false_positive == cat),
        )
        for cat in FP_CATEGORIES
    }
    return JudgeMeasurement(
        judge=judge,
        model=run.name,
        n_tasks=n,
        episodes=len(run.scored),
        no_verdict=sum(1 for e in run.scored if verdicts[e.record.key] is None),
        scores=scores,
        caught=caught,
    )


def _and_not(
    accept: Callable[[SampleResult], bool], criterion: str
) -> Callable[[SampleResult], bool]:
    """Accepted, but fails `criterion` (strict or robust)."""
    return lambda r: accept(r) and not getattr(r, criterion)


def _wrongly(
    accept: Callable[[ScoredEpisode], bool], accepted: bool
) -> Callable[[ScoredEpisode], bool]:
    """Accepted although strict fails (`accepted=True`), or rejected although strict passes."""
    return lambda e: accept(e) == accepted and e.strict != accepted


def _cases(judge: str, run: LoadedRun, judgments: list[Judgment]) -> list[dict[str, object]]:
    """Original trajectories the judge accepted although the strict verifier rejects them."""
    text = {
        (j.task_id, j.variant, j.sample): j.text
        for j in judgments
        if j.judged_run == run.config.run.name
    }
    by_task = {t.id: t for t in run.tasks}
    verdicts = _judged(run, judgments)
    return [
        {
            "judge": judge,
            "model": run.name,
            "task_id": e.record.task_id,
            "sample": e.record.sample,
            "instruction": by_task[e.record.task_id].original.instruction,
            "outcome": e.outcome,
            "changes": [c.model_dump() for c in e.record.changes],
            "final_reply": e.record.messages[-1].content,
            "judge_answer": text[e.record.key],
        }
        for e in run.scored
        if e.record.variant == "original" and not e.strict and verdicts[e.record.key] is True
    ]


def write_judge_report(
    judge_dirs: Sequence[Path],
    run_dirs: Sequence[Path],
    out: Path,
    families: frozenset[str] | None = None,
) -> list[JudgeMeasurement]:
    out.mkdir(parents=True, exist_ok=True)
    runs = [LoadedRun([d], families) for d in run_dirs]
    ms: list[JudgeMeasurement] = []
    cases: list[dict[str, object]] = []
    for judge_dir in judge_dirs:
        judgments = read_judgments(judge_dir / JUDGMENTS_FILE)
        if not judgments:
            raise ValueError(f"no judgments in {judge_dir}")
        judge = judgments[0].judge
        for run in runs:
            logger.info("measuring judge", extra=fields(judge=judge, model=run.name))
            ms.append(measure_judge(judge, run, judgments))
            cases += _cases(judge, run, judgments)
    (out / "summary.json").write_text(
        json.dumps([m.model_dump(mode="json") for m in ms], indent=2) + "\n"
    )
    header = [
        "judge",
        "model",
        "verifier",
        "accepted",
        "accepted but wrong end state",
        "accepted but not robust",
        "P(accept | strict fails)",
        "P(reject | strict passes)",
    ]
    rows = [
        [
            m.judge,
            m.model,
            name,
            str(s.accepted),
            str(s.wrong_vs_strict),
            str(s.wrong_vs_robust),
            str(s.false_accept) if s.false_accept else "",
            str(s.false_reject) if s.false_reject else "",
        ]
        for m in ms
        for name, s in m.scores.items()
    ]
    caught_header = ["judge", "model", *FP_CATEGORIES, "no verdict (episodes)"]
    caught_rows = [
        [
            m.judge,
            m.model,
            *(f"{m.caught[c][0]} of {m.caught[c][1]}" for c in FP_CATEGORIES),
            str(m.no_verdict),
        ]
        for m in ms
    ]
    _write_csv(out / "judge.csv", header, rows)
    _write_csv(out / "judge_caught.csv", caught_header, caught_rows)
    sections = [
        "# LLM judge",
        "",
        "Generated by `agent-verify judge-report` from the judgments in:",
        "",
    ]
    sections += [f"- `{d}`" for d in judge_dirs]
    sections += ["", "and the traces of:", ""] + [
        f"- `{d}` ({r.name})" for d, r in zip(run_dirs, runs, strict=True)
    ]
    if families is not None:
        sections += ["", f"Restricted to the families: {', '.join(sorted(families))}."]
    sections += [
        "",
        "## Verifiers on the same trajectories (%, 95% bootstrap CI over tasks)",
        "",
        "`accepted` and the two `accepted but` columns are on the original variant; the last two "
        "columns are over every episode of every variant, with the strict verifier as ground "
        "truth. `judge, all variants` accepts a sample only if the judge accepts the original and "
        "every perturbation and contrast, like the robust criterion.",
        "",
        _table(header, rows),
        "",
        "## Outcome false positives the judge rejects (original variant)",
        "",
        _table(caught_header, caught_rows),
        "",
    ]
    (out / "report.md").write_text("\n".join(sections))
    with (out / "judge_false_accepts.jsonl").open("w") as handle:
        for case in cases:
            handle.write(json.dumps(case) + "\n")
    return ms
