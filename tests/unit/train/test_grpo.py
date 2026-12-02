from collections import Counter
from pathlib import Path

import pytest

from agent_verify.agent.backend import Usage
from agent_verify.judge.runner import Judgment
from agent_verify.tasks.generate import build_task, generate
from agent_verify.train.grpo import (
    GRPOConfig,
    group_advantages,
    judge_rewards,
    load_grpo_config,
    prompt_pool,
    prompts_for,
)
from tests.factories import record

TASKS = generate(per_family=5, seed=0, version=1)
ROOT = Path(__file__).resolve().parents[3]


def test_pool_has_every_training_variant_but_the_control_and_no_held_out_family() -> None:
    pool = prompt_pool(TASKS, "main")
    assert pool
    assert all(t.split == "main" for t, _ in pool)
    assert not {t.family for t, _ in pool} & {"cancel_event", "reminder_cleanup", "update_contact"}
    assert "repeat" not in {v.name for _, v in pool}
    assert {"original", "contrast", "date_shift"} <= {v.name for _, v in pool}
    assert len(prompt_pool(TASKS, "all")) > len(pool)


def test_prompts_cover_the_pool_once_per_pass_and_are_reproducible() -> None:
    pool = prompt_pool(TASKS, "main")
    per = 7
    passes = [prompts_for(pool, i, per, seed=3) for i in range(len(pool) // per)]
    seen = Counter((t.id, v.name) for batch in passes for t, v in batch)
    assert max(seen.values()) == 1
    assert prompts_for(pool, 2, per, seed=3) == passes[2]
    assert prompts_for(pool, 2, per, seed=4) != passes[2]


def test_group_advantages_are_zero_for_uniform_groups() -> None:
    assert group_advantages([[1, 1, 1], [0, 0], [1, 0, 0, 1]]) == [
        [0, 0, 0],
        [0, 0],
        [0.5, -0.5, -0.5, 0.5],
    ]


@pytest.mark.parametrize("reward", ["outcome", "strict", "judge"])
def test_committed_configs_load(reward: str) -> None:
    config = load_grpo_config(ROOT / "configs" / f"grpo-qwen3-4b-{reward}.toml")
    assert config.reward == reward
    assert config.prompts_per_iteration * config.group_size == 128


def test_judge_reward_needs_a_judge_config_and_merged_serving() -> None:
    base = load_grpo_config(ROOT / "configs" / "grpo-qwen3-4b-judge.toml").model_dump()
    assert base["judge_config"] is not None and base["serving"] == "merged"
    with pytest.raises(ValueError, match="needs serving = 'merged'"):
        GRPOConfig.model_validate(base | {"serving": "lora"})
    with pytest.raises(ValueError, match="judge_config is required"):
        GRPOConfig.model_validate(base | {"judge_config": None})
    with pytest.raises(ValueError, match="judge_config is required"):
        GRPOConfig.model_validate(base | {"reward": "strict"})


def test_judge_rewards_score_no_verdict_as_a_fail() -> None:
    task = build_task("create_reminder", 0, 0)
    groups = [[record(task, task.original, [], sample=i) for i in range(3)]]
    judgments = {
        (task.id, "original", i): Judgment(
            judged_run="g",
            task_id=task.id,
            variant="original",
            sample=i,
            verdict=verdict,
            text=None,
            judge="j",
            revision="r",
            prompt_version="p",
            seed=0,
            attempts=1,
            errors=[],
            usage=Usage(),
        )
        for i, verdict in enumerate([True, False, None])
    }
    assert judge_rewards(groups, judgments) == [[1.0, 0.0, 0.0]]
