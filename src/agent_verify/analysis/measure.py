"""From scored traces to the reported quantities, for one model."""

from collections import Counter, defaultdict
from collections.abc import Callable
from operator import attrgetter

from pydantic import BaseModel, Field

from agent_verify.analysis.metrics import (
    Estimate,
    bootstrap,
    bootstrap_over_seeds,
    mean_over_tasks,
    pass_at_k,
    ratio_over_tasks,
)
from agent_verify.analysis.score import ScoredEpisode
from agent_verify.analysis.taxonomy import LABELS, Label, label
from agent_verify.env.toolbox import default_registry
from agent_verify.run.traces import TraceKey
from agent_verify.tasks.schema import Task

CRITERIA = ("outcome", "strict", "robust")
FP_CATEGORIES = ("collateral", "coincidental", "other")


class SampleResult(BaseModel):
    """Everything measured for one sample index of one task."""

    task_id: str
    family: str
    sample: int
    outcome: bool
    strict: bool
    robust: bool
    perturbation_robust: bool
    """Like robust, but ignoring contrast variants: only the invariant perturbations count."""
    collateral: bool
    failing_variants: list[str]
    """Perturbation and contrast variants that failed the strict verifier."""
    control_failed: bool
    """The repeat (identical copy) failed the strict verifier."""
    label: Label
    """Failure label of the original trajectory."""

    @property
    def false_positive(self) -> str | None:
        """Why an outcome pass is wrong, or None if it is not an outcome pass or is robust."""
        if not self.outcome or self.robust:
            return None
        if not self.strict:
            return "collateral" if self.collateral else "other"
        return "coincidental"


def collect(tasks: list[Task], scored: list[ScoredEpisode]) -> list[SampleResult]:
    """Combine the episodes of each (task, sample) across variants.

    Tasks without traces are skipped; a task with some variants missing is an error, because
    the robust criterion would silently become weaker.
    """
    by_key: dict[TraceKey, ScoredEpisode] = {e.record.key: e for e in scored}
    samples: dict[str, set[int]] = defaultdict(set)
    for task_id, _, sample in by_key:
        samples[task_id].add(sample)
    registry = default_registry()
    results = []
    for task in tasks:
        for sample in sorted(samples.get(task.id, ())):
            try:
                runs = {v.name: by_key[(task.id, v.name, sample)] for v in task.variants}
            except KeyError as exc:
                raise ValueError(f"{task.id} sample {sample} lacks variant {exc}") from None
            original = runs["original"]
            checked = [v.name for v in task.variants if v.kind in ("invariant", "contrast")]
            failing = [name for name in checked if not runs[name].strict]
            invariant = {v.name for v in task.variants if v.kind == "invariant"}
            results.append(
                SampleResult(
                    task_id=task.id,
                    family=task.family,
                    sample=sample,
                    outcome=original.outcome,
                    strict=original.strict,
                    robust=original.strict and not failing,
                    perturbation_robust=original.strict and not invariant.intersection(failing),
                    collateral=original.collateral,
                    failing_variants=failing,
                    control_failed=not runs["repeat"].strict,
                    label=label(original, task.original, registry),
                )
            )
    return results


class ModelMeasurement(BaseModel):
    model: str
    n_tasks: int
    samples_per_task: int
    success: dict[str, Estimate]
    """Per criterion: mean success over samples and tasks (pass@1)."""
    success_perturbations_only: Estimate
    """Robust success when contrast variants are ignored."""
    pass_at_k: dict[str, dict[int, Estimate]]
    paired_differences: dict[str, Estimate]
    """outcome - strict and strict - robust, on the same trajectories."""
    false_positive_share: Estimate
    """Share of outcome passes that are not robust passes."""
    false_positive_split: dict[str, Estimate]
    """Share of outcome passes in each false-positive category; they sum to the share above."""
    false_positive_counts: dict[str, int]
    outcome_passes: int
    variant_failure_given_strict: dict[str, Estimate]
    """P(variant fails strict | original passes strict), per variant; `repeat` is the control."""
    labels: dict[str, int]
    per_family: dict[str, dict[str, float]]
    per_variant: dict[str, dict[str, float]] = Field(default_factory=dict)
    """Per variant: outcome and strict success over all its episodes, and the episode count."""
    per_task: dict[str, dict[str, float]]
    """Per task id and criterion: success rate over the task's samples."""
    informative_groups: dict[str, Estimate]
    """Per criterion: share of tasks whose k samples do not all get the same reward.

    A group-relative method such as GRPO subtracts the group mean from each reward, so a group
    with identical rewards contributes no gradient.
    """
    reward_variance: dict[str, Estimate]
    """Per criterion: mean within-group variance p(1 - p) of the binary reward."""
    per_task_seed: dict[str, list[dict[str, float]]] = Field(default_factory=dict, exclude=True)
    """Per task id, per pooled run (training seed), per criterion: success rate over the run's
    samples. One entry per task when the run is not pooled. Not written to summary.json."""

    @property
    def n_seeds(self) -> int:
        return len(next(iter(self.per_task_seed.values()))) if self.per_task_seed else 1


