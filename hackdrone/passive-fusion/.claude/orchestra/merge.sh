#!/usr/bin/env bash
# merge.sh <slug> : rebase worktree-<slug> on main (NOTES.md conflicts resolved by union),
# run full tests + ruff in the worktree, then ff-only merge into main and re-test main.
set -euo pipefail
slug=$1
repo=/home/nathan/hackdrone/passive-fusion
wt=$repo/.claude/worktrees/$slug
cd "$wt"
[[ -z "$(git status --porcelain)" ]] || { echo "DIRTY worktree"; git status --short; exit 1; }
if ! git merge-base --is-ancestor main HEAD; then
  if ! git rebase main >/dev/null 2>&1; then
    while true; do
      conflicted=$(git diff --name-only --diff-filter=U)
      if [[ "$conflicted" == "NOTES.md" ]]; then
        # union: keep both sides, drop conflict markers
        sed -i '/^<<<<<<< /d; /^=======$/d; /^>>>>>>> /d' NOTES.md
        git add NOTES.md
        if GIT_EDITOR=true git rebase --continue >/dev/null 2>&1; then break; fi
      else
        echo "REBASE CONFLICT: $conflicted"; git rebase --abort; exit 1
      fi
    done
  fi
  echo "rebased on main"
fi
uv sync -q
uv run pytest -o addopts="" -p no:warnings 2>&1 | tail -1
uv run ruff check src tests | tail -1
cd "$repo"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "MAIN DIRTY"; git status --short; exit 1; }
git merge --ff-only "worktree-$slug" | tail -1
uv sync -q
echo "main:"; uv run pytest -o addopts="" -p no:warnings 2>&1 | tail -1
git log --oneline -1
