#!/bin/sh
cd "$(dirname "$0")" || exit 1
for interpreter in python3.12 python3.11 python3; do
    if command -v "$interpreter" >/dev/null 2>&1; then
        exec "$interpreter" start.py "$@"
    fi
done
echo '请先安装 Python 3.12。'
exit 1
