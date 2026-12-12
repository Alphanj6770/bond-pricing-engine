#!/bin/sh
# Create a fresh, unique output directory under ROOT and print its absolute path.
# Usage: scripts/new_run_dir.sh ROOT PREFIX      (ROOT may contain spaces; it is created if missing)
set -eu
root=${1:?usage: new_run_dir.sh ROOT PREFIX}
prefix=${2:?usage: new_run_dir.sh ROOT PREFIX}
mkdir -p "$root"
root=$(cd "$root" && pwd -P)
mktemp -d "$root/$prefix-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX"
