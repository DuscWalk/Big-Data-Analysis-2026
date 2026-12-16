#!/usr/bin/env bash
# Run on the experiment server, from an isolated checkout, as the application account.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
if [[ $(id -un) != movielens ]]; then
  echo '请在指定服务器使用 movielens 账户启动。' >&2
  exit 1
fi
: "${HARNESS_DEMO_ROOT:?请指定独立的云端演示目录}"
root=$(realpath -e "$HARNESS_DEMO_ROOT")
if [[ ! -w $root || ! -r $root/input/split.json || ! -r $root/input/profiles.npz || -e $root/comparison.json ]]; then
  echo '请选择独立的可写演示目录，并放入准备好的 input；不能使用正式实验结果目录。' >&2
  exit 1
fi
export PYTHONPATH=src HARNESS_DEMO_ROOT="$root" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python=${HARNESS_PYTHON:-.venv/bin/python}
"$python" -c 'from movielens_agent.harness.tools import load; from pathlib import Path; import sys; load(Path(sys.argv[1]))' "$root/input"
if [[ -z ${HARNESS_API_KEY:-} ]]; then
  read -rs -p '模型密钥（仅服务端）：' HARNESS_API_KEY
fi
if [[ -z ${HARNESS_RUN_CODE:-} ]]; then
  read -rs -p '演示授权码（至少 12 位，与模型密钥分开）：' HARNESS_RUN_CODE
fi
if [[ -z ${HARNESS_API_KEY//[[:space:]]/} || ${#HARNESS_RUN_CODE} -lt 12 || $HARNESS_RUN_CODE == "$HARNESS_API_KEY" ]]; then
  echo '请输入独立的演示授权码和有效模型密钥。' >&2
  exit 1
fi
export HARNESS_API_KEY HARNESS_RUN_CODE
exec "$python" -m movielens_agent serve --host 127.0.0.1 --port 8774 --env-file /dev/null --catalog "$root/demo.sqlite3"
