"""Generate tasks from seeds: family variants plus the generic perturbations."""

import random
from collections.abc import Sequence

from agent_verify.tasks.families import FAMILIES
from agent_verify.tasks.paraphrase import load_paraphrases
from agent_verify.tasks.perturb import date_shift, faults, rename, reorder, repeat
from agent_verify.tasks.schema import Task, Variant

GENERATOR_VERSION = 5
"""Bump when a change to the generators changes the tasks produced for a given seed. Older
versions stay reproducible through the `version` argument of `generate` and `build_task`.
Version 4 is version 1 plus the tool-failure variants (`faults`); version 5 is version 1 plus
a `paraphrase` variant, read from the committed paraphrases (`tasks.paraphrase`)."""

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
    5: {},
}
"""Per generator version: sentences appended to every variant's instruction, so that the
behaviour these families' contrast variants expect (version 1 left it implicit) is part of the
request. Version 2 states the exception alone, which made Qwen3-4B ask for confirmation or stop
after checking even when no exception applied; version 3 states the default action first.
Versions 4 and 5, like version 1, state none."""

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
    if version == 4:
        variants += faults(original)
    if version == 5:
        variants += paraphrased(original, f"{family}-{index:03d}", seed)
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


def paraphrased(original: Variant, task_id: str, seed: int) -> list[Variant]:
    """The task's accepted paraphrase, if it has one, as an invariant variant of the original.

    Paraphrases exist for the tasks of `tasks/v1` (seed 0); a task whose original no longer
    matches the paraphrased instruction is an error, not a silent skip.
    """
    found = load_paraphrases().get(task_id) if seed == 0 else None
    if found is None or found.rejected is not None:
        return []
    if found.instruction != original.instruction:
        raise ValueError(f"the paraphrase of {task_id} rewrites a different instruction")
    return [
        original.model_copy(
            update={"name": "paraphrase", "kind": "invariant", "instruction": found.paraphrase},
            deep=True,
        )
    ]


def generate(
    per_family: int,
    seed: int,
    version: int = GENERATOR_VERSION,
    families: Sequence[str] | None = None,
) -> list[Task]:
    """`per_family` tasks of every family, or only of `families` (each task is the same either
    way, since its random state depends only on the seed, family and index)."""
    chosen = list(FAMILIES) if families is None else list(families)
    unknown = sorted(set(chosen) - set(FAMILIES))
    if unknown:
        raise ValueError(f"unknown families: {', '.join(unknown)}")
    return [
        build_task(f, i, seed, version) for f in FAMILIES if f in chosen for i in range(per_family)
    ]
