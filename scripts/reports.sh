#!/usr/bin/env bash
# Regenerate every report under results/ from the traces in runs/.
# Usage: scripts/reports.sh [agent-verify executable]
set -euo pipefail
cd "$(dirname "$0")/.."
av=${1:-agent-verify}
heldout=cancel_event,reminder_cleanup,update_contact
training=airplane_message,create_reminder,forward_event_details,message_contact,noop_or_refuse,reschedule_event,schedule_event

pooled() {  # pooled <run prefix>: the seed-0 run and its seed 1 and 2 runs joined with +
    echo "runs/$1+runs/$1-seed1+runs/$1-seed2"
}

"$av" report runs/qwen3-4b-main runs/granite-4.0-micro-main runs/granite-3.3-8b-main \
    --out results
"$av" report runs/qwen3-4b-main runs/heldout-qwen3-4b-rft-{outcome,robust,outcome-matched} \
    --families "$heldout" --out results/heldout
for seed in 1 2; do
    "$av" report runs/qwen3-4b-main \
        runs/heldout-qwen3-4b-rft-{outcome,robust,outcome-matched}-seed$seed \
        --families "$heldout" --out results/heldout-seed$seed
done
"$av" report runs/qwen3-4b-main $(pooled heldout-qwen3-4b-rft-outcome) \
    $(pooled heldout-qwen3-4b-rft-robust) $(pooled heldout-qwen3-4b-rft-outcome-matched) \
    --families "$heldout" --out results/heldout-seeds
"$av" report $(pooled heldout-qwen3-4b-rft-robust) $(pooled heldout-qwen3-4b-rft-outcome) \
    $(pooled heldout-qwen3-4b-rft-outcome-matched) \
    --families "$heldout" --out results/heldout-seeds-vs-robust
"$av" report runs/qwen3-4b-main runs/infamily-qwen3-4b-rft-{outcome,robust,outcome-matched} \
    --families "$training" --out results/infamily
"$av" report runs/infamily-qwen3-4b-rft-{robust,outcome,outcome-matched} \
    --out results/infamily-vs-robust
"$av" report runs/fresh-qwen3-4b $(pooled fresh-qwen3-4b-rft-outcome) \
    $(pooled fresh-qwen3-4b-rft-robust) $(pooled fresh-qwen3-4b-rft-outcome-matched) \
    --out results/fresh
"$av" report $(pooled fresh-qwen3-4b-rft-robust) $(pooled fresh-qwen3-4b-rft-outcome) \
    $(pooled fresh-qwen3-4b-rft-outcome-matched) --out results/fresh-vs-robust
"$av" report runs/qwen3-4b-main runs/v2-qwen3-4b-main \
    --families create_reminder,message_contact --out results/v2
# Held-out families on both instance sets (tasks/v1 and tasks/v1-seed1): 120 tasks.
both() {  # both <run suffix>: the three seeds on tasks/v1, then on tasks/v1-seed1
    echo "$(pooled heldout-qwen3-4b-rft-$1)+$(pooled fresh-heldout-qwen3-4b-rft-$1)"
}
"$av" report runs/qwen3-4b-main+runs/fresh-heldout-qwen3-4b \
    $(both outcome) $(both robust) $(both outcome-matched) \
    --families "$heldout" --out results/heldout-120
"$av" report $(both robust) $(both outcome) $(both outcome-matched) \
    --families "$heldout" --out results/heldout-120-vs-robust
"$av" report runs/v1-qwen3-4b-dev runs/v3-qwen3-4b-dev --out results/v3-dev
"$av" report runs/glm-5.3-flash-main runs/qwen3-4b-main --out results/glm-5.3-flash
"$av" report runs/faults-qwen3-4b-main runs/faults-granite-4.0-micro-main --out results/faults
"$av" report runs/paraphrase-qwen3-4b-main runs/paraphrase-granite-4.0-micro-main \
    --out results/paraphrase
for judge in qwen3-4b qwen3-8b; do
    "$av" judge-report --judge runs/judge-$judge runs/qwen3-4b-main runs/granite-4.0-micro-main \
        --out results/judge-$judge
done
for judge in glm-5.3-flash glm-5.3-flash-state; do
    "$av" judge-report --judge runs/judge-$judge runs/qwen3-4b-main runs/granite-4.0-micro-main \
        runs/glm-5.3-flash-main --out results/judge-$judge
done
# GRPO (one training seed per reward), against RFT on the robust set (seed 0), on the same evals.
grpo() {  # grpo <run suffix>: held-out families on tasks/v1, then on tasks/v1-seed1
    echo "runs/heldout-qwen3-4b-$1+runs/fresh-heldout-qwen3-4b-$1"
}
"$av" report runs/qwen3-4b-main+runs/fresh-heldout-qwen3-4b $(grpo grpo-outcome) \
    $(grpo grpo-strict) $(grpo rft-robust) --families "$heldout" --out results/grpo-heldout-120
