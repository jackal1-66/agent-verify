import json
from datetime import datetime

import pytest

from agent_verify.agent.backend import BackendError, Completion, SamplingParams
from agent_verify.agent.fake import FakeBackend, answer, scripted, tool_call
from agent_verify.agent.loop import Episode, derive_seed, run_episode
from agent_verify.env.records import Contact, World
from agent_verify.env.toolbox import default_registry


@pytest.fixture
def world() -> World:
    return World(
        now=datetime(2027, 1, 1, 9),
        contacts={"c1": Contact(id="c1", name="Ana Ruiz", phone="+1 555 0101")},
    )


def episode(
    world: World, outputs: list[Completion | BackendError], max_steps: int = 5
) -> tuple[Episode, list[float]]:
    sleeps: list[float] = []
    result = run_episode(
        FakeBackend(scripted(outputs)),
        default_registry(),
        world,
        "Text Ana that I'm late.",
        sampling=SamplingParams(),
        seed=1,
        max_steps=max_steps,
        max_retries=2,
        sleep=sleeps.append,
    )
    return result, sleeps


def test_final_answer_without_tools(world: World) -> None:
    result, _ = episode(world, [answer("Nothing to do.")])
    assert (result.termination, result.steps) == ("final_answer", 1)
    assert [m.role for m in result.messages] == ["system", "user", "assistant"]


def test_tool_calls_change_a_copy_of_the_state(world: World) -> None:
    result, _ = episode(
        world,
        [
            tool_call("send_message", '{"contact_id": "c1", "body": "late"}'),
            answer("Sent."),
        ],
    )
    assert result.termination == "final_answer"
    assert len(result.final_state.messages) == 1
    assert world.messages == {}  # the initial state is untouched
    tool_message = result.messages[3]
    assert tool_message.role == "tool" and tool_message.tool_call_id == "call_0"
    assert json.loads(tool_message.content or "")["ok"] is True


def test_invalid_tool_calls_are_reported_to_the_model(world: World) -> None:
    result, _ = episode(world, [tool_call("send_message", "{not json"), answer("Sorry.")])
    feedback = json.loads(result.messages[3].content or "")
    assert feedback["ok"] is False and feedback["error"]["code"] == "invalid_arguments"
    assert result.termination == "final_answer"


def test_step_limit(world: World) -> None:
    result, _ = episode(world, [tool_call("get_settings") for _ in range(3)], max_steps=3)
    assert (result.termination, result.steps) == ("step_limit", 3)


def test_malformed_output_is_retried_without_sleeping(world: World) -> None:
    result, sleeps = episode(world, [BackendError("malformed", "bad"), answer("Done.")])
    assert (result.termination, result.retries, sleeps) == ("final_answer", 1, [])
    assert len(result.backend_errors) == 1


def test_retries_are_bounded_and_labelled(world: World) -> None:
    failures: list[Completion | BackendError] = [BackendError("malformed", "bad")] * 3
    result, _ = episode(world, failures)
    assert (result.termination, result.retries, result.steps) == ("format_error", 2, 0)


def test_timeouts_back_off(world: World) -> None:
    outputs: list[Completion | BackendError] = [
        BackendError("timeout", "slow"),
        BackendError("server", "500"),
        answer("ok"),
    ]
    result, sleeps = episode(world, outputs)
    assert result.termination == "final_answer"
    assert sleeps == [1.0, 2.0]


def test_context_overflow_is_not_retried(world: World) -> None:
    result, _ = episode(world, [BackendError("context_overflow", "too long"), answer("never")])
    assert (result.termination, result.retries) == ("context_overflow", 0)


def test_failure_keeps_state_reached_so_far(world: World) -> None:
    outputs: list[Completion | BackendError] = [
        tool_call("set_setting", '{"name": "wifi", "value": false}')
    ]
    outputs += [BackendError("server", "down")] * 3
    result, _ = episode(world, outputs)
    assert result.termination == "server_error"
    assert result.final_state.settings.wifi is False


def test_derive_seed_is_stable_and_spread() -> None:
    assert derive_seed(0, "task", "original", 1) == derive_seed(0, "task", "original", 1)
    seeds = {derive_seed(0, "t", i) for i in range(1000)}
    assert len(seeds) == 1000
    assert all(0 <= s < 2**31 for s in seeds)
