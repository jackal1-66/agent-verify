"""`agent-verify report`: every table, figure and case list, regenerated from traces."""

import csv
import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from matplotlib.axes import Axes
from matplotlib.figure import Figure

from agent_verify.analysis.measure import (
    CRITERIA,
    FP_CATEGORIES,
    ModelMeasurement,
    collect,
    difference,
    measure,
    seed_aware,
)
from agent_verify.analysis.metrics import Estimate
from agent_verify.analysis.score import ScoredEpisode, score_all
from agent_verify.log import fields
from agent_verify.run.config import RunConfig
from agent_verify.run.runner import RUN_FILE, TRACES_FILE
from agent_verify.run.traces import read_traces
from agent_verify.tasks.families import FAMILIES
from agent_verify.tasks.schema import Task
from agent_verify.tasks.store import load_tasks

logger = logging.getLogger(__name__)

# Reference categorical palette, used in this fixed order (one slot per run), chart surface
# and ink.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
MUTED = "#898781"


class LoadedRun:
    """A run's config, tasks and scored traces, optionally restricted to some families.

    Several directories are combined into one run of one model setup:

    - directories on the same task set are pooled: they must be runs of the same setup on the
      same tasks (e.g. models fine-tuned with different seeds), and sample `i` of the `n`-th
      directory becomes `n * samples + i`;
    - directories on different task sets (e.g. `tasks/v1` and new instances in
      `tasks/v1-seed1`) are concatenated: each set's task ids are prefixed with its directory
      name (`v1-seed1/cancel_event-001`), and every set needs the same number of pooled runs.
    """

    def __init__(self, directories: Sequence[Path], families: frozenset[str] | None = None) -> None:
        if not directories:
            raise ValueError("a run needs at least one directory")
        by_set: dict[Path, list[tuple[Path, RunConfig]]] = {}
        for directory in directories:
            config = RunConfig.model_validate(
                json.loads((directory / RUN_FILE).read_text())["config"]
            )
            by_set.setdefault(config.run.tasks_dir, []).append((directory, config))
        sets = list(by_set.values())
        first_dir, self.config = sets[0][0]
        for group in sets:
            group_dir, group_config = group[0]
            for directory, config in group[1:]:
                if _pooling_key(config) != _pooling_key(group_config):
                    raise ValueError(
                        f"cannot pool {directory} with {group_dir}: tasks, split, families, "
                        "variants, samples or sampling differ"
                    )
            if _concat_key(group_config) != _concat_key(self.config):
                raise ValueError(
                    f"cannot combine {group_dir} with {first_dir}: split, variants, samples or "
                    "sampling differ"
                )
            if len(group) != len(sets[0]):
                raise ValueError(
                    f"every task set needs the same number of runs, got {len(group)} on "
                    f"{group_config.run.tasks_dir} and {len(sets[0])} on "
                    f"{self.config.run.tasks_dir}"
                )
        samples = self.config.run.samples
        self.tasks: list[Task] = []
        records = []
        for group in sets:
            tasks_dir = group[0][1].run.tasks_dir
            prefix = f"{tasks_dir.name}/" if len(sets) > 1 else ""
            tasks = [
                _restrict(t, prefix, self.config.run.variants)
                for t in load_tasks(tasks_dir)
                if families is None or t.family in families
            ]
            kept = {t.id for t in tasks}
            for n, (directory, _) in enumerate(group):
                for r in read_traces(directory / TRACES_FILE):
                    update: dict[str, object] = {}
                    if prefix:
                        update["task_id"] = prefix + r.task_id
                    if n:
                        update["sample"] = n * samples + r.sample
                    if update:
                        r = r.model_copy(update=update)
                    if r.task_id in kept:
                        records.append(r)
            self.tasks += tasks
        self.scored: list[ScoredEpisode] = score_all(records, self.tasks)
        runs = len(sets[0])
        self.samples_per_run = samples if runs > 1 else None
        self.name = self.config.model.name
        notes = [f"pooled over {runs} runs"] * (runs > 1) + [f"on {len(sets)} task sets"] * (
            len(sets) > 1
        )
        if notes:
            self.name += f" ({', '.join(notes)})"


def _restrict(task: Task, prefix: str, variants: list[str]) -> Task:
    """The task with its id prefixed and, for a run of only some variants, only those: the
    robust criterion then covers the variants that were run."""
    update: dict[str, object] = {}
    if prefix:
        update["id"] = prefix + task.id
    if variants:
        if "original" not in variants:
            raise ValueError("a run restricted to some variants must include the original")
        update["variants"] = [v for v in task.variants if v.name in variants]
    return task.model_copy(update=update) if update else task


