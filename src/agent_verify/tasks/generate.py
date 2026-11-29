"""Generate tasks from seeds: family variants plus the generic perturbations."""

import random

from agent_verify.tasks.families import FAMILIES
from agent_verify.tasks.perturb import date_shift, faults, rename, reorder, repeat
from agent_verify.tasks.schema import Task

GENERATOR_VERSION = 4
"""Bump when a change to the generators changes the tasks produced for a given seed. Older
versions stay reproducible through the `version` argument of `generate` and `build_task`.
Version 4 is version 1 plus the tool-failure variants (`faults`)."""

STATED_POLICIES: dict[int, dict[str, str]] = {
    1: {},
    2: {
        "message_contact": "If more than one contact matches equally well, ask me which one I "
        "mean.",
        "create_reminder": "If I already have an open reminder for this, don't add another one.",
    },
    3: {
        "message_contact": "Send it right away; only if more than one contact matches equally "
        "well, ask me which one I mean first.",
        "create_reminder": "Go ahead and add it without asking me, unless I already have an open "
        "reminder for this.",
    },
    4: {},
}
"""Per generator version: sentences appended to every variant's instruction, so that the
behaviour these families' contrast variants expect (version 1 left it implicit) is part of the
request. Version 2 states the exception alone, which made Qwen3-4B ask for confirmation or stop
after checking even when no exception applied; version 3 states the default action first.
Version 4, like version 1, states none."""

DEV_EVERY = 5
"""Every DEV_EVERY-th task of each family goes to the dev split."""


def build_task(family: str, index: int, seed: int, version: int = GENERATOR_VERSION) -> Task:
    if version not in STATED_POLICIES:
        raise ValueError(f"unknown generator version {version}")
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
    if version >= 4:
        variants += faults(original)
    if policy := STATED_POLICIES[version].get(family):
        variants = [
            v.model_copy(update={"instruction": f"{v.instruction} {policy}"}) for v in variants
        ]
    return Task(
        id=f"{family}-{index:03d}",
        family=family,
        split="dev" if index % DEV_EVERY == 0 else "main",
        variants=variants,
    )


def generate(per_family: int, seed: int, version: int = GENERATOR_VERSION) -> list[Task]:
    return [build_task(f, i, seed, version) for f in FAMILIES for i in range(per_family)]
