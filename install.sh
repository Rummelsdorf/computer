#!/bin/sh
# Computer (Minimal CLI Agent Harness) – Installation nach ~/.local/share/computer
# und den Befehl "computer" nach ~/.local/bin.
set -eu

SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DST="$HOME/.local/share/computer"
BIN="$HOME/.local/bin"
FILES="agent.py llm.py tools.py configure.py computer.py computer computer.cmd selftest.py README.md config.example.json"

echo "Installiere nach $DST"
mkdir -p "$DST" "$BIN"
for file in $FILES; do
    if [ -f "$SRC/$file" ]; then
        cp "$SRC/$file" "$DST/$file"
    fi
done
chmod +x "$DST/computer.py" "$DST/configure.py"
cp "$SRC/computer" "$BIN/computer"
chmod +x "$BIN/computer"
if [ -f "$SRC/computer.cmd" ]; then
    cp "$SRC/computer.cmd" "$BIN/computer.cmd"
fi

# ~/.local/bin dauerhaft in PATH aufnehmen (mit Backup).
MARKER='export PATH="$HOME/.local/bin:$PATH"'
case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
        RCS=""
        for rc in "$HOME/.bashrc" "$HOME/.profile"; do
            [ -f "$rc" ] && RCS="$RCS $rc"
        done
        if [ -z "$RCS" ]; then
            : > "$HOME/.profile"
            RCS="$HOME/.profile"
        fi
        for rc in $RCS; do
            if ! grep -Fq "$MARKER" "$rc" 2>/dev/null; then
                cp "$rc" "$rc.bak"
                printf '\n# Computer (Minimal CLI Agent Harness)\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$rc"
                echo "PATH-Eintrag ergänzt in $rc (Backup: $rc.bak)"
            fi
        done
        ;;
esac

# Server/Modell interaktiv auswählen oder noninteraktiv übergeben.
python3 "$DST/configure.py" "$@"

echo
echo "Fertig. Aufruf in neuen Shells:"
echo "  computer ich brauche ein skript das ..."
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "In dieser Shell noch: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