def _pooling_key(config: RunConfig) -> tuple[object, ...]:
    run = config.run
    return (
        run.tasks_dir,
        run.split,
        tuple(run.families),
        tuple(run.variants),
        run.samples,
        config.sampling,
    )


def _concat_key(config: RunConfig) -> tuple[object, ...]:
    run = config.run
    return (run.split, tuple(run.variants), run.samples, config.sampling)


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _tables(ms: list[ModelMeasurement]) -> dict[str, tuple[str, list[str], list[list[str]]]]:
    tables: dict[str, tuple[str, list[str], list[list[str]]]] = {}
    tables["success"] = (
        "Success on the original variant (pass@1, %, 95% bootstrap CI over tasks)",
        [
            "model",
            "tasks",
            "k",
            "outcome",
            "strict",
            "robust",
            "robust (perturbations only)",
            "outcome passes that are wrong",
        ],
        [
            [
                m.model,
                str(m.n_tasks),
                str(m.samples_per_task),
                *(str(m.success[c]) for c in CRITERIA),
                str(m.success_perturbations_only),
                str(m.false_positive_share),
            ]
            for m in ms
        ],
    )
    tables["false_positives"] = (
        "Outcome passes that are wrong, by cause (% of outcome passes; counts in parentheses)",
        ["model", "outcome passes", *FP_CATEGORIES, "total"],
        [
            [
                m.model,
                str(m.outcome_passes),
                *(
                    f"{m.false_positive_split[c]!s} ({m.false_positive_counts[c]})"
                    for c in FP_CATEGORIES
                ),
                str(m.false_positive_share),
            ]
            for m in ms
        ],
    )
    ks = sorted({k for m in ms for k in m.pass_at_k["outcome"]})
    tables["pass_at_k"] = (
        "pass@k (unbiased estimator, %)",
        ["model", "criterion", *(f"k={k}" for k in ks)],
        [
            [m.model, c, *(str(m.pass_at_k[c][k]) if k in m.pass_at_k[c] else "" for k in ks)]
            for m in ms
            for c in CRITERIA
        ],
    )
    tables["paired_differences"] = (
        "Paired differences between verifiers on the same trajectories (percentage points)",
        ["model", "outcome - strict", "strict - robust"],
        [
            [
                m.model,
                str(m.paired_differences["outcome - strict"]),
                str(m.paired_differences["strict - robust"]),
            ]
            for m in ms
        ],
    )
    variants = sorted({v for m in ms for v in m.variant_failure_given_strict})
    tables["variant_failures"] = (
        "P(variant fails strict | original passes strict), %; `repeat` is an identical copy "
        "(sampling-noise control)",
        ["model", *variants],
        [
            [
                m.model,
                *(
                    str(m.variant_failure_given_strict[v])
                    if v in m.variant_failure_given_strict
                    else ""
                    for v in variants
                ),
            ]
            for m in ms
        ],
    )
    labels = list(ms[0].labels)
    tables["taxonomy"] = (
        "Failure taxonomy of original trajectories (one label each, count and %)",
        ["model", *labels],
        [
            [
                m.model,
                *(
                    f"{m.labels[label]} ({100 * m.labels[label] / sum(m.labels.values()):.1f})"
                    for label in labels
                ),
            ]
            for m in ms
        ],
    )
    tables["grpo_signal"] = (
        "Reward signal for group-relative training: share of task groups (k samples of the "
        "original) with mixed rewards, and mean within-group variance p(1-p) (x100)",
        ["model", *(f"mixed groups: {c}" for c in CRITERIA), *(f"variance: {c}" for c in CRITERIA)],
        [
            [
                m.model,
                *(str(m.informative_groups[c]) for c in CRITERIA),
                *(str(m.reward_variance[c]) for c in CRITERIA),
            ]
            for m in ms
        ],
    )
    if len(ms) > 1:
        tables["differences_from_first"] = (
            f"Difference from {ms[0].model} on the original variant (percentage points, "
            "paired over shared tasks, 95% bootstrap CI)",
            ["model", "shared tasks", *CRITERIA],
            [
                [
                    m.model,
                    str(len(ms[0].per_task.keys() & m.per_task.keys())),
                    *(str(d[c]) for c in CRITERIA),
                ]
                for m in ms[1:]
                for d in [difference(ms[0], m)]
            ],
        )
    if any(m.n_seeds > 1 for m in ms):
        success = seed_aware(ms)
        differences = seed_aware(ms[1:], ms[0])
        tables["seeds"] = (
            "Success on the original variant and difference from "
            f"{ms[0].model} (percentage points), with 95% bootstrap CIs over tasks and over "
            "the pooled runs (training seeds); differences are on shared tasks",
            [
                "model",
                "runs",
                *(f"success: {c}" for c in CRITERIA),
                *(f"difference: {c}" for c in CRITERIA),
            ],
            [
                [
                    m.model,
                    str(m.n_seeds),
                    *(str(s[c]) for c in CRITERIA),
                    *(str(d[c]) if d else "" for c in CRITERIA),
                ]
                for m, s, d in zip(ms, success, [None, *differences], strict=True)
            ],
        )
    variant_names = list(dict.fromkeys(v for m in ms for v in m.per_variant))
    tables["per_variant"] = (
        "Success by variant over all its episodes (outcome / strict, %); a gap means the outcome "
        "verifier accepts end states the strict verifier rejects",
        ["variant", *(m.model for m in ms)],
        [
            [
                name,
                *(
                    f"{100 * m.per_variant[name]['outcome']:.1f} / "
                    f"{100 * m.per_variant[name]['strict']:.1f}"
                    if name in m.per_variant
                    else ""
                    for m in ms
                ),
            ]
            for name in variant_names
        ],
    )
    families = sorted({f for m in ms for f in m.per_family})
    tables["per_family"] = (
        "Success by family on the original variant (outcome / strict / robust, %)",
        ["family", *(m.model for m in ms)],
        [
            [
                family,
                *(
                    " / ".join(f"{100 * m.per_family[family][c]:.0f}" for c in CRITERIA)
                    if family in m.per_family
                    else ""
                    for m in ms
                ),
            ]
            for family in families
        ],
    )
    return tables


