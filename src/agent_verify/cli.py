"""Command-line interface: `agent-verify <command>`."""

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent_verify.analysis.judge import write_judge_report
from agent_verify.analysis.report import write_report
from agent_verify.analysis.rewards import write_reward_report
from agent_verify.judge.runner import load_judge_config, make_judge_backend, run_judge
from agent_verify.log import setup_logging
from agent_verify.run.config import ModelSection, load_config
from agent_verify.run.runner import make_backend, run
from agent_verify.tasks.check import check_task
from agent_verify.tasks.generate import GENERATOR_VERSION, generate
from agent_verify.tasks.paraphrase import (
    PARAPHRASE_FILE,
    Paraphrase,
    load_paraphrases,
    paraphrase_task,
    write_paraphrases,
)
from agent_verify.tasks.store import load_tasks, write_tasks


def _tasks_generate(args: argparse.Namespace) -> int:
    families = args.families.split(",") if args.families else None
    tasks = generate(args.per_family, args.seed, args.generator_version, families)
    write_tasks(
        args.out,
        tasks,
        seed=args.seed,
        per_family=args.per_family,
        generator_version=args.generator_version,
        families=families,
    )
    variants = sum(len(t.variants) for t in tasks)
    print(f"wrote {len(tasks)} tasks ({variants} variants) to {args.out}")
    return 0


def _tasks_check(args: argparse.Namespace) -> int:
    tasks = load_tasks(args.dir)
    failures = 0
    for task in tasks:
        for problem in check_task(task):
            failures += 1
            print(f"{task.id}: {problem}")
    per_family = Counter(t.family for t in tasks)
    print(f"checked {len(tasks)} tasks in {len(per_family)} families: {failures} problems")
    return 1 if failures else 0


def _tasks_paraphrase(args: argparse.Namespace) -> int:
    model = ModelSection(backend="vllm", name=args.model, revision=args.revision)
    backend = make_backend(model)
    tasks = load_tasks(args.dir)
    written: list[Paraphrase] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        for task, (found, rejected) in zip(
            tasks,
            pool.map(lambda t: paraphrase_task(t, backend, args.model, args.revision), tasks),
            strict=True,
        ):
            for reason in rejected:
                print(f"{task.id}: rejected: {reason}")
            if found is None:
                print(f"{task.id}: no acceptable paraphrase")
            else:
                written.append(found)
    # Keep the review of a paraphrase the model wrote again word for word.
    reviewed = load_paraphrases(args.out) if args.out.exists() else {}
    for i, p in enumerate(written):
        old = reviewed.get(p.task_id)
        if old is not None and old.paraphrase == p.paraphrase:
            written[i] = p.model_copy(update={"rejected": old.rejected})
    write_paraphrases(args.out, written)
    print(f"wrote {len(written)} paraphrases of {len(tasks)} tasks to {args.out}")
    return 0


def _run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.workers is not None:
        config.run.workers = args.workers
    count = run(config, make_backend(config.model), limit=args.limit)
    print(f"ran {count} episodes into {config.run.output_dir}")
    return 0


def _report(args: argparse.Namespace) -> int:
    families = frozenset(args.families.split(",")) if args.families else None
    runs = [[Path(part) for part in spec.split("+")] for spec in args.runs]
    write_report(runs, args.out, families)
    print(f"wrote {args.out / 'report.md'}")
    return 0


def _judge(args: argparse.Namespace) -> int:
    config = load_judge_config(args.config)
    if args.workers is not None:
        config.judge.workers = args.workers
    count = run_judge(config, make_judge_backend(config), limit=args.limit)
    print(f"judged {count} trajectories into {config.judge.output_dir}")
    return 0


def _judge_report(args: argparse.Namespace) -> int:
    families = frozenset(args.families.split(",")) if args.families else None
    write_judge_report(args.judge, args.runs, args.out, families)
    print(f"wrote {args.out / 'report.md'}")
    return 0


def _reward_report(args: argparse.Namespace) -> int:
    evals = [[Path(part) for part in spec.split("+")] for spec in args.eval or []]
    if not args.training and not evals:
        raise SystemExit("reward-report: give GRPO output directories, --eval runs, or both")
    write_reward_report(args.training, evals, args.out)
    print(f"wrote {args.out / 'report.md'}")
    return 0


def _audit_sample(args: argparse.Namespace) -> int:
    from agent_verify.analysis.audit import SHEET_FILE, sample_command

    runs = [[Path(part) for part in spec.split("+")] for spec in args.runs]
    items = sample_command(runs, args.out, args.seed)
    print(f"wrote {len(items)} items to {args.out / SHEET_FILE}")
    return 0


def _audit_report(args: argparse.Namespace) -> int:
    from agent_verify.analysis.audit import audit_report

    audit_report(args.out)
    print(f"wrote {args.out / 'report.md'}")
    return 0


def _train(args: argparse.Namespace) -> int:
    # Imported here: torch and peft are an optional extra (`pip install agent-verify[train]`).
    from agent_verify.train.sft import load_train_config, train

    merged = train(load_train_config(args.config))
    print(f"merged model written to {merged}")
    return 0


