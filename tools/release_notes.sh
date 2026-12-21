#!/bin/sh
# The text of a release: its section of CHANGELOG.md, then what every release says (.github/release-notes.md).
#   tools/release_notes.sh v26.12.3
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
V=${1#v}
V=${V%%-*}
CHANGES=$(awk -v h="## $V" '$0 == h { p = 1; next } /^## / { p = 0 } p' "$ROOT/CHANGELOG.md")
[ -n "$CHANGES" ] || { echo "CHANGELOG.md has no section $V" >&2; exit 1; }
printf "## What's changed\n%s\n\n---\n\n" "$CHANGES"
cat "$ROOT/.github/release-notes.md"