def difference(base: ModelMeasurement, other: ModelMeasurement) -> dict[str, Estimate]:
    """Per criterion: `other` minus `base` success, paired over the tasks both were run on.

    Runs with the same tasks and seed differ only in the model, so pairing by task removes the
    between-task variance that dominates the interval of each success rate on its own.
    """
    shared = sorted(base.per_task.keys() & other.per_task.keys())
    if not shared:
        raise ValueError(f"{base.model} and {other.model} share no tasks")
    return {
        c: bootstrap(
            len(shared),
            mean_over_tasks([other.per_task[t][c] - base.per_task[t][c] for t in shared]),
        )
        for c in CRITERIA
    }


def measure(
    model: str,
    tasks: list[Task],
    scored: list[ScoredEpisode],
    samples_per_run: int | None = None,
) -> ModelMeasurement:
    """Measure one model; `samples_per_run` identifies pooled runs (see `LoadedRun`)."""
    results = collect(tasks, scored)
    task_ids = sorted({r.task_id for r in results})
    if not task_ids:
        raise ValueError(f"no complete (task, sample) results for {model}")
    by_task: dict[str, list[SampleResult]] = defaultdict(list)
    for r in results:
        by_task[r.task_id].append(r)
    groups = [by_task[t] for t in task_ids]
    n_samples = min(len(g) for g in groups)

    def per_task_mean(value: Callable[[SampleResult], float]) -> list[float]:
        return [sum(value(r) for r in g) / len(g) for g in groups]

    def per_task_sum(value: Callable[[SampleResult], float]) -> list[float]:
        return [float(sum(value(r) for r in g)) for g in groups]

    n = len(groups)
    success = {c: bootstrap(n, mean_over_tasks(per_task_mean(attrgetter(c)))) for c in CRITERIA}
    passes = {}
    for c in CRITERIA:
        passes[c] = {
            k: bootstrap(
                n,
                mean_over_tasks(
                    [pass_at_k(len(g), sum(getattr(r, c) for r in g), k) for g in groups]
                ),
            )
            for k in range(1, n_samples + 1)
        }
    differences = {
        "outcome - strict": bootstrap(
            n, mean_over_tasks(per_task_mean(lambda r: r.outcome - r.strict))
        ),
        "strict - robust": bootstrap(
            n, mean_over_tasks(per_task_mean(lambda r: r.strict - r.robust))
        ),
    }
    outcome_passes = per_task_sum(lambda r: r.outcome)
    fp_share = bootstrap(
        n, ratio_over_tasks(per_task_sum(lambda r: r.false_positive is not None), outcome_passes)
    )
    fp_split = {
        cat: bootstrap(
            n,
            ratio_over_tasks(
                [float(sum(r.false_positive == cat for r in g)) for g in groups], outcome_passes
            ),
        )
        for cat in FP_CATEGORIES
    }
    fp_counts = Counter(r.false_positive for r in results if r.false_positive)

    variant_names = sorted({v.name for t in tasks for v in t.variants})
    conditional = {}
    strict_passes = per_task_sum(lambda r: r.strict)
    for name in variant_names:
        if name == "original":
            continue
        has_variant = {t.id for t in tasks if any(v.name == name for v in t.variants)}
        if name == "repeat":
            fails = per_task_sum(lambda r: r.strict and r.control_failed)
        else:
            fails = [float(sum(r.strict and name in r.failing_variants for r in g)) for g in groups]
        denominators = [strict_passes[i] if task_ids[i] in has_variant else 0.0 for i in range(n)]
        conditional[name] = bootstrap(n, ratio_over_tasks(fails, denominators))

    families: dict[str, list[SampleResult]] = defaultdict(list)
    for r in results:
        families[r.family].append(r)
    per_family = {
        family: {c: sum(getattr(r, c) for r in rs) / len(rs) for c in CRITERIA}
        for family, rs in sorted(families.items())
    }
    labels = Counter(r.label for r in results)
    measured = {r.task_id for r in results}
    by_variant: dict[str, list[ScoredEpisode]] = defaultdict(list)
    for e in scored:
        if e.record.task_id in measured:
            by_variant[e.record.variant].append(e)
    per_variant = {
        name: {
            "outcome": sum(e.outcome for e in es) / len(es),
            "strict": sum(e.strict for e in es) / len(es),
            "episodes": float(len(es)),
        }
        for name, es in sorted(
            by_variant.items(), key=lambda item: (item[0] != "original", item[0])
        )
    }
    informative = {}
    variance = {}
    for c in CRITERIA:
        rates = per_task_mean(attrgetter(c))
        informative[c] = bootstrap(n, mean_over_tasks([float(0 < p < 1) for p in rates]))
        variance[c] = bootstrap(n, mean_over_tasks([p * (1 - p) for p in rates]))
    return ModelMeasurement(
        model=model,
        n_tasks=n,
        samples_per_task=n_samples,
        success=success,
        success_perturbations_only=bootstrap(
            n, mean_over_tasks(per_task_mean(attrgetter("perturbation_robust")))
        ),
        pass_at_k=passes,
        paired_differences=differences,
        false_positive_share=fp_share,
        false_positive_split=fp_split,
        false_positive_counts={cat: fp_counts.get(cat, 0) for cat in FP_CATEGORIES},
        outcome_passes=int(sum(outcome_passes)),
        variant_failure_given_strict=conditional,
        labels={name: labels.get(name, 0) for name in LABELS},
        per_family=per_family,
        per_variant=per_variant,
        per_task={
            task_id: {c: sum(getattr(r, c) for r in g) / len(g) for c in CRITERIA}
            for task_id, g in zip(task_ids, groups, strict=True)
        },
        informative_groups=informative,
        reward_variance=variance,
        per_task_seed=_per_task_seed(task_ids, groups, samples_per_run),
    )


