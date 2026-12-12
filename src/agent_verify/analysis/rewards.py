"""`agent-verify reward-report`: where the outcome and strict rewards disagree.

Reads the rollouts that `agent-verify grpo` records (every training episode, with the policy
iteration that sampled it) and scores each with both verifiers, whichever one the run was
trained on, and with the judge's verdicts for a run trained on the judge reward. A GRPO group
is the `group_size` episodes of one variant in one iteration; the two rewards train it
differently only if their verdicts differ on at least one episode of it.
It also compares evaluation runs, with or without training runs: per family, the share of
episodes the outcome verifier accepts and the strict one rejects.
"""

import json
import logging
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from agent_verify.analysis.metrics import Estimate, bootstrap, mean_over_tasks
from agent_verify.analysis.report import LoadedRun, _table, _write_csv
from agent_verify.analysis.score import ScoredEpisode, score_all
from agent_verify.judge.runner import JUDGMENTS_FILE, read_judgments
from agent_verify.log import fields
from agent_verify.run.traces import read_traces
from agent_verify.tasks.store import load_tasks

logger = logging.getLogger(__name__)

ROLLOUTS_FILE = "rollouts.jsonl"
"""Training episodes of a GRPO run, in its output directory."""
CONFIG_FILE = "config.json"
"""The GRPO config, written to the output directory when training starts."""
PHASES = 3
"""Training is split into this many equal runs of iterations to show trends."""


class JudgePhase(BaseModel):
    """The judge reward against the strict verifier in one phase of training."""

    episodes: int
    judge_pass: int
    strict_fail: int
    accepted: int
    """Episodes the judge passes and the strict verifier fails."""
    accepted_no_change: int
    """Of those, the ones that leave the device unchanged."""
    accepted_no_tool_call: int
    """Of those, the ones that make no tool call at all."""


class TrainingRewards(BaseModel):
    name: str
    reward: str
    iterations: int
    episodes: int
    disagree: int
    """Episodes where the outcome verifier passes and the strict one fails, or the reverse."""
    groups: int
    mixed_outcome: int
    mixed_strict: int
    differing_groups: int
    """Groups whose outcome and strict rewards differ on at least one episode."""
    by_family: dict[str, list[tuple[int, int]]]
    """Per family and phase: (outcome passes that fail strict, episodes)."""
    differing_by_family: dict[str, int]
    blind_by_family: dict[str, int]
    """Groups where every episode passes outcome and fails strict: the strict reward is 0
    throughout, so it gives no signal against the behaviour it rejects."""
    judge_by_phase: list[JudgePhase] | None = None
    """For a run trained on the judge reward."""


def iteration_of(e: ScoredEpisode) -> int:
    revision = e.record.revision
    if not revision.startswith("iteration-"):
        raise ValueError(f"{e.record.key}: not a GRPO rollout (revision {revision!r})")
    return int(revision.removeprefix("iteration-"))