def _style(ax: Axes) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=INK_SECONDARY, labelsize=9)
    ax.grid(axis="x", color="#e6e5e0", linewidth=0.8)
    ax.set_axisbelow(True)


def _grouped_bars(
    path: Path,
    title: str,
    categories: list[str],
    ms: list[ModelMeasurement],
    estimate: Callable[[ModelMeasurement, str], Estimate | None],
    xlabel: str,
) -> None:
    height = 0.8 / len(ms)
    fig = Figure(figsize=(7.5, 0.55 * len(categories) * len(ms) + 1.4), dpi=150)
    ax = fig.subplots()
    fig.patch.set_facecolor(SURFACE)
    _style(ax)
    labelled: set[str] = set()
    for j, m in enumerate(ms):
        for i, category in enumerate(categories):
            e = estimate(m, category)
            y = i + (j - (len(ms) - 1) / 2) * height
            if e is None or e.value != e.value:  # no data or undefined (NaN)
                ax.text(1, y, "n/a", va="center", fontsize=8, color=MUTED, family="sans-serif")
                continue
            ax.barh(
                y,
                100 * e.value,
                height=height - 0.04,
                color=SERIES[j],
                label=m.model if m.model not in labelled else None,
            )
            labelled.add(m.model)
            right = e.value
            if e.low == e.low:
                ax.plot([100 * e.low, 100 * e.high], [y, y], color=INK, linewidth=1)
                right = e.high
            ax.text(
                100 * right + 1,
                y,
                f"{100 * e.value:.0f}",
                va="center",
                fontsize=8,
                color=INK_SECONDARY,
                family="sans-serif",
            )
    ax.set_yticks(range(len(categories)), categories)
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel(xlabel, color=INK_SECONDARY, fontsize=9)
    ax.set_title(title, loc="left", color=INK, fontsize=11)
    if labelled:
        ax.legend(frameon=False, fontsize=9, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)


