#!/usr/bin/env python3
"""Computer (Minimal CLI Agent Harness) – LLM-Server und Modell konfigurieren."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

CANDIDATES = [
    "http://127.0.0.1:8080/v1",   # llama.cpp Standard
    "http://127.0.0.1:9931/v1",   # llama.cpp Router
    "http://127.0.0.1:11434/v1",  # Ollama
    "http://127.0.0.1:1234/v1",   # LM Studio
    "http://127.0.0.1:5000/v1",   # text-generation-webui
    "http://127.0.0.1:8000/v1",   # vLLM
]
CONFIG_PATH = Path.home() / ".config" / "computer" / "config.json"
HARNESS_CONFIG = Path.home() / ".local" / "share" / "computer" / "config.json"
PREFERRED = ("functioncall", "tool", "agent", "qwen3.5")

DEFAULTS: dict[str, Any] = {
    "base_url": "",
    "model": "",
    "api_key": "",
    "workdir": str(Path.home()),
    "max_steps": 20,
    "timeout": 600,
    "cmd_timeout": 60,
    "max_output": 20000,
    "web_timeout": 20,
    "temperature": 0.2,
    "shell": "",
    "mode": "auto",
    "max_tokens": 512,
    "thinking": False,
    "stream": True,
    "think_min_tokens": 2048,
    "think_timeout": 1800,
}


def probe(base: str, timeout: float = 1.5) -> list[str] | None:
    """Gibt die Modell-IDs zurück oder None, wenn der Endpoint nicht antwortet."""
    url = base.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        return None
    return [
        str(item.get("id"))
        for item in data["data"]
        if isinstance(item, dict) and item.get("id")
    ]


def _ask_url() -> str | None:
    try:
        return input("Base-URL (z. B. http://127.0.0.1:8080/v1): ").strip().rstrip("/") or None
    except EOFError:
        raise SystemExit(1)


def _use_url(url: str) -> tuple[str, list[str]] | None:
    if not url.startswith(("http://", "https://")):
        print("Bitte eine http(s)-URL angeben.")
        return None
    models = probe(url, timeout=3.0)
    if models is None:
        print("Keine /v1/models-Antwort. Trotzdem verwenden? [j/N] ", end="")
        try:
            accept = input().strip().lower() == "j"
        except EOFError:
            accept = False
        if not accept:
            return None
        models = []
    return url, models


def pick_endpoint() -> tuple[str, list[str]]:
    found: list[tuple[str, list[str]]] = []
    unreachable: list[str] = []
    print("Suche lokale LLM-Server ...")
    for base in CANDIDATES:
        models = probe(base)
        if models is None:
            unreachable.append(base)
        else:
            found.append((base, models))

    print("\nGefundene Server:")
    if not found:
        print("  (keine)")
    for number, (base, models) in enumerate(found, 1):
        print(f"  [{number}] {base} — {len(models)} Modell(e)")
    if unreachable:
        ports = ", ".join(base.rsplit("/", 3)[2] for base in unreachable)
        print(f"Nicht erreichbar: {ports}")
    print("Eingabe: Nummer, vollständige URL, 'm' = eigene URL, 'q' = Abbruch")

    while True:
        try:
            choice = input("Auswahl: ").strip().lower()
        except EOFError:
            print("\nKeine Eingabe möglich – bitte --base-url und --model nutzen.", file=sys.stderr)
            raise SystemExit(1)
        if not choice:
            continue
        if choice == "q":
            raise SystemExit(1)
        if choice == "m":
            url = _ask_url()
            if url is not None:
                result = _use_url(url)
                if result is not None:
                    return result
            continue
        if choice.startswith(("http://", "https://")):
            result = _use_url(choice.rstrip("/"))
            if result is not None:
                return result
            continue
        if choice.isdigit():
            number = int(choice)
            if 1 <= number <= len(found):
                return found[number - 1]
            print(
                f"Ungültig: nur {len(found)} erreichbare Server "
                f"({', '.join(str(i) for i in range(1, len(found) + 1)) or 'keine'}). "
                "Du kannst auch die URL direkt eingeben."
            )
            continue
        print("Ungültige Eingabe – Nummer, URL oder 'm'.")


def pick_model(base: str, models: list[str]) -> str:
    if not models:
        try:
            name = input("Modellname manuell eingeben: ").strip()
        except EOFError:
            raise SystemExit(1)
        return name

    recommended = [m for m in models if any(k in m.lower() for k in PREFERRED)]
    default = recommended[0] if recommended else models[0]
    print(f"\nModelle auf {base}:")
    for number, model in enumerate(models, 1):
        marker = "  <- empfohlen (Tool-Calling)" if model == default else ""
        print(f"  [{number}] {model}{marker}")
    try:
        answer = input(
            f"Modell wählen (Nummer oder Name, Enter = {default}): "
        ).strip()
    except EOFError:
        return default
    if not answer:
        return default
    if answer.isdigit() and 1 <= int(answer) <= len(models):
        return models[int(answer) - 1]
    return answer


def write_config(config: dict[str, Any]) -> None:
    text = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(text, encoding="utf-8")
    extra = ""
    if HARNESS_CONFIG.parent.is_dir():
        HARNESS_CONFIG.write_text(text, encoding="utf-8")
        extra = f"\nHarness-Config: {HARNESS_CONFIG}"
    print(f"Konfiguration geschrieben: {CONFIG_PATH}{extra}")
    print(f"  base_url = {config['base_url']}")
    print(f"  model    = {config['model']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", help="Base-URL überspringt die Endpoint-Abfrage")
    parser.add_argument("--model", help="Modellname überspringt die Modellauswahl")
    parser.add_argument("--workdir", default=str(Path.home()), help="Arbeitsverzeichnis")
    parser.add_argument(
        "--mode", choices=["auto", "full", "lite", "chat"], default="auto",
        help="Prompt-Modus (auto = kurze Fragen ohne Tools)",
    )
    parser.add_argument("--max-tokens", type=int, default=512, help="Max. Output-Tokens")
    parser.add_argument(
        "--thinking", choices=["true", "false"], default="false",
        help="Reasoning-Modell: Denken an/aus",
    )
    parser.add_argument(
        "--stream", choices=["true", "false"], default="true",
        help="Antwort/Denken live ausgeben",
    )
    parser.add_argument("--think-min-tokens", type=int, default=2048,
                        help="Mindest-Tokens wenn thinking an")
    parser.add_argument("--think-timeout", type=int, default=1800,
                        help="Mindest-Timeout wenn thinking an")
    parser.add_argument(
        "--yes", action="store_true", help="nicht interaktiv (braucht --base-url und --model)"
    )
    args = parser.parse_args()

    config = dict(DEFAULTS)
    config["workdir"] = args.workdir
    config["mode"] = args.mode
    config["max_tokens"] = args.max_tokens
    config["thinking"] = args.thinking == "true"
    config["stream"] = args.stream == "true"
    config["think_min_tokens"] = args.think_min_tokens
    config["think_timeout"] = args.think_timeout
    if args.base_url and args.model:
        config["base_url"] = args.base_url.rstrip("/")
        config["model"] = args.model
    elif args.yes:
        parser.error("--yes erfordert --base-url und --model")
    else:
        base, models = pick_endpoint()
        config["base_url"] = base.rstrip("/")
        config["model"] = pick_model(base, models)
        print()

    import re

    size = re.search(r"(\d+(?:\.\d+)?)\s*b\b", config["model"].lower())
    if size and float(size.group(1)) <= 3:
        print(
            "Hinweis: kleines Modell erkannt – Modus 'auto' (kurze Fragen ohne Tools) "
            "und max_tokens=512 sind aktiv. Bei Kaltstart bis 600 s Geduld."
        )
    if any(k in config["model"].lower() for k in ("qwen3", "reasoning", "r1")):
        print(
            "Hinweis: Reasoning-Modell erkannt – thinking=false ist aktiv. "
            "Sonst frisst das Denken das komplette max_tokens-Budget."
        )
    write_config(config)
    print("\nBeispiel: computer ich brauche ein skript das ...")


if __name__ == "__main__":
    main()