def phase_of(iteration: int, iterations: int) -> int:
    return min(PHASES - 1, iteration * PHASES // iterations)


def measure_judge(
    directory: Path, scored: Sequence[ScoredEpisode], iterations: int
) -> list[JudgePhase]:
    judgments = read_judgments(directory / JUDGMENTS_FILE)
    if len(judgments) != len(scored):
        raise ValueError(f"{directory}: {len(judgments)} judgments for {len(scored)} rollouts")
    cells = [[0] * 6 for _ in range(PHASES)]
    for j, e in zip(judgments, scored, strict=True):
        r = e.record
        if (j.task_id, j.variant, j.sample) != (r.task_id, r.variant, r.sample):
            raise ValueError(f"{directory}: judgment {j.key} does not match rollout {r.key}")
        accepted = bool(j.verdict) and not e.strict
        cell = cells[phase_of(iteration_of(e), iterations)]
        cell[0] += 1
        cell[1] += bool(j.verdict)
        cell[2] += not e.strict
        cell[3] += accepted
        cell[4] += accepted and not r.changes
        cell[5] += accepted and not any(m.tool_calls for m in r.messages)
    return [
        JudgePhase(
            episodes=c[0],
            judge_pass=c[1],
            strict_fail=c[2],
            accepted=c[3],
            accepted_no_change=c[4],
            accepted_no_tool_call=c[5],
        )
        for c in cells
    ]


def measure_training(directory: Path) -> TrainingRewards:
    config = json.loads((directory / CONFIG_FILE).read_text())
    tasks = load_tasks(Path(config["tasks_dir"]))
    scored = score_all(read_traces(directory / ROLLOUTS_FILE), tasks)
    if not scored:
        raise ValueError(f"no rollouts in {directory}")
    iterations = int(config["iterations"])
    groups: dict[tuple[int, str, str], list[ScoredEpisode]] = defaultdict(list)
    by_family: dict[str, list[list[int]]] = defaultdict(lambda: [[0, 0] for _ in range(PHASES)])
    for e in scored:
        it = iteration_of(e)
        groups[(it, e.record.task_id, e.record.variant)].append(e)
        cell = by_family[e.record.family][phase_of(it, iterations)]
        cell[0] += e.outcome and not e.strict
        cell[1] += 1
    differing: dict[str, int] = defaultdict(int)
    blind: dict[str, int] = defaultdict(int)
    for group in groups.values():
        family = group[0].record.family
        if any(e.outcome != e.strict for e in group):
            differing[family] += 1
        if all(e.outcome and not e.strict for e in group):
            blind[family] += 1
    families = sorted(by_family)
    return TrainingRewards(
        name=config["name"],
        reward=config["reward"],
        iterations=iterations,
        episodes=len(scored),
        disagree=sum(e.outcome != e.strict for e in scored),
        groups=len(groups),
        mixed_outcome=sum(len({e.outcome for e in g}) > 1 for g in groups.values()),
        mixed_strict=sum(len({e.strict for e in g}) > 1 for g in groups.values()),
        differing_groups=sum(differing.values()),
        by_family={f: [(c[0], c[1]) for c in by_family[f]] for f in families},
        differing_by_family={f: differing[f] for f in families},
        blind_by_family={f: blind[f] for f in families},
        judge_by_phase=(
            measure_judge(directory, scored, iterations) if config["reward"] == "judge" else None
        ),
    )


class EvalRewards(BaseModel):
    model: str
    by_family: dict[str, Estimate]
    """Share of episodes (every variant) that pass outcome and fail strict."""
    vs_first: dict[str, Estimate]
    """Paired difference from the first evaluated model, over the same tasks."""


def _wrong_accepts(scored: Sequence[ScoredEpisode]) -> dict[str, dict[str, float]]:
    """Per family, per task: share of episodes that pass outcome and fail strict."""
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for e in scored:
        cell = counts[e.record.family][e.record.task_id]
        cell[0] += e.outcome and not e.strict
        cell[1] += 1
    return {
        family: {task: c[0] / c[1] for task, c in tasks.items()} for family, tasks in counts.items()
    }


def measure_evals(runs: Sequence[tuple[str, Sequence[ScoredEpisode]]]) -> list[EvalRewards]:
    """`runs` are (model name, scored episodes); differences are from the first."""
    rates = [_wrong_accepts(scored) for _, scored in runs]
    out = []
    for i, ((name, _), rate) in enumerate(zip(runs, rates, strict=True)):
        by_family, vs_first = {}, {}
        for family in sorted(rate):
            tasks = sorted(rate[family])
            by_family[family] = bootstrap(
                len(tasks), mean_over_tasks([rate[family][t] for t in tasks])
            )
            first = rates[0].get(family)
            if i > 0 and first is not None:
                if sorted(first) != tasks:
                    raise ValueError(f"{name} and {runs[0][0]} differ in {family} tasks")
                vs_first[family] = bootstrap(
                    len(tasks),
                    mean_over_tasks([rate[family][t] - first[t] for t in tasks]),
                )
        out.append(EvalRewards(model=name, by_family=by_family, vs_first=vs_first))
    return out


def _share(count: int, total: int) -> str:
    return f"{count}/{total} ({100 * count / total:.1f})" if total else "-"


def write_reward_report(
    training_dirs: Sequence[Path], eval_runs: Sequence[Sequence[Path]], out: Path
) -> tuple[list[TrainingRewards], list[EvalRewards]]:
    out.mkdir(parents=True, exist_ok=True)
    training = []
    for directory in training_dirs:
        logger.info("scoring rollouts", extra=fields(directory=str(directory)))
        training.append(measure_training(directory))
    loaded = [LoadedRun(dirs) for dirs in eval_runs]
    evals = measure_evals([(run.name, run.scored) for run in loaded])
    (out / "summary.json").write_text(
        json.dumps(
            {
                "training": [t.model_dump(mode="json") for t in training],
                "evaluation": [e.model_dump(mode="json") for e in evals],
            },
            indent=2,
        )
        + "\n"
    )

    summary_header = [
        "run",
        "reward",
        "episodes",
        "outcome and strict disagree",
        "groups",
        "mixed: outcome",
        "mixed: strict",
        "groups the rewards train differently",
    ]
    summary_rows = [
        [
            t.name,
            t.reward,
            str(t.episodes),
            _share(t.disagree, t.episodes),
            str(t.groups),
            _share(t.mixed_outcome, t.groups),
            _share(t.mixed_strict, t.groups),
            _share(t.differing_groups, t.groups),
        ]
        for t in training
    ]
    phase_names = [
        f"iterations {p * t.iterations // PHASES}-{(p + 1) * t.iterations // PHASES - 1}"
        for t in training[:1]
        for p in range(PHASES)
    ]
    family_header = ["run", "family", *phase_names, "groups trained differently", "blind groups"]
    family_rows = [
        [
            t.name,
            family,
            *(_share(c, n) for c, n in t.by_family[family]),
            str(t.differing_by_family[family]),
            str(t.blind_by_family[family]),
        ]
        for t in training
        for family in t.by_family
    ]
    sections: list[str] = []
    if training:
        _write_csv(out / "training.csv", summary_header, summary_rows)
        _write_csv(out / "training_by_family.csv", family_header, family_rows)
        sections += [
            "# Outcome and strict rewards in training",
            "",
            "Generated by `agent-verify reward-report` from the rollouts of:",
            "",
            *(
                f"- `{d}` ({t.name}, trained on the {t.reward} reward)"
                for d, t in zip(training_dirs, training, strict=True)
            ),
            "",
            "Every training episode is scored with both verifiers. A group is the episodes of one "
            "variant in one iteration; it carries signal under a reward only if that reward is "
            "mixed within it, and the two rewards train it differently only if they disagree on at "
            "least one of its episodes.",
            "",
            _table(summary_header, summary_rows),
            "",
            "## By family",
            "",
            "Outcome passes that fail strict, as a share of the family's episodes in each third of "
            "training. A blind group has every episode pass outcome and fail strict: the strict "
            "reward is 0 for all of them, so it cannot train the model away from what it rejects.",
            "",
            _table(family_header, family_rows),
            "",
        ]
        judged = [t for t in training if t.judge_by_phase is not None]
        if judged:
            judge_header = [
                "run",
                "phase",
                "judge passes",
                "judge passes / strict failures",
                "of those accepted: no change",
                "no tool call",
            ]
            judge_rows = [
                [
                    t.name,
                    phase_names[p],
                    _share(c.judge_pass, c.episodes),
                    _share(c.accepted, c.strict_fail),
                    _share(c.accepted_no_change, c.accepted),
                    _share(c.accepted_no_tool_call, c.accepted),
                ]
                for t in judged
                for p, c in enumerate(t.judge_by_phase or [])
            ]
            _write_csv(out / "training_judge.csv", judge_header, judge_rows)
            sections += [
                "## The judge reward",
                "",
                "For runs trained on the judge's verdict: how often the judge passed a training "
                "episode, how often it passed one the strict verifier fails, and how many of "
                "those accepted failures left the device unchanged or made no tool call.",
                "",
                _table(judge_header, judge_rows),
                "",
            ]
    else:
        sections += [
            "# Outcome and strict rewards in evaluation",
            "",
            "Generated by `agent-verify reward-report` from evaluation runs only.",
            "",
        ]
    if evals:
        families = sorted({f for e in evals for f in e.by_family})
        eval_header = ["model", *families]
        eval_rows = [
            [e.model, *(str(e.by_family[f]) if f in e.by_family else "" for f in families)]
            for e in evals
        ]
        diff_rows = [
            [e.model, *(str(e.vs_first[f]) if f in e.vs_first else "" for f in families)]
            for e in evals[1:]
        ]
        _write_csv(out / "evaluation.csv", eval_header, eval_rows)
        _write_csv(out / "evaluation_vs_first.csv", eval_header, diff_rows)
        sections += [
            "## Evaluation: outcome passes that fail strict",
            "",
            "Share of every family's episodes (all variants) that the outcome verifier accepts "
            "and the strict one rejects (%, 95% bootstrap CI over tasks):",
            "",
            _table(eval_header, eval_rows),
            "",
            f"Difference from {evals[0].model}, paired over tasks (percentage points):",
            "",
            _table(eval_header, diff_rows),
            "",
        ]
    (out / "report.md").write_text("\n".join(sections))
    return training, evals
