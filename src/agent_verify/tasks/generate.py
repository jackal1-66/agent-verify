"""Generate tasks from seeds: family variants plus the generic perturbations."""

import random

from agent_verify.tasks.families import FAMILIES
from agent_verify.tasks.perturb import date_shift, rename, reorder, repeat
from agent_verify.tasks.schema import Task

GENERATOR_VERSION = 1
"""Bump when a change to the generators changes the tasks produced for a given seed."""

DEV_EVERY = 5
"""Every DEV_EVERY-th task of each family goes to the dev split."""


def build_task(family: str, index: int, seed: int) -> Task:
    # A string seed makes each task independent of how many tasks the other families have.
    rng = random.Random(f"{seed}:{family}:{index}")
    original, *specific = FAMILIES[family](rng)
    variants = [
        original,
        repeat(original),
        reorder(original),
        rename(original, rng),
        date_shift(original, rng),
        *specific,
    ]
    return Task(
        id=f"{family}-{index:03d}",
        family=family,
        split="dev" if index % DEV_EVERY == 0 else "main",
        variants=variants,
    )


def generate(per_family: int, seed: int) -> list[Task]:
    return [build_task(f, i, seed) for f in FAMILIES for i in range(per_family)]