"$av" report $(grpo grpo-strict) $(grpo grpo-outcome) $(grpo rft-robust) \
    --families "$heldout" --out results/grpo-heldout-120-vs-strict
"$av" report runs/fresh-qwen3-4b runs/fresh-qwen3-4b-grpo-{outcome,strict} \
    runs/fresh-qwen3-4b-rft-robust --out results/grpo-fresh
"$av" report runs/fresh-qwen3-4b-grpo-strict runs/fresh-qwen3-4b-grpo-outcome \
    runs/fresh-qwen3-4b-rft-robust --out results/grpo-fresh-vs-strict
# Both verifiers on every GRPO training episode; evaluation differences from the strict-reward model.
"$av" reward-report checkpoints/qwen3-4b-grpo-{outcome,strict} \
    --eval runs/fresh-qwen3-4b-grpo-strict --eval runs/fresh-qwen3-4b-grpo-outcome \
    --eval runs/fresh-qwen3-4b --out results/grpo-rewards
# The reschedule_event duration exploit on 100 new tasks (tasks/v1-seed2).
"$av" report runs/reschedule-qwen3-4b-grpo-strict runs/reschedule-qwen3-4b-grpo-outcome \
    runs/reschedule-qwen3-4b --out results/grpo-reschedule
"$av" reward-report --eval runs/reschedule-qwen3-4b-grpo-strict \
    --eval runs/reschedule-qwen3-4b-grpo-outcome --eval runs/reschedule-qwen3-4b \
    --out results/grpo-reschedule-rewards
# GRPO with the Qwen3-8B judge as the reward (one training seed), against the base model and the
# outcome- and strict-reward GRPO models; the judge's verdicts on its training episodes.
"$av" report runs/qwen3-4b-main+runs/fresh-heldout-qwen3-4b $(grpo grpo-judge) \
    $(grpo grpo-outcome) $(grpo grpo-strict) --families "$heldout" \
    --out results/grpo-judge-heldout-120
"$av" report runs/fresh-qwen3-4b runs/fresh-qwen3-4b-grpo-{judge,outcome,strict} \
    --out results/grpo-judge-fresh
"$av" reward-report checkpoints/qwen3-4b-grpo-judge --out results/grpo-judge-rewards
# The same with the judge in the state view, against the base model, the transcript-judge model
# and the strict-reward model.
"$av" report runs/qwen3-4b-main+runs/fresh-heldout-qwen3-4b $(grpo grpo-judge-state) \
    $(grpo grpo-judge) $(grpo grpo-strict) --families "$heldout" \
    --out results/grpo-judge-state-heldout-120
"$av" report runs/fresh-qwen3-4b runs/fresh-qwen3-4b-grpo-{judge-state,judge,strict} \
    --out results/grpo-judge-state-fresh
"$av" reward-report checkpoints/qwen3-4b-grpo-judge-state --out results/grpo-judge-state-rewards
# The blind audit of the strict verifier: labels and other readers against the key.
"$av" audit report --out audit
# The Qwen3-8B judge on the evaluation episodes of the model trained on its verdicts and of the
# base model: new training-family instances, then new held-out instances.
"$av" judge-report --judge runs/judge-qwen3-8b-grpo-judge runs/fresh-qwen3-4b \
    runs/fresh-qwen3-4b-grpo-judge --out results/grpo-judge-judged-fresh
"$av" judge-report --judge runs/judge-qwen3-8b-grpo-judge runs/fresh-heldout-qwen3-4b \
    runs/fresh-heldout-qwen3-4b-grpo-judge --out results/grpo-judge-judged-heldout
# The Qwen3-8B judge in the state view: on the main runs, then on the evaluation episodes of the
# base model and both judge-reward GRPO models.
"$av" judge-report --judge runs/judge-qwen3-8b-state runs/qwen3-4b-main \
    runs/granite-4.0-micro-main --out results/judge-qwen3-8b-state
"$av" judge-report --judge runs/judge-qwen3-8b-state-grpo runs/fresh-qwen3-4b \
    runs/fresh-qwen3-4b-grpo-judge runs/fresh-qwen3-4b-grpo-judge-state \
    --out results/grpo-judge-state-judged-fresh
"$av" judge-report --judge runs/judge-qwen3-8b-state-grpo runs/fresh-heldout-qwen3-4b \
    runs/fresh-heldout-qwen3-4b-grpo-judge runs/fresh-heldout-qwen3-4b-grpo-judge-state \
    --out results/grpo-judge-state-judged-heldout
