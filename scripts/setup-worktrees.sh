#!/usr/bin/env bash
set -euo pipefail
repo=$(git rev-parse --show-toplevel); parent=$(dirname "$repo")
for pod in 1-sandbox 2-chaos 3-firewall 4-regression 5-ui 6-deploy; do
 branch="pod/$pod"; dest="$parent/proofgate-pod-$pod"
 [[ ! -e "$dest" ]] || { echo "Already exists: $dest" >&2; exit 1; }
 if git show-ref --verify --quiet "refs/heads/$branch"; then git worktree add "$dest" "$branch"; else git worktree add -b "$branch" "$dest" main; fi
done
git worktree list
