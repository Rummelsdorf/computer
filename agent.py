#!/usr/bin/env python3
"""Computer (Minimal CLI Agent Harness) – minimaler Agenten-Harness für Termux/Android.

Läuft gegen jede OpenAI-kompatible /v1/chat/completions-URL.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from llm import LLM, LLMError
from tools import Toolkit, tool_specs

DEFAULTS: dict[str, Any] = {
    "base_url": "http://127.0.0.1:8080/v1",
    "model": "",
    "api_key": "",
    "workdir": ".",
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

LITE_TOOLS = ["read_file", "write_file", "edit_file", "run_cmd", "glob", "grep"]
TOOL_WORDS = (
    "datei", "file", "skript", "script", "schreib", "erstell", "änder", "aendere",
    "edit", "lösche", "loesche", "ordner", "verzeichnis", "befehl", "führe",
    "fuehre", "install", "test", "suche", "finde", "grep", "liste", "zeige",
    "mach", "bau", "code", ".py", ".sh", ".txt", "config", "log",
)


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _default_config_path() -> str:
    """config.json neben der Quelldatei oder neben der .pyz finden."""
    candidates = [
        Path(__file__).with_name("config.json"),
        Path(sys.argv[0]).resolve().with_name("config.json"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


def load_config(path: str) -> dict[str, Any]:
    config = dict(DEFAULTS)
    config_path = Path(path).expanduser()
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("JSON-Objekt erwartet")
            config.update({k: v for k, v in loaded.items() if k in config})
        except (OSError, ValueError) as exc:
            print(f"Warnung: Konfig {config_path} nicht gelesen: {exc}", file=sys.stderr)
    for key, env in (
        ("base_url", "LLM_BASE_URL"),
        ("model", "LLM_MODEL"),
        ("api_key", "LLM_API_KEY"),
    ):
        if os.environ.get(env):
            config[key] = os.environ[env]
    return config


def _environment(shell: str = "") -> tuple[str, str]:
    if platform.system() == "Windows":
        return (
            "Windows",
            f"Nutze Windows-Befehle (Shell: {shell or 'cmd.exe'}), z. B. dir, type. "
            "Pfade dürfen \\ oder / verwenden.",
        )
    hint = "Nutze Unix/Shell-Befehle (ls, cat, grep ...)."
    if Path("/data/data/com.termux").exists():
        return "Termux (Android)", hint
    return platform.system() or "Linux", hint


def select_mode(prompt: str, config: dict[str, Any]) -> str:
    """auto: kurze Fragen ohne Tool-Bedarf -> chat, sonst kompakte Tools."""
    mode = str(config.get("mode") or "auto").lower()
    if mode in ("full", "lite", "chat"):
        return mode
    text = prompt.lower()
    if len(text) > 160 or any(word in text for word in TOOL_WORDS):
        return "lite"
    return "chat"


def system_prompt(workdir: str, shell: str = "", mode: str = "full") -> str:
    environment, hint = _environment(shell)
    workdir = Path(workdir).expanduser().resolve()
    if mode == "chat":
        return (
            f"Du bist ein hilfreicher Assistent in {environment}. "
            "Antworte auf Deutsch, kurz und direkt."
        )
    if mode == "lite":
        return (
            f"Du bist ein Coding-Agent in {environment}. Arbeitsverzeichnis: {workdir}. "
            f"{hint} Antworte auf Deutsch, knapp. "
            "Zum Lesen: read_file(path). Zum Schreiben: write_file(path, content). "
            "Zum Ändern: edit_file(path, old_string, new_string). "
            "Zum Ausführen: run_cmd(command). Rufe jedes Tool höchstens einmal pro Aufgabe auf."
        )
    return f"""Du bist ein kompakter Coding-Agent in {environment}.
Arbeitsverzeichnis: {workdir}
Shell-Hinweis: {hint}