def _figures(out: Path, ms: list[ModelMeasurement]) -> None:
    _grouped_bars(
        out / "success_by_criterion.png",
        "Success on the original variant, by verifier",
        list(CRITERIA),
        ms,
        lambda m, c: m.success[c],
        "% of trajectories (95% CI over tasks)",
    )
    variants = sorted(
        {v for m in ms for v in m.variant_failure_given_strict}, key=lambda v: (v != "repeat", v)
    )
    _grouped_bars(
        out / "variant_failures.png",
        "Failure on a variant after passing the original (repeat = noise control)",
        variants,
        ms,
        lambda m, v: m.variant_failure_given_strict.get(v),
        "% of strict passes on the original that fail the variant",
    )
    labels = [label for label in ms[0].labels if label != "success"]

    def share(m: ModelMeasurement, label: str) -> Estimate:
        failures = sum(n for name, n in m.labels.items() if name != "success")
        value = m.labels[label] / failures if failures else 0.0
        return Estimate(value=value, low=float("nan"), high=float("nan"), n_tasks=m.n_tasks)

    _grouped_bars(
        out / "failure_taxonomy.png",
        "Failure causes on the original variant",
        labels,
        ms,
        share,
        "% of failed trajectories",
    )


def _false_positive_cases(runs: list[LoadedRun]) -> list[dict[str, object]]:
    cases = []
    for run in runs:
        by_key = {e.record.key: e for e in run.scored}
        by_task = {t.id: t for t in run.tasks}
        for result in collect(run.tasks, run.scored):
            category = result.false_positive
            if category is None:
                continue
            episode = by_key[(result.task_id, "original", result.sample)]
            cases.append(
                {
                    "model": run.name,
                    "task_id": result.task_id,
                    "sample": result.sample,
                    "category": category,
                    "failing_variants": result.failing_variants,
                    "instruction": by_task[result.task_id].original.instruction,
                    "calls": [
                        {"name": c.name, "arguments": c.arguments}
                        for m in episode.record.messages
                        if m.role == "assistant"
                        for c in m.tool_calls
                    ],
                    "changes": [c.model_dump() for c in episode.record.changes],
                    "final_reply": episode.record.messages[-1].content,
                }
            )
    return cases


def write_report(
    run_dirs: Sequence[Path | Sequence[Path]],
    out: Path,
    families: frozenset[str] | None = None,
) -> list[ModelMeasurement]:
    """Measure each run and write tables, figures and false-positive cases to `out`.

    An entry of `run_dirs` that is a sequence of directories is pooled into one run (see
    `LoadedRun`). With `families`, only tasks of those families are measured, e.g. to compare a
    base model's full run with fine-tuned models evaluated on held-out families only.
    """
    if len(run_dirs) > len(SERIES):
        raise ValueError(f"at most {len(SERIES)} runs per report, got {len(run_dirs)}")
    if families is not None and (unknown := families - set(FAMILIES)):
        raise ValueError(f"unknown families: {sorted(unknown)}")
    out.mkdir(parents=True, exist_ok=True)
    groups = [[d] if isinstance(d, Path) else list(d) for d in run_dirs]
    runs = [LoadedRun(g, families) for g in groups]
    ms = []
    for run in runs:
        logger.info("measuring", extra=fields(model=run.name, episodes=len(run.scored)))
        ms.append(measure(run.name, run.tasks, run.scored, run.samples_per_run))
    (out / "summary.json").write_text(
        json.dumps([m.model_dump(mode="json") for m in ms], indent=2) + "\n"
    )
    sections = ["# Results", "", "Generated by `agent-verify report` from the traces of:", ""]
    sections += [
        f"- {' + '.join(f'`{d}`' for d in g)} ({r.name}, {len(r.scored)} episodes)"
        for g, r in zip(groups, runs, strict=True)
    ]
    if families is not None:
        sections += ["", f"Restricted to the families: {', '.join(sorted(families))}."]
    for g, r in zip(groups, runs, strict=True):
        if r.config.run.variants:
            sections += [
                "",
                f"{' + '.join(f'`{d}`' for d in g)} ran only the variants "
                f"{', '.join(r.config.run.variants)}; its robust criterion covers those.",
            ]
    for name, (title, header, rows) in _tables(ms).items():
        sections += ["", f"## {title}", "", _table(header, rows)]
        _write_csv(out / f"{name}.csv", header, rows)
    sections += [
        "",
        "## Figures",
        "",
        "![success](success_by_criterion.png)",
        "",
        "![variants](variant_failures.png)",
        "",
        "![taxonomy](failure_taxonomy.png)",
        "",
    ]
    (out / "report.md").write_text("\n".join(sections))
    _figures(out, ms)
    with (out / "false_positives.jsonl").open("w") as handle:
        for case in _false_positive_cases(runs):
            handle.write(json.dumps(case) + "\n")
    return ms
