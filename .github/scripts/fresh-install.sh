#!/usr/bin/env bash
# The five minute promise, tested: build the wheel, install it into a clean environment with a clean cache, and
# run the README's own main path, as written, against the live route GET /sample/{date}. Made with skewtape
# (https://skewtape.com).
#
# The README's `pip install langchain-skewtape` needs the package on PyPI, so this job installs the wheel it
# built; every other command is read from the README, so the docs cannot drift from this job. The main path
# downloads the pinned sample once. The README's folder route is run on the zip that download kept, so this job
# makes no second download (each one counts in skewtape's sample downloads).
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)

python -m pip wheel "$repo" --no-deps -w "$work/dist"
python -m venv "$work/venv"
"$work/venv/bin/python" -m pip install "$work"/dist/*.whl

# From a folder that holds no source of the package, with a cache of its own: the installed wheel is what runs,
# on a machine that has never seen the sample.
cd "$work"
export XDG_CACHE_HOME="$work/cache"

# 1. The main path: the README's python line, as written, and its output is the README's result block.
cmd=$(grep -F 'SkewtapeBacktestTool().invoke({})' "$repo/README.md" | head -1 | sed "s|^python |$work/venv/bin/python |")
test -n "$cmd" || { echo "the README has no main path command"; exit 1; }
out=$(bash -c "$cmd")
echo "$out"
block=$(awk '/^```text$/{f=1;next} f&&/^```$/{exit} f' "$repo/README.md")
test -n "$block" || { echo "the README has no result block"; exit 1; }
if [ "$out" != "$block" ]; then
  echo "the output is not the README's result block:"
  diff <(echo "$block") <(echo "$out") || true
  exit 1
fi

# 2. The folder route: its commands are in the README; its zip is the one step 1 kept.
grep -qF 'curl -L -o sample.zip https://api.skewtape.com/sample/latest' "$repo/README.md"
grep -qF 'unzip sample.zip' "$repo/README.md"
zip=$(ls "$XDG_CACHE_HOME"/langchain-skewtape/skewtape-sample-*.zip | head -1)
unzip -q "$zip"
dir=$(ls -d skewtape-sample-*/ | head -1)
dir=${dir%/}
cmd=$(grep -F "sample_dir='skewtape-sample-DATE'" "$repo/README.md" | sed "s|^python |$work/venv/bin/python |; s|skewtape-sample-DATE|$dir|")
test -n "$cmd" || { echo "the README has no folder route command"; exit 1; }
out=$(bash -c "$cmd")
if [ "$out" != "$block" ]; then
  echo "the folder route does not print the README's result block:"
  diff <(echo "$block") <(echo "$out") || true
  exit 1
fi
echo "the main path and the folder route both print the README's block"
