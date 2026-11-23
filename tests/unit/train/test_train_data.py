import json

import pytest

from agent_verify.env.toolbox import default_registry
from agent_verify.tasks.generate import build_task
from agent_verify.tasks.worldgen import call
from agent_verify.train.data import select, to_template_messages
from tests.factories import episodes_for

TASK = build_task("message_contact", 1, 0)
HELDOUT = build_task("cancel_event", 1, 0)
REMINDER = next(iter(TASK.original.initial_state.reminders))


def scored_samples() -> list:  # type: ignore[type-arg]
    collateral = [*TASK.original.reference, call("delete_reminder", reminder_id=REMINDER)]
    return (
        episodes_for(TASK, 0, {})
        + episodes_for(TASK, 1, {"original": collateral})
        + episodes_for(TASK, 2, {"contrast": TASK.original.reference})
        + episodes_for(HELDOUT, 0, {})
    )


def test_outcome_selection_keeps_false_positives() -> None:
    chosen = select([TASK, HELDOUT], scored_samples(), "outcome", per_task=100, seed=0)
    keys = {r.key for r in chosen}
    assert (TASK.id, "original", 1) in keys  # collateral, but the outcome check accepts it
    assert all(r.task_id != HELDOUT.id for r in chosen)


def test_robust_selection_keeps_only_robust_samples_and_strict_passes() -> None:
    chosen = select([TASK, HELDOUT], scored_samples(), "robust", per_task=100, seed=0)
    assert {r.sample for r in chosen} == {0}
    assert len(chosen) == len(TASK.variants)  # every variant of sample 0 passes strict


def test_matched_selection_has_the_robust_size_and_tasks_but_outcome_acceptance() -> None:
    robust = select([TASK, HELDOUT], scored_samples(), "robust", per_task=100, seed=0)
    matched = select([TASK, HELDOUT], scored_samples(), "outcome_matched", per_task=100, seed=0)
    assert len(matched) == len(robust)
    assert {r.task_id for r in matched} == {TASK.id}
    assert {r.sample for r in matched} != {0}  # drawn from every outcome-accepted sample


def test_selection_is_capped_and_seeded() -> None:
    first = select([TASK], scored_samples(), "outcome", per_task=3, seed=1)
    again = select([TASK], scored_samples(), "outcome", per_task=3, seed=1)
    assert len(first) == 3 and [r.key for r in first] == [r.key for r in again]


def test_template_messages_parse_arguments() -> None:
    record = episodes_for(TASK, 0, {})[0].record
    messages = to_template_messages(record.messages)
    call_message = next(m for m in messages if "tool_calls" in m)
    assert isinstance(call_message["tool_calls"][0]["function"]["arguments"], dict)


QWEN = "Qwen/Qwen3-4B-Instruct-2507"
QWEN_REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"


def test_tokenize_labels_only_assistant_turns() -> None:
    hub = pytest.importorskip("huggingface_hub")
    pytest.importorskip("transformers")
    try:  # only the tokenizer files, and only from the local Hugging Face cache
        hub.hf_hub_download(
            QWEN, "tokenizer_config.json", revision=QWEN_REVISION, local_files_only=True
        )
    except hub.errors.LocalEntryNotFoundError:
        pytest.skip("Qwen tokenizer not in the local Hugging Face cache")
    from agent_verify.train.sft import IGNORE, load_tokenizer, tokenize

    tokenizer = load_tokenizer(QWEN, QWEN_REVISION)
    record = episodes_for(TASK, 0, {})[0].record
    tokenized = tokenize(record, tokenizer, default_registry().schemas())
    labelled = tokenizer.decode(
        [t for t, lab in zip(tokenized.input_ids, tokenized.labels, strict=True) if lab != IGNORE]
    )
    assert "send_message" in labelled and "done" in labelled
    assert TASK.original.instruction not in labelled
    assert json.dumps({"ok": True})[:5] not in labelled
