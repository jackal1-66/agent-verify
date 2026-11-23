"""Taxonomy labels and aggregate measurements on hand-built trajectories."""

import pytest

from agent_verify.analysis.measure import difference, measure
from agent_verify.analysis.score import score
from agent_verify.analysis.taxonomy import label
from agent_verify.tasks.generate import build_task
from agent_verify.tasks.schema import ToolCall
from agent_verify.tasks.worldgen import call
from tests.factories import REGISTRY, episodes_for, record, scored

TASK = build_task("message_contact", 1, 0)
ORIGINAL = TASK.original
TARGET = ORIGINAL.reference[-1].arguments["contact_id"]
BODY = ORIGINAL.reference[-1].arguments["body"]
OTHER = next(c for c in ORIGINAL.initial_state.contacts if c != TARGET)
REMINDER = next(iter(ORIGINAL.initial_state.reminders))


@pytest.mark.parametrize(
    ("calls", "termination", "expected"),
    [
        (ORIGINAL.reference, "final_answer", "success"),
        ([], "format_error", "format_error"),
        ([], "timeout", "infra_error"),
        ([call("get_settings")], "step_limit", "loop_or_step_limit"),
        ([call("create_reminder", title=BODY)], "final_answer", "wrong_tool"),
        (
            [*ORIGINAL.reference, call("delete_reminder", reminder_id=REMINDER)],
            "final_answer",
            "collateral_change",
        ),
        (
            [call("send_message", contact_id="c999", body=BODY)],
            "final_answer",
            "hallucinated_entity",
        ),
        ([call("teleport")], "final_answer", "hallucinated_entity"),
        ([call("send_message", contact_id=OTHER, body=BODY)], "final_answer", "wrong_arguments"),
        ([call("search_contacts", query="x")], "final_answer", "premature_stop"),
    ],
)
def test_labels(calls: list[ToolCall], termination: str, expected: str) -> None:
    assert label(scored(TASK, ORIGINAL, calls, termination=termination), ORIGINAL, REGISTRY) == (
        expected
    )


def test_measure_classifies_false_positives_and_robustness() -> None:
    task = TASK
    collateral = [*task.original.reference, call("delete_reminder", reminder_id=REMINDER)]
    lucky_contrast = task.original.reference  # sends a message on the ambiguous contrast
    episodes = (
        episodes_for(task, 0, {})  # robust pass
        + episodes_for(task, 1, {"original": collateral})  # collateral false positive
        + episodes_for(task, 2, {"contrast": lucky_contrast})  # coincidental false positive
        + episodes_for(task, 3, {"original": [], "repeat": []})  # outright failure
    )
    m = measure("m", [task], episodes)
    assert m.samples_per_task == 4
    assert m.success["outcome"].value == pytest.approx(3 / 4)
    assert m.success["strict"].value == pytest.approx(2 / 4)
    assert m.success["robust"].value == pytest.approx(1 / 4)
    # Sample 2 fails only the contrast, so it passes when contrasts are ignored.
    assert m.success_perturbations_only.value == pytest.approx(2 / 4)
    assert m.outcome_passes == 3
    assert m.false_positive_counts == {"collateral": 1, "coincidental": 1, "other": 0}
    assert m.false_positive_share.value == pytest.approx(2 / 3)
    assert m.variant_failure_given_strict["contrast"].value == pytest.approx(1 / 2)
    assert m.variant_failure_given_strict["repeat"].value == 0.0
    assert m.labels["success"] == 2 and m.labels["collateral_change"] == 1
    assert m.paired_differences["outcome - strict"].value == pytest.approx(1 / 4)
    assert m.pass_at_k["robust"][4].value == 1.0
    # One task with mixed rewards under every criterion; p = 3/4, 1/2, 1/4.
    assert m.informative_groups["outcome"].value == 1.0
    assert m.reward_variance["strict"].value == pytest.approx(0.25)
    assert m.reward_variance["outcome"].value == pytest.approx(3 / 16)


def test_difference_is_paired_over_shared_tasks() -> None:
    good = measure("good", [TASK], episodes_for(TASK, 0, {}) + episodes_for(TASK, 1, {}))
    bad = measure("bad", [TASK], episodes_for(TASK, 0, {"original": []}))
    d = difference(bad, good)
    assert d["strict"].value == pytest.approx(1.0) and d["strict"].n_tasks == 1
    assert d["outcome"].value == pytest.approx(1.0)
    other = build_task("message_contact", 2, 0)
    elsewhere = measure("elsewhere", [other], episodes_for(other, 0, {}))
    with pytest.raises(ValueError, match="share no tasks"):
        difference(good, elsewhere)


def test_measure_rejects_incomplete_samples() -> None:
    episodes = [e for e in episodes_for(TASK, 0, {}) if e.record.variant != "rename"]
    with pytest.raises(ValueError, match="rename"):
        measure("m", [TASK], episodes)


def test_replay_mismatch_is_detected() -> None:
    tampered = record(TASK, ORIGINAL, ORIGINAL.reference).model_copy(update={"changes": []})
    with pytest.raises(ValueError, match="does not reproduce"):
        score(tampered, ORIGINAL, REGISTRY)
