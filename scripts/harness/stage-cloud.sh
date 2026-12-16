#!/usr/bin/env bash
# Run inside a newly unpacked, private release on the experiment server only.
set -euo pipefail
umask 077
release=$(cd "$(dirname "$0")/../.." && pwd -P)
base="$HOME/.local/share/movielens-iteration04"
[[ $(id -un) = movielens && $release == "$base"/releases/release.* && ! -e "$release/accepted" ]] || exit 2
cd "$release"
formal=${1:?formal experiment directory required}
[[ $formal =~ ^/var/tmp/movie-35-it4-[0-9]+-[0-9]+$ ]] || exit 2
export PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset HARNESS_API_KEY HARNESS_RUN_CODE HARNESS_DEMO_ROOT MODEL_API_KEY MODEL_API_KEY_BACKUP
# Keep the demo usable even after /var/tmp is cleared. Never modify an older release.
venv="$base/python-$(sha256sum requirements.lock | cut -c1-20)"
if [[ ! -e $venv/ready ]]; then
  python3 -m venv "$venv"
  "$venv/bin/python" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.lock
  "$venv/bin/python" -m pip check
  touch "$venv/ready"
fi
ln -s "$venv" .venv
python=.venv/bin/python
mkdir -m 700 demo
if [[ -r $formal/results/input/split.json && -r $formal/results/input/profiles.npz ]]; then
  mkdir -m 700 demo/input
  cp "$formal/results/input/"{split.json,profiles.npz} demo/input/
else
  "$python" -m movielens_agent.harness prepare --root demo --manifest /opt/movielens/shared/handoff/iteration-01/dataset-manifest.json
fi
mv 35.pdf demo/35.pdf
for script in scripts/harness/*.sh; do bash -n "$script"; done
"$python" -m py_compile scripts/harness/{browser-check,session-cloud,accept-live}.py
"$python" -c 'from pathlib import Path; from movielens_agent.harness.tools import load; print("Verified input profiles:", len(load(Path("demo/input")).users))'
"$python" -m unittest discover -s tests -p test_iteration04.py -v
"$python" -m unittest discover -s tests -p test_harness_web.py -v
if command -v node >/dev/null; then
  node --check src/movielens_agent/web/harness.js
  node --check src/movielens_agent/web/harness-cloud.js
fi
# The browser and its Python package are not part of the application or the formal environment.
if [[ -n ${HARNESS_BROWSER_PYTHON:-} ]]; then
  browser_python=$HARNESS_BROWSER_PYTHON
elif "$python" -c 'import playwright.sync_api' 2>/dev/null; then
  browser_python=$python
else
  if [[ ! -x $base/browser/bin/python ]]; then python3 -m venv "$base/browser"; fi
  browser_python=$base/browser/bin/python
  "$browser_python" -c 'import playwright.sync_api' 2>/dev/null || "$browser_python" -m pip install --disable-pip-version-check playwright
fi
if [[ -z ${HARNESS_BROWSER:-} ]]; then
  for candidate in chromium chromium-browser google-chrome; do
    if command -v "$candidate" >/dev/null; then export HARNESS_BROWSER=$(command -v "$candidate"); break; fi
  done
fi
if [[ -z ${HARNESS_BROWSER:-} ]]; then
  "$browser_python" -m playwright install chromium --only-shell
fi
"$browser_python" scripts/harness/browser-check.py
printf '%s\n' "$(realpath -s "$browser_python")" > browser-python
printf '%s\n' "${HARNESS_BROWSER:-}" > browser-path
# Publish only a passing release. Keep previous releases and all task directories intact.
touch accepted
ln -s "$release" "$release/next"
mv -Tf "$release/next" "$base/current"
printf 'Activated web release %s\n' "${release##*/}"
