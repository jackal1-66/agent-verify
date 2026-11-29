import math

import pytest

from agent_verify.analysis.metrics import (
    Estimate,
    bootstrap,
    bootstrap_over_seeds,
    mean_over_tasks,
    pass_at_k,
    ratio_over_tasks,
)


@pytest.mark.parametrize(
    ("n", "c", "k", "expected"),
    [
        (4, 0, 1, 0.0),
        (4, 4, 1, 1.0),
        (4, 1, 1, 0.25),
        (4, 1, 2, 0.5),  # 1 - C(3,2)/C(4,2) = 1 - 3/6
        (4, 2, 2, 5 / 6),  # 1 - C(2,2)/C(4,2)
        (4, 1, 4, 1.0),
        (10, 3, 5, 1 - math.comb(7, 5) / math.comb(10, 5)),
    ],
)
def test_pass_at_k(n: int, c: int, k: int, expected: float) -> None:
    assert pass_at_k(n, c, k) == pytest.approx(expected)


def test_pass_at_1_is_the_success_rate() -> None:
    assert all(pass_at_k(8, c, 1) == pytest.approx(c / 8) for c in range(9))


@pytest.mark.parametrize(("n", "c", "k"), [(4, 5, 1), (4, 1, 0), (4, 1, 5), (4, -1, 1)])
def test_pass_at_k_rejects_bad_input(n: int, c: int, k: int) -> None:
    with pytest.raises(ValueError):
        pass_at_k(n, c, k)


def test_bootstrap_brackets_the_point_estimate_and_is_reproducible() -> None:
    values = [0.0, 0.25, 0.5, 1.0, 1.0, 0.75, 0.0, 0.5]
    first = bootstrap(len(values), mean_over_tasks(values), seed=1)
    second = bootstrap(len(values), mean_over_tasks(values), seed=1)
    assert first == second
    assert first.low <= first.value <= first.high
    assert first.value == pytest.approx(sum(values) / len(values))


def test_bootstrap_of_a_constant_has_zero_width() -> None:
    estimate = bootstrap(5, mean_over_tasks([0.5] * 5))
    assert (estimate.low, estimate.value, estimate.high) == (0.5, 0.5, 0.5)


def test_ratio_is_pooled_and_skips_empty_resamples() -> None:
    statistic = ratio_over_tasks([1, 0, 2], [2, 0, 2])
    assert statistic([0, 1, 2]) == pytest.approx(3 / 4)
    assert math.isnan(statistic([1, 1]))
    estimate = bootstrap(3, statistic)
    assert 0.5 <= estimate.low <= estimate.high <= 1.0


def test_estimate_formats_as_percent_and_undefined_as_na() -> None:
    assert str(Estimate(value=0.5, low=0.25, high=0.75, n_tasks=4)) == "50.0 [25.0, 75.0]"
    nan = float("nan")
    assert str(Estimate(value=nan, low=nan, high=nan, n_tasks=4)) == "n/a"


def test_seed_bootstrap_with_one_seed_matches_a_task_bootstrap_point() -> None:
    values = [0.0, 0.25, 1.0, 0.5, 0.75]
    estimate = bootstrap_over_seeds([[[v] for v in values]], [1.0])
    assert estimate.value == pytest.approx(0.5)
    assert estimate.low < 0.5 < estimate.high


def test_seed_variation_widens_the_interval() -> None:
    # Every task has the same mean over seeds, but one seed is much better than the others.
    same = [[0.5, 0.5, 0.5]] * 20
    spread = [[0.1, 0.5, 0.9]] * 20
    narrow = bootstrap_over_seeds([same], [1.0])
    wide = bootstrap_over_seeds([spread], [1.0])
    assert narrow.value == pytest.approx(wide.value) == pytest.approx(0.5)
    assert narrow.high - narrow.low == 0
    assert wide.high - wide.low > 0.3


def test_seed_bootstrap_difference_is_paired_and_reproducible() -> None:
    base = [[0.2], [0.4], [0.6]]
    other = [[0.3, 0.3], [0.5, 0.5], [0.7, 0.7]]
    first = bootstrap_over_seeds([base, other], [-1.0, 1.0])
    assert first == bootstrap_over_seeds([base, other], [-1.0, 1.0])
    assert (first.value, first.low, first.high) == pytest.approx((0.1, 0.1, 0.1))


@pytest.mark.parametrize(
    ("cells", "signs"),
    [
        ([[[0.5]]], [1.0, -1.0]),
        ([[[0.5]], [[0.5], [0.5]]], [1.0, 1.0]),
        ([[[0.5], [0.5, 0.5]]], [1.0]),
    ],
)
def test_seed_bootstrap_rejects_ragged_input(
    cells: list[list[list[float]]], signs: list[float]
) -> None:
    with pytest.raises(ValueError):
        bootstrap_over_seeds(cells, signs)
