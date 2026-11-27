#!/usr/bin/env python3
"""Computer (Minimal CLI Agent Harness) – Wrapper-Befehl.

computer <Satz> -> agent.py --base-url ... --model ... -p "<Satz>".

Der komplette Text nach `computer` wird als einziges Prompt-Argument an
den Harness übergeben. Alle weiteren Flags kommen aus der Config.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "computer" / "config.json"
AGENT = Path.home() / ".local" / "share" / "computer" / "agent.py"

FLAG_MAP = (
    ("api_key", "--api-key"),
    ("workdir", "--workdir"),
    ("max_steps", "--max-steps"),
    ("timeout", "--timeout"),
    ("cmd_timeout", "--cmd-timeout"),
    ("max_output", "--max-output"),
    ("web_timeout", "--web-timeout"),
    ("temperature", "--temperature"),
    ("max_tokens", "--max-tokens"),
    ("thinking", "--thinking"),
    ("stream", "--stream"),
    ("think_min_tokens", "--think-min-tokens"),
    ("think_timeout", "--think-timeout"),
    ("mode", "--mode"),
    ("shell", "--shell"),
)


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def die(message: str) -> None:
    print(f"computer: {message}", file=sys.stderr)
    raise SystemExit(1)


def models_url(base: str) -> str:
    url = base.rstrip("/")
    if url.endswith("/chat/completions"):
        return url[: -len("/chat/completions")] + "/models"
    if url.endswith("/v1"):
        return url + "/models"
    return url + "/v1/models"


def run() -> int:
    prompt = " ".join(sys.argv[1:]).strip()
    if not prompt:
        die(
            "Aufruf: computer <deine Anfrage>\n"
            "Beispiel: computer schreibe ein Skript, das alle .txt-Dateien zählt"
        )
    if not CONFIG_PATH.is_file():
        die(f"Keine Konfiguration: {CONFIG_PATH}\nBitte install.sh erneut ausführen.")
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        die(f"Konfiguration {CONFIG_PATH} nicht lesbar: {exc}")

    # COMPUTER_MODE erlaubt einen temporären Modus-Wechsel ohne die Config zu ändern.
    if os.environ.get("COMPUTER_MODE"):
        config["mode"] = os.environ["COMPUTER_MODE"]

    base = str(config.get("base_url") or "").rstrip("/")
    model = str(config.get("model") or "")
    if not base or not model:
        die(f"base_url oder model fehlt in {CONFIG_PATH} – install.sh erneut ausführen.")
    if not AGENT.is_file():
        die(f"Harness fehlt: {AGENT} – install.sh erneut ausführen.")

    # Kurze Erreichbarkeitsprüfung, damit ein down-Server verständlich gemeldet wird.
    try:
        with urllib.request.urlopen(models_url(base), timeout=3) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        ids = [m.get("id") for m in data.get("data", [])] if isinstance(data, dict) else []
        if ids and model not in ids:
            print(
                f"computer: Hinweis: '{model}' steht nicht in /v1/models – "
                "Anfrage wird trotzdem gesendet.",
                file=sys.stderr,
            )
    except Exception as exc:
        die(
            f"LLM-Server {base} nicht erreichbar ({exc}).\n"
            "Starte den Server (z. B. deinen llama.cpp-Router oder `ollama serve`) "
            "und versuche es erneut."
        )

    command = [sys.executable, str(AGENT), "--base-url", base, "--model", model]
    for key, flag in FLAG_MAP:
        value = config.get(key)
        if value not in (None, ""):
            if isinstance(value, bool):
                value = "true" if value else "false"
            command.extend([flag, str(value)])
    command.extend(["-p", prompt])
    return subprocess.call(command)


def main() -> None:
    started = time.monotonic()
    print(f"[{stamp()}] computer gestartet", file=sys.stderr)
    code = 1
    try:
        code = run()
    finally:
        print(
            f"[{stamp()}] computer beendet "
            f"(Dauer {time.monotonic() - started:.1f}s, exit={code})",
            file=sys.stderr,
        )
    raise SystemExit(code)


if __name__ == "__main__":
    main()
