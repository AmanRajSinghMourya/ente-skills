#!/usr/bin/env bash
# One bounded wait for one head. States differ for fork and upstream workflows.
set -euo pipefail
[[ $# -ge 2 && $# -le 4 ]] || { echo "usage: wait_review.sh <owner/repo> <pr> [seconds] [head-sha]" >&2; exit 2; }
here="$(cd "$(dirname "$0")" && pwd)"
args=("$1" "$2" --wait "${3:-1800}")
[[ $# -lt 4 ]] || args+=(--head "$4")
exec python3 "$here/snapshot.py" "${args[@]}"
