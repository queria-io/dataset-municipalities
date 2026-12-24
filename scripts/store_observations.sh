#!/usr/bin/env bash
# This branch contains observations only. Never switch the working tree or force a push.
set -euo pipefail
[[ "$RUN_ID" =~ ^[0-9]+$ && "$ATTEMPT" =~ ^[0-9]+$ ]]
if [[ ! -s "$1" ]]; then
  echo "::notice::No municipal observations in this Apply attempt"
  exit 0
fi
ref=refs/heads/municipal-observations
path="runs/$RUN_ID-$ATTEMPT.jsonl.gz"
blob=$(gzip -n -c "$1" | git hash-object -w --stdin)
export GIT_INDEX_FILE="$RUNNER_TEMP/observations.index"
export GIT_AUTHOR_NAME='github-actions[bot]' GIT_AUTHOR_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
for try in 1 2 3 4 5; do
  base=""
  remote=$(git ls-remote origin "$ref")
  if [[ -n "$remote" ]]; then
    git fetch --no-tags --depth=1 origin "$ref"
    base=$(git rev-parse FETCH_HEAD)
    if git cat-file -e "$base:$path" 2>/dev/null; then
      test "$(git rev-parse "$base:$path")" = "$blob"
      exit 0
    fi
    git read-tree "$base"
  else
    git read-tree --empty
  fi
  git update-index --add --cacheinfo "100644,$blob,$path"
  python3 "$(dirname "$0")/index_observations.py" "$1"
  tree=$(git write-tree)
  message="data: record Apply $RUN_ID attempt $ATTEMPT"
  if [[ -n "$base" ]]; then
    commit=$(git commit-tree "$tree" -p "$base" -m "$message")
  else
    commit=$(git commit-tree "$tree" -m "$message")
  fi
  if git push origin "$commit:$ref"; then exit 0; fi
done
exit 1