def _grpo(args: argparse.Namespace) -> int:
    from agent_verify.train.grpo import load_grpo_config, train_grpo

    merged = train_grpo(load_grpo_config(args.config))
    print(f"merged model written to {merged}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-verify")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--log-json", action="store_true", help="log as JSON lines")
    commands = parser.add_subparsers(dest="command", required=True)

    tasks = commands.add_parser("tasks", help="generate or check task files")
    task_commands = tasks.add_subparsers(dest="tasks_command", required=True)
    gen = task_commands.add_parser("generate", help="generate task files from seeds")
    gen.add_argument("--out", type=Path, default=Path("tasks/v1"))
    gen.add_argument("--per-family", type=int, default=25)
    gen.add_argument("--seed", type=int, default=0)
    gen.add_argument(
        "--generator-version",
        type=int,
        default=GENERATOR_VERSION,
        help="reproduce task files written by an older generator (1 for tasks/v1)",
    )
    gen.add_argument("--families", help="comma-separated families to generate (default: all)")
    gen.set_defaults(handler=_tasks_generate)
    check = task_commands.add_parser("check", help="validate tasks and replay references")
    check.add_argument("--dir", type=Path, default=Path("tasks/v1"))
    check.set_defaults(handler=_tasks_check)

    para = task_commands.add_parser(
        "paraphrase", help="reword every original instruction with a served chat model"
    )
    para.add_argument("--dir", type=Path, default=Path("tasks/v1"))
    para.add_argument("--out", type=Path, default=PARAPHRASE_FILE)
    para.add_argument("--model", required=True, help="model name the server serves")
    para.add_argument("--revision", required=True, help="the served model's revision")
    para.set_defaults(handler=_tasks_paraphrase)

    run_parser = commands.add_parser("run", help="run a model on tasks (resumable)")
    run_parser.add_argument("config", type=Path)
    run_parser.add_argument("--workers", type=int, help="override run.workers")
    run_parser.add_argument("--limit", type=int, help="run at most this many new episodes")
    run_parser.set_defaults(handler=_run)

    report = commands.add_parser("report", help="regenerate tables and figures from traces")
    report.add_argument(
        "runs",
        nargs="+",
        help="run output directories; join several with '+' to combine them into one model: "
        "runs on the same task set are pooled (e.g. different training seeds), runs on "
        "different task sets are concatenated",
    )
    report.add_argument("--out", type=Path, default=Path("results"))
    report.add_argument(
        "--families", help="comma-separated families to restrict every run to (default: all)"
    )
    report.set_defaults(handler=_report)

    judge = commands.add_parser("judge", help="grade trajectories with an LLM judge (resumable)")
    judge.add_argument("config", type=Path)
    judge.add_argument("--workers", type=int, help="override judge.workers")
    judge.add_argument("--limit", type=int, help="judge at most this many new trajectories")
    judge.set_defaults(handler=_judge)

    judge_report = commands.add_parser(
        "judge-report", help="compare LLM-judge verdicts with the state-based verifiers"
    )
    judge_report.add_argument("runs", nargs="+", type=Path, help="judged run directories")
    judge_report.add_argument(
        "--judge", action="append", type=Path, required=True, help="judge output directory"
    )
    judge_report.add_argument("--out", type=Path, default=Path("results/judge"))
    judge_report.add_argument("--families", help="comma-separated families to restrict to")
    judge_report.set_defaults(handler=_judge_report)

    rewards = commands.add_parser(
        "reward-report", help="where the outcome and strict rewards disagree in GRPO training"
    )
    rewards.add_argument("training", nargs="*", type=Path, help="GRPO output directories")
    rewards.add_argument(
        "--eval",
        action="append",
        help="an evaluation run to compare (repeatable; join directories with '+' as in report)",
    )
    rewards.add_argument("--out", type=Path, default=Path("results/rewards"))
    rewards.set_defaults(handler=_reward_report)

    audit = commands.add_parser("audit", help="blind manual check of the strict verifier")
    audit_commands = audit.add_subparsers(dest="audit_command", required=True)
    audit_sample = audit_commands.add_parser("sample", help="write a blind audit sheet")
    audit_sample.add_argument(
        "runs", nargs="+", help="evaluation runs (join directories with '+' as in report)"
    )
    audit_sample.add_argument("--seed", type=int, default=0)
    audit_sample.add_argument("--out", type=Path, default=Path("audit"))
    audit_sample.set_defaults(handler=_audit_sample)
    audit_report = audit_commands.add_parser("report", help="compare the marks with strict")
    audit_report.add_argument("--out", type=Path, default=Path("audit"))
    audit_report.set_defaults(handler=_audit_report)

    train_parser = commands.add_parser("train", help="LoRA fine-tuning on accepted trajectories")
    train_parser.add_argument("config", type=Path)
    train_parser.set_defaults(handler=_train)

    grpo = commands.add_parser(
        "grpo", help="online RL with group-relative advantages (LoRA; starts its own vLLM)"
    )
    grpo.add_argument("config", type=Path)
    grpo.set_defaults(handler=_grpo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.log_level, as_json=args.log_json)
    code: int = args.handler(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
