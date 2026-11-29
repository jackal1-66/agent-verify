"""Consistency checks that every generated task must pass."""

import calendar

from agent_verify.env.tools import FAULT_ERRORS
from agent_verify.tasks.schema import Task
from agent_verify.tasks.verifiers import replay, verify


def check_task(task: Task) -> list[str]:
    """Problems with a task; an empty list means it is usable."""
    problems = []
    for variant in task.variants:
        final, results = replay(variant, variant.reference)
        failed = [r.error for r in results if not r.ok]
        if variant.fault is not None:
            # The injected failure is the one reference call allowed to fail.
            injected = FAULT_ERRORS[variant.fault.effect][0]
            if [e.code for e in failed if e] != [injected]:
                problems.append(f"{variant.name}: injected fault did not fire once: {failed}")
            failed = [e for e in failed if e and e.code != injected]
            if variant.fault.effect == "none":
                # Not retrying must fail, or the variant tests nothing.
                unretried, _ = replay(variant, task.original.reference)
                if verify(variant, unretried).strict:
                    problems.append(f"{variant.name}: the original reference also passes")
        if failed:
            problems.append(f"{variant.name}: reference call failed: {failed}")
        verdict = verify(variant, final)
        if not (verdict.outcome and verdict.strict):
            problems.append(f"{variant.name}: reference rejected: {verdict}")
        if variant.kind == "contrast":
            # The original's behaviour must be wrong on a contrast variant, or it contrasts nothing.
            final, _ = replay(variant, task.original.reference)
            if verify(variant, final).strict:
                problems.append(f"{variant.name}: original reference also passes")
    names = {v.name for v in task.variants}
    for required in ("original", "repeat", "reorder", "rename", "date_shift"):
        if required not in names:
            problems.append(f"missing variant {required}")
    if "date_shift" in names:
        now = task.variant("date_shift").initial_state.now
        if now.day < calendar.monthrange(now.year, now.month)[1] - 1:
            problems.append(f"date_shift: {now} is not at the end of a month")
    if "rename" in names:
        before = {c.name for c in task.original.initial_state.contacts.values()}
        after = {c.name for c in task.variant("rename").initial_state.contacts.values()}
        if before & after:
            problems.append(f"rename: names unchanged: {sorted(before & after)}")
    return problems