def _per_task_seed(
    task_ids: list[str], groups: list[list[SampleResult]], samples_per_run: int | None
) -> dict[str, list[dict[str, float]]]:
    def run_of(r: SampleResult) -> int:
        return 0 if samples_per_run is None else r.sample // samples_per_run

    n_runs = 1 + max(run_of(r) for g in groups for r in g)
    table = {}
    for task_id, g in zip(task_ids, groups, strict=True):
        by_run: list[list[SampleResult]] = [[] for _ in range(n_runs)]
        for r in g:
            by_run[run_of(r)].append(r)
        if not all(by_run):
            raise ValueError(f"{task_id} has no samples from some of the pooled runs")
        table[task_id] = [
            {c: sum(getattr(r, c) for r in rs) / len(rs) for c in CRITERIA} for rs in by_run
        ]
    return table


def seed_aware(
    ms: list[ModelMeasurement], base: ModelMeasurement | None = None
) -> list[dict[str, Estimate]]:
    """Per model and criterion: success, or the difference from `base`, with intervals over
    tasks and training seeds (see `bootstrap_over_seeds`), on the tasks shared with `base`."""
    estimates = []
    for m in ms:
        models = [m] if base is None else [base, m]
        shared = sorted(set.intersection(*(set(x.per_task_seed) for x in models)))
        if not shared:
            raise ValueError(f"{m.model} shares no tasks with {base and base.model}")
        signs = [1.0] if base is None else [-1.0, 1.0]
        estimates.append(
            {
                c: bootstrap_over_seeds(
                    [[[cell[c] for cell in x.per_task_seed[t]] for t in shared] for x in models],
                    signs,
                )
                for c in CRITERIA
            }
        )
    return estimates
