from agent_verify.agent.backend import ChatMessage, Completion, SamplingParams
from agent_verify.tasks.generate import build_task, generate
from agent_verify.tasks.paraphrase import (
    GREEDY,
    load_paraphrases,
    paraphrase_task,
    problem,
    required_phrases,
)

V1 = {t.id: t for t in generate(per_family=25, seed=0, version=1)}


class Scripted:
    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.sampling: list[SamplingParams] = []

    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        self.sampling.append(sampling)
        return Completion(content=self.answers.pop(0), tool_calls=[])


def test_required_phrases_keep_what_the_verifiers_check() -> None:
    task = V1["update_contact-002"]
    assert task.original.instruction == (
        "My accountant has a new phone number, +1 555 2150. Please update their contact."
    )
    required = required_phrases(task.original)
    assert "+1 555 2150" in required
    assert "2150" in required
    original = task.original
    keep = "Please change my accountant's number to +1 555 2150."
    assert problem(original, keep) is None
    assert problem(original, keep.replace("2150", "2151")) is not None
    assert problem(original, original.instruction) == "identical to the original"
    assert problem(original, "one\ntwo +1 555 2150") == "not a single line"


def test_paraphrase_task_retries_until_a_paraphrase_is_acceptable() -> None:
    task = V1["update_contact-002"]
    backend = Scripted(
        [task.original.instruction, "Please set my accountant's number to +1 555 2150."]
    )
    found, rejected = paraphrase_task(task, backend, "m", "r")
    assert found is not None and found.attempt == 1 and found.rejected is None
    assert found.paraphrase == "Please set my accountant's number to +1 555 2150."
    assert rejected == [f"identical to the original: {task.original.instruction!r}"]
    assert backend.sampling[0] == GREEDY and backend.sampling[1] != GREEDY


def test_committed_paraphrases_match_tasks_v1() -> None:
    paraphrases = load_paraphrases()
    for p in paraphrases.values():
        assert p.instruction == V1[p.task_id].original.instruction
        assert problem(V1[p.task_id].original, p.paraphrase) is None
    assert any(p.rejected for p in paraphrases.values())


def test_version_5_adds_only_accepted_paraphrases() -> None:
    paraphrases = load_paraphrases()
    for task_id, v1 in V1.items():
        family, index = task_id.rsplit("-", 1)
        v5 = build_task(family, int(index), 0, version=5)
        assert v5.variants[: len(v1.variants)] == v1.variants
        extra = v5.variants[len(v1.variants) :]
        p = paraphrases.get(task_id)
        if p is None or p.rejected is not None:
            assert extra == []
        else:
            (variant,) = extra
            assert variant.name == "paraphrase" and variant.kind == "invariant"
            assert variant.instruction == p.paraphrase
            assert variant.model_copy(update={"instruction": v1.original.instruction}) == (
                v1.original.model_copy(update={"name": "paraphrase", "kind": "invariant"})
            )
    assert build_task("airplane_message", 0, 1, version=5) == build_task(
        "airplane_message", 0, 1, version=1
    )
