#!/usr/bin/env bash
# Release dev to the public main branch without docs/board/.
#
# The team board names teammates, so it stays on dev. A dev -> main merge would
# also publish every dev commit that ever touched the board, so a release is one
# new commit on top of main whose tree is dev's tree minus docs/board/.
#
#   scripts/release_main.sh build [<source-ref>]   # default origin/dev
#       Pushes nothing. Creates the local branch release/main-<UTC date> with
#       that commit and prints the push and PR commands.
#   scripts/release_main.sh check <ref> [<base>]   # default base origin/main
#       Fails if <ref> has docs/board/ or if any commit in <base>..<ref> touches it.
#       Run it on the release head before merging into main.
set -euo pipefail

PRIVATE_PATH="docs/board"

check() {
  local ref=$1 base=${2:-origin/main} failed=0
  if git ls-tree -d --name-only "$ref" -- "$PRIVATE_PATH" | grep -q .; then
    echo "release check: $ref contains $PRIVATE_PATH/. Build the release with: $0 build" >&2
    failed=1
  fi
  local touching
  touching=$(git rev-list "$base..$ref" -- "$PRIVATE_PATH")
  if [ -n "$touching" ]; then
    echo "release check: commits in $base..$ref touch $PRIVATE_PATH/ and would publish it in main's history:" >&2
    echo "$touching" >&2
    failed=1
  fi
  if [ "$failed" -ne 0 ]; then
    exit 1
  fi
  echo "release check: $ref is clean of $PRIVATE_PATH/ (base $base)"
}

build() {
  local source=${1:-origin/dev}
  git fetch --quiet origin main dev
  local index tree commit branch
  index=$(mktemp)
  trap 'rm -f "$index"' RETURN
  GIT_INDEX_FILE=$index git read-tree "$source"
  GIT_INDEX_FILE=$index git rm -r --cached --quiet --ignore-unmatch -- "$PRIVATE_PATH"
  tree=$(GIT_INDEX_FILE=$index git write-tree)
  if [ "$tree" = "$(git rev-parse origin/main^{tree})" ]; then
    echo "release build: main already matches $source without $PRIVATE_PATH/" >&2
    exit 1
  fi
  commit=$(git commit-tree "$tree" -p origin/main \
    -m "release: $(git rev-parse --short "$source") from dev" \
    -m "Tree of dev at $(git rev-parse "$source") without $PRIVATE_PATH/.")
  branch="release/main-$(date -u +%Y-%m-%d)"
  git branch "$branch" "$commit"
  check "$branch" origin/main
  echo "Push: git push origin $branch"
  echo "PR:   gh pr create --base main --head $branch"
}

case "${1:-}" in
  check) shift; check "$@" ;;
  build) shift; build "$@" ;;
  *) sed -n '2,14p' "$0" >&2; exit 2 ;;
esac
