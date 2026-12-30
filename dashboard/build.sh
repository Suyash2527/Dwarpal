#!/bin/sh
# Build the dashboard and put it where the Python app serves it.
set -e
cd "$(dirname "$0")"
npx next build
mkdir -p ../dwarpal/web
python3 - <<'PY'
import pathlib, shutil
web = pathlib.Path("../dwarpal/web")
shutil.rmtree(web)
shutil.copytree("out", web)
shutil.copytree("../docs", web / "img", ignore=lambda d, names: [n for n in names if not n.endswith(".jpg")])
PY
