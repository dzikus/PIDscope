#!/bin/sh
# pidscope-ml's release of the engine for one target into build/engine-dl/<release>/, checked; prints the archive's
# path (for PIDSCOPE_BUILD_ENGINE). The release: ENGINE_RELEASE, else the one packaging/engine-release names; the
# repository: ENGINE_REPO (dzikus/pidscope-ml, private: gh needs a token that can read it, GH_TOKEN).
# The release packaging/engine-release names is checked against packaging/engine-sha256, the sums kept beside it here:
# a release's own SHA256SUMS changes with its archives, these only by a commit. Another release (a run by hand that
# names one) has its own sums alone. A new engine: its name into engine-release, its SHA256SUMS into engine-sha256.
#   tools/fetch_engine.sh pidscope-ml-linux-x86_64.tar.gz
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ASSET=$1
PINNED=$(cat "$ROOT/packaging/engine-release")
TAG=${ENGINE_RELEASE:-$PINNED}
REPO=${ENGINE_REPO:-dzikus/pidscope-ml}
D=$ROOT/build/engine-dl/$TAG
mkdir -p "$D"
gh release download "$TAG" -R "$REPO" -p "$ASSET" -p SHA256SUMS -D "$D" --clobber >&2
if [ "$TAG" = "$PINNED" ]; then SUMS=$ROOT/packaging/engine-sha256; else SUMS=$D/SHA256SUMS; fi
(cd "$D" && grep " $ASSET\$" "$SUMS" | shasum -a 256 -c - >&2) || {
    echo "$ASSET of release $TAG is not the archive ${SUMS#"$ROOT"/} has the sum of" >&2
    exit 1
}
echo "$D/$ASSET"
