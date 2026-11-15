#!/bin/sh
# A build job's engine: pidscope-ml's release archive for the target (tools/fetch_engine.sh), handed to the build as
# PIDSCOPE_BUILD_ENGINE. Without a token to read it: a tag's build fails (a release without the filter advisor and
# the plant model), any other builds without them.
#   sh .github/engine.sh ASSET
set -eu
if [ -z "${GH_TOKEN:-}" ]; then
    if [ "${GITHUB_REF_TYPE:-}" = tag ]; then
        echo "::error::no ENGINE_TOKEN secret: a release needs the engine"
        exit 1
    fi
    echo "::warning::no ENGINE_TOKEN secret: built without the filter advisor and the plant model"
    exit 0
fi
echo "PIDSCOPE_BUILD_ENGINE=$(sh tools/fetch_engine.sh "$1")" >> "$GITHUB_ENV"