Regeln:
- Nutze die verfügbaren Tools aktiv, statt Dateiinhalte oder Kommandoausgaben zu erfinden.
- Lies eine Datei mit read_file, bevor du sie mit edit_file oder write_file veränderst.
- Halte Änderungen minimal und sage kurz, was du tust.
- Wenn ein Tool einen Fehler meldet: Meldung lesen, Ansatz anpassen, erneut versuchen.
- websearch nutzt Wikipedia; für eine konkrete Seite danach webfetch aufrufen.
- Antworte auf Deutsch, knapp und ohne unnötiges Blabla."""


def build_tool_list(mode: str, config: dict[str, Any]) -> list[dict[str, Any]]:
    if mode == "chat":
        return []
    names = config.get("tools") or None
    if mode == "lite":
        return tool_specs(list(names) if names else LITE_TOOLS, compact=True)
    return tool_specs(list(names) if names else None, compact=False)


def _number(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _rate(tokens: int, milliseconds: float) -> str:
    if tokens <= 0 or milliseconds <= 0:
        return "–"
    return f"{tokens / milliseconds * 1000:.1f} tok/s"


def run_turn(
    llm: LLM,
    tools: Toolkit,
    messages: list[dict[str, Any]],
    config: dict[str, Any],
    tool_list: list[dict[str, Any]],
    started: float | None = None,
) -> int:
    started = started if started is not None else time.monotonic()
    max_steps = _number(config.get("max_steps"), 20)
    max_tokens = _number(config.get("max_tokens"), 0)
    if config.get("thinking"):
        max_tokens = max(max_tokens, _number(config.get("think_min_tokens"), 2048))
    totals = {"calls": 0, "prompt": 0, "completion": 0}
    code = 0
    repeats: dict[str, int] = {}
    streamed = False
    reason_started = False
    content_started = False

    def emit(kind: str, text: str) -> None:
        """Reasoning live auf stderr, Antwort live auf stdout."""
        nonlocal streamed, reason_started, content_started
        if kind == "reasoning":
            if not reason_started:
                print("\n[denken] ", end="", file=sys.stderr, flush=True)
                reason_started = True
            print(text, end="", file=sys.stderr, flush=True)
        else:
            if reason_started and not content_started:
                print(file=sys.stderr, flush=True)
            print(text, end="", flush=True)
            streamed = True
            content_started = True

    try:
        for step in range(1, max_steps + 1):
            streamed = False
            reason_started = False
            content_started = False
            stream = bool(config.get("stream", True))
            try:
                response = llm.chat(
                    messages,
                    tools=tool_list or None,
                    temperature=float(config.get("temperature", 0.2)),
                    max_tokens=max_tokens,
                    thinking=bool(config.get("thinking", False)),
                    stream=stream,
                    on_delta=emit if stream else None,
                )
            except LLMError as exc:
                print(f"\nLLM-Fehler: {exc}", file=sys.stderr)
                code = 1
                return code

            if reason_started and not content_started:
                print(file=sys.stderr, flush=True)
            if streamed:
                print(flush=True)

            totals["calls"] += 1
            usage = response.get("usage") or {}
            timings = response.get("timings") or {}
            prompt_tokens = _number(usage.get("prompt_tokens"), _number(timings.get("cache_n")))
            completion_tokens = _number(
                usage.get("completion_tokens"), _number(timings.get("predicted_n"))
            )
            prompt_ms = float(timings.get("prompt_ms") or 0)
            completion_ms = float(timings.get("predicted_ms") or 0)
            totals["prompt"] += prompt_tokens
            totals["completion"] += completion_tokens
            print(
                f"[{stamp()}] LLM {totals['calls']}: "
                f"Prompt {prompt_tokens} tok ({_rate(prompt_tokens, prompt_ms)}, "
                f"{prompt_ms / 1000:.1f}s) | Output {completion_tokens} tok "
                f"({_rate(completion_tokens, completion_ms)}, {completion_ms / 1000:.1f}s)",
                file=sys.stderr,
            )

            message = response["message"]
            messages.append(message)
            calls = message.get("tool_calls") or []
            if not calls:
                content = message.get("content") or ""
                if not content.strip():
                    reasoning = response.get("reasoning") or ""
                    if reasoning:
                        preview = " ".join(reasoning.split())[:200]
                        print(f"\n[nur Denken, keine Antwort] {preview}...", file=sys.stderr)
                        print(
                            "Hinweis: thinking=false setzen oder max_tokens erhöhen.",
                            file=sys.stderr,
                        )
                        code = 1
                    print("\n(keine Antwort)")
                elif streamed:
                    pass  # Newline wurde direkt nach dem Stream gedruckt
                else:
                    print("\n" + content)
                return code

            for call in calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                raw = function.get("arguments", "{}")
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                except json.JSONDecodeError:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                preview = json.dumps(args, ensure_ascii=False)
                if len(preview) > 300:
                    preview = preview[:300] + "..."

                # Kleine Modelle neigen dazu, denselben Call endlos zu wiederholen.
                signature = name + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False)
                count = repeats.get(signature, 0) + 1
                repeats[signature] = count
                if count >= 2:
                    print(f"  [{step}] {name} wiederholt (#{count}) – blockiert", file=sys.stderr)
                    result = (
                        "ERROR: identischer Tool-Aufruf wiederholt. "
                        "Ändere den Ansatz oder antworte jetzt ohne Tool."
                    )
                    if count >= 4:
                        print("Abbruch: wiederholter Tool-Aufruf.", file=sys.stderr)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.get("id", "call_unknown"),
                                "content": result,
                            }
                        )
                        code = 1
                        return code
                else:
                    print(f"  [{step}] {name}({preview})", file=sys.stderr)
                    result = tools.call(name, args)
                    print(f"       → {len(result)} Zeichen", file=sys.stderr)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", "call_unknown"),
                        "content": result,
                    }
                )
        print(f"\n(max_steps={max_steps} erreicht)", file=sys.stderr)
        code = 1
        return code
    finally:
        print(
            f"[{stamp()}] Summe: {totals['calls']} Call(s) | "
            f"Prompt {totals['prompt']} tok | Output {totals['completion']} tok | "
            f"Dauer {time.monotonic() - started:.1f}s",
            file=sys.stderr,
        )


def main() -> None:
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        help="Pfad zur config.json (Standard: neben agent.py bzw. der .pyz)",
    )
    parser.add_argument("--base-url", help="OpenAI-kompatible Basis-URL")
    parser.add_argument("--model", help="Modellname")
    parser.add_argument("--api-key", help="Optionaler API-Key")
    parser.add_argument("--workdir", help="Arbeitsverzeichnis für Tools")
    parser.add_argument("-p", "--prompt", help="Einmalige Anfrage statt REPL")
    parser.add_argument("--max-steps", type=int, help="Max. Tool-Runden pro Anfrage")
    parser.add_argument("--timeout", type=int, help="LLM-Timeout in Sekunden")
    parser.add_argument("--cmd-timeout", type=int, help="Shell-Timeout in Sekunden")
    parser.add_argument("--max-output", type=int, help="Max. Zeichen pro Tool-Ausgabe")
    parser.add_argument("--web-timeout", type=int, help="Netzwerk-Timeout in Sekunden")
    parser.add_argument("--temperature", type=float, help="Sampling-Temperatur")
    parser.add_argument("--max-tokens", type=int, help="Max. Output-Tokens pro Antwort")
    parser.add_argument(
        "--thinking", choices=["true", "false"], help="Reasoning-Modell: Denken an/aus"
    )
    parser.add_argument(
        "--stream", choices=["true", "false"], help="Antwort/Denken live ausgeben"
    )
    parser.add_argument("--think-min-tokens", type=int, help="Mindest-Tokens wenn thinking an")
    parser.add_argument("--think-timeout", type=int, help="Mindest-Timeout wenn thinking an")
    parser.add_argument(
        "--mode", choices=["auto", "full", "lite", "chat"], help="Prompt-/Tool-Modus"
    )
    parser.add_argument(
        "--shell",
        help="Shell für run_cmd: powershell, cmd oder Pfad (Default: Systemshell)",
    )
    args = parser.parse_args()

    config = load_config(args.config or _default_config_path())
    for key in (
        "base_url",
        "model",
        "api_key",
        "workdir",
        "max_steps",
        "timeout",
        "cmd_timeout",
        "max_output",
        "web_timeout",
        "temperature",
        "max_tokens",
        "think_min_tokens",
        "think_timeout",
        "mode",
        "shell",
    ):
        value = getattr(args, key)
        if value is not None:
            config[key] = value
    if args.thinking is not None:
        config["thinking"] = args.thinking == "true"
    if args.stream is not None:
        config["stream"] = args.stream == "true"
    if not config["model"]:
        parser.error("Kein Modell gesetzt: --model, config.json oder LLM_MODEL verwenden")

    llm = LLM(config["base_url"], config["model"], config["api_key"], config["timeout"])
    tools = Toolkit(
        config["workdir"],
        config["cmd_timeout"],
        config["max_output"],
        config["web_timeout"],
        config["shell"] or None,
    )
    print(
        f"[{stamp()}] Computer gestartet | {llm.endpoint} | Modell: {config['model']} "
        f"| cwd: {tools.workdir} | modus: {config['mode']}",
        file=sys.stderr,
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": ""}]

    def prepare(prompt: str) -> list[dict[str, Any]]:
        mode = select_mode(prompt, config)
        messages[0]["content"] = system_prompt(str(tools.workdir), config["shell"], mode)
        tool_list = build_tool_list(mode, config)
        thinking = bool(config.get("thinking"))
        llm.timeout = (
            max(
                _number(config.get("timeout"), 600),
                _number(config.get("think_timeout"), 1800),
            )
            if thinking
            else _number(config.get("timeout"), 600)
        )
        limit = _number(config.get("max_tokens"), 0)
        if thinking:
            limit = max(limit, _number(config.get("think_min_tokens"), 2048))
        print(
            f"[{stamp()}] Modus: {mode} | Tools: {len(tool_list)} | "
            f"max_tokens: {limit} | timeout: {llm.timeout}s | thinking: {thinking}",
            file=sys.stderr,
        )
        return tool_list

    if args.prompt:
        tool_list = prepare(args.prompt)
        messages.append({"role": "user", "content": args.prompt})
        code = run_turn(llm, tools, messages, config, tool_list, started)
        raise SystemExit(code)

    print("Bereit. Eingabe = Nachricht, 'quit'/'exit' = Ende.", file=sys.stderr)
    while True:
        try:
            line = input("\ndu> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        line = line.strip()
        if line.lower() in {"quit", "exit", ":q"}:
            break
        if not line:
            continue
        turn_started = time.monotonic()
        tool_list = prepare(line)
        messages.append({"role": "user", "content": line})
        run_turn(llm, tools, messages, config, tool_list, turn_started)


if __name__ == "__main__":
    main()
