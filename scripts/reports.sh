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
