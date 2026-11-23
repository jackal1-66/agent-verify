#!/usr/bin/env bash
# Serve a model with vLLM's OpenAI-compatible API and native tool calling on port 8000.
#
# Usage: scripts/serve_vllm.sh <model id or local dir> <revision or "local"> <tool-call parser> \
#            [extra vllm args...]
#   scripts/serve_vllm.sh Qwen/Qwen3-4B-Instruct-2507 cdbee75f17c01a7cc42f958dc650907174af0554 hermes
#   scripts/serve_vllm.sh ibm-granite/granite-3.3-8b-instruct 51dd4bc2ade4059a6bd87649d68aa11e4fb2529b granite
#
# SERVED_MODEL_NAME overrides the name clients use (default: the first argument), e.g. for a
# merged fine-tuned model in a local directory.
#
# vLLM lives in its own virtualenv (VLLM_VENV) because it pins its own torch. On a V100
# (compute capability 7.0) use vLLM 0.9.2 with torch 2.7.0+cu126: newer builds dropped Volta
# kernels. V100s have no fast bfloat16, so weights are loaded in float16. Prefix caching stays
# off: its Triton prefill kernel fails to compile for compute capability 7.0.
set -euo pipefail
model=$1
revision=$2
parser=$3
shift 3
revision_args=()
if [[ $revision != local ]]; then
    revision_args=(--revision "$revision")
fi
exec "${VLLM_VENV:?set VLLM_VENV to the vLLM virtualenv}/bin/vllm" serve "$model" \
    "${revision_args[@]}" \
    --served-model-name "${SERVED_MODEL_NAME:-$model}" \
    --dtype half \
    --max-model-len 16384 \
    --gpu-memory-utilization 0.90 \
    --enable-auto-tool-choice \
    --tool-call-parser "$parser" \
    --seed 0 \
    --port 8000 \
    "$@"
