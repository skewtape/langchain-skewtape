#!/usr/bin/env bash
# The five minute promise, tested: build the wheel, install it into a clean environment, and run the README's
# own command lines. Made with skewtape (https://skewtape.com).
#
# The README's `pip install langchain-skewtape` needs the package on PyPI, so this job installs the wheel it
# built. The download goes through the README's folder route (the newest sample, unzipped by hand) until
# GET /sample/{date} is live. Each README line is read from the README, so the docs cannot drift from this job.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)

python -m pip wheel "$repo" --no-deps -w "$work/dist"
python -m venv "$work/venv"
"$work/venv/bin/python" -m pip install "$work"/dist/*.whl

# From a folder that holds no source of the package, so the installed wheel is what runs.
cd "$work"
grep -E '^(curl|unzip) ' "$repo/README.md" | bash
dir=$(ls -d skewtape-sample-*/ | head -1)
dir=${dir%/}
cmd=$(grep -F "sample_dir='skewtape-sample-DATE'" "$repo/README.md" | sed "s|^python |$work/venv/bin/python |; s|skewtape-sample-DATE|$dir|")
test -n "$cmd" || { echo "the README has no folder route command"; exit 1; }
out=$(bash -c "$cmd")
echo "$out"
echo "$out" | grep -q '^skewtape sample '
echo "$out" | grep -q '^matched events read: '
echo "$out" | grep -q '^across '
