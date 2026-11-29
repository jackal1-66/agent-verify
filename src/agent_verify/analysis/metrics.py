"""Estimators: unbiased pass@k and bootstrap intervals over tasks."""

import math
import random
from collections.abc import Callable, Sequence
from math import comb

from pydantic import BaseModel


def pass_at_k(n: int, c: int, k: int) -> float:
    """Probability that at least one of k samples drawn without replacement from n passes.

    The unbiased estimator of Chen et al. (2021): 1 - C(n - c, k) / C(n, k).
    """
    if not 0 <= c <= n or not 1 <= k <= n:
        raise ValueError(f"need 0 <= c <= n and 1 <= k <= n, got n={n}, c={c}, k={k}")
    return 1.0 - comb(n - c, k) / comb(n, k)


class Estimate(BaseModel):
    value: float
    low: float
    high: float
    n_tasks: int

    def __str__(self) -> str:
        if math.isnan(self.value):
            return "n/a"
        return f"{100 * self.value:.1f} [{100 * self.low:.1f}, {100 * self.high:.1f}]"


Statistic = Callable[[Sequence[int]], float]
"""Computes the statistic from a list of task indices (with repeats, for resamples)."""


def bootstrap(
    n_tasks: int, statistic: Statistic, *, resamples: int = 2000, seed: int = 0
) -> Estimate:
    """Percentile bootstrap (95%) that resamples tasks, keeping each task's samples together.

    Samples of the same task are not independent, so the task is the resampling unit.
    Resamples where the statistic is undefined (NaN, e.g. a ratio with no denominator) are
    dropped.
    """
    if n_tasks == 0:
        raise ValueError("no tasks")
    rng = random.Random(seed)
    point = statistic(range(n_tasks))
    values = []
    for _ in range(resamples):
        value = statistic([rng.randrange(n_tasks) for _ in range(n_tasks)])
        if value == value:  # not NaN
            values.append(value)
    values.sort()
    if not values:
        return Estimate(value=point, low=float("nan"), high=float("nan"), n_tasks=n_tasks)
    low = values[int(0.025 * (len(values) - 1))]
    high = values[int(0.975 * (len(values) - 1))]
    return Estimate(value=point, low=low, high=high, n_tasks=n_tasks)


def mean_over_tasks(per_task: Sequence[float]) -> Statistic:
    return lambda idx: sum(per_task[i] for i in idx) / len(idx)


def ratio_over_tasks(numerators: Sequence[float], denominators: Sequence[float]) -> Statistic:
    """Pooled ratio sum(num) / sum(den) over the chosen tasks; NaN when the denominator is 0."""

    def statistic(idx: Sequence[int]) -> float:
        den = sum(denominators[i] for i in idx)
        return sum(numerators[i] for i in idx) / den if den else float("nan")

    return statistic


def bootstrap_over_seeds(
    cells: Sequence[Sequence[Sequence[float]]],
    signs: Sequence[float],
    *,
    resamples: int = 2000,
    seed: int = 0,
) -> Estimate:
    """Percentile bootstrap (95%) of a signed sum of model means, over tasks and training seeds.

    `cells[m][t][s]` is model `m`'s success on task `t` (shared by all models) for training seed
    `s` (one entry for a model trained once). The statistic is `sum_m signs[m] * mean_t mean_s
    cells[m][t][s]`; one sign gives a success rate, `[-1, 1]` a paired difference.

    Each resample draws tasks with replacement, and independently for each model a set of its
    seeds with replacement, used for every drawn task: a seed is one trained model, so it
    affects all tasks at once. With few seeds the seed draw understates their variance (by a
    factor (s - 1) / s), so the interval is still a lower bound on the uncertainty from seeds.
    """
    if len(cells) != len(signs) or not cells:
        raise ValueError("need one sign per model")
    n_tasks = len(cells[0])
    if n_tasks == 0 or any(len(model) != n_tasks for model in cells):
        raise ValueError("every model needs the same, non-zero number of tasks")
    n_seeds = [len(model[0]) for model in cells]
    if any(len(row) != s for model, s in zip(cells, n_seeds, strict=True) for row in model):
        raise ValueError("every task of a model needs the same number of seeds")
    rng = random.Random(seed)

    def statistic(tasks: Sequence[int], seeds: Sequence[Sequence[int]]) -> float:
        return sum(
            sign * sum(model[t][s] for t in tasks for s in chosen) / (len(tasks) * len(chosen))
            for model, chosen, sign in zip(cells, seeds, signs, strict=True)
        )

    point = statistic(range(n_tasks), [range(s) for s in n_seeds])
    values = sorted(
        statistic(
            [rng.randrange(n_tasks) for _ in range(n_tasks)],
            [[rng.randrange(s) for _ in range(s)] for s in n_seeds],
        )
        for _ in range(resamples)
    )
    low = values[int(0.025 * (len(values) - 1))]
    high = values[int(0.975 * (len(values) - 1))]
    return Estimate(value=point, low=low, high=high, n_tasks=n_tasks)
