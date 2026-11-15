#!/bin/sh
# pidscope-ml's release of the engine for one target, checked against the release's SHA256SUMS, into
# build/engine-dl/<release>/; prints the archive's path (for PIDSCOPE_BUILD_ENGINE). The release: ENGINE_RELEASE, else
# the one packaging/engine-release names; the repository: ENGINE_REPO (dzikus/pidscope-ml, private: gh needs a token
# that can read it, GH_TOKEN).
#   tools/fetch_engine.sh pidscope-ml-linux-x86_64.tar.gz
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ASSET=$1
TAG=${ENGINE_RELEASE:-$(cat "$ROOT/packaging/engine-release")}
REPO=${ENGINE_REPO:-dzikus/pidscope-ml}
D=$ROOT/build/engine-dl/$TAG
mkdir -p "$D"
gh release download "$TAG" -R "$REPO" -p "$ASSET" -p SHA256SUMS -D "$D" --clobber >&2
(cd "$D" && grep " $ASSET\$" SHA256SUMS | shasum -a 256 -c - >&2)
echo "$D/$ASSET"
