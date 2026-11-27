#!/bin/sh
# Baut standardmäßig eine einzelne ausführbare .pyz-Datei.
# Falls Nuitka vorhanden ist, zusätzlich eine native Binary.
set -eu
cd "$(dirname "$0")"

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
cp agent.py llm.py tools.py "$STAGE/"
python3 -m zipapp "$STAGE" -o termux-agent.pyz -p "/usr/bin/env python3" -m "agent:main"
chmod +x termux-agent.pyz
echo "Fertig: termux-agent.pyz"

if python3 -m nuitka --version >/dev/null 2>&1; then
    echo "Nuitka gefunden – baue native Binary ..."
    python3 -m nuitka --onefile --output-filename=termux-agent-native agent.py
else
    echo "Kein Nuitka gefunden. Für eine native Binary:"
    echo "  pkg install clang cmake make"
    echo "  python3 -m pip install nuitka"
    echo "  sh build.sh"
fi
