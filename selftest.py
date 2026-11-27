#!/usr/bin/env python3
"""Computer (Minimal CLI Agent Harness) – Offline-Selbsttest mit Mock-LLM."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent import build_tool_list, run_turn, select_mode
from llm import LLM
from tools import TOOL_SPECS, Toolkit


class MockHandler(BaseHTTPRequestHandler):
    calls = 0
    last_payload: dict[str, object] = {}

    def do_GET(self) -> None:
        body = b"hello from local server"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        type(self).last_payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls += 1
        if type(self).calls == 1:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "a.txt"}),
                        },
                    }
                ],
            }
        else:
            message = {"role": "assistant", "content": "Fertig: hallo welt"}
        body = json.dumps(
            {
                "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 44, "completion_tokens": 37},
                "timings": {
                    "cache_n": 44,
                    "predicted_n": 37,
                    "prompt_ms": 18362,
                    "predicted_ms": 3499,
                    "prompt_per_second": 2.4,
                    "predicted_per_second": 10.3,
                },
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class LoopHandler(BaseHTTPRequestHandler):
    """Gibt immer denselben Tool-Call zurück – testet die Wiederholungsschranke."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_loop",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": "a.txt"}),
                    },
                }
            ],
        }
        body = json.dumps({"choices": [{"message": message}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class ReasoningHandler(BaseHTTPRequestHandler):
    """Reasoning-Modell: content leer, Antwort nur in reasoning_content."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        body = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "reasoning_content": "Thinking Process: 2+2 ist 4",
                        }
                    }
                ]
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class SSEHandler(BaseHTTPRequestHandler):
    """Streamt Denken und Antwort in getrennten Deltas."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        chunks = [
            {"choices": [{"delta": {"role": "assistant", "content": None}, "index": 0}]},
            {"choices": [{"delta": {"reasoning_content": "Denke "}, "index": 0}]},
            {"choices": [{"delta": {"reasoning_content": "nach."}, "index": 0}]},
            {"choices": [{"delta": {"content": "Antwort"}, "index": 0}]},
            {
                "choices": [{"delta": {"content": "!"}, "index": 0}],
                "timings": {
                    "cache_n": 10, "prompt_n": 10, "prompt_ms": 100,
                    "predicted_n": 2, "predicted_ms": 200,
                },
            },
        ]
        body = "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *args: object) -> None:
        pass


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tools = Toolkit(tmp)
        assert "OK:" in tools.write_file("a.txt", "hallo welt\n")
        assert "hallo welt" in tools.read_file("a.txt")
        assert "OK:" in tools.edit_file("a.txt", "hallo", "servus")
        assert "servus welt" in tools.read_file("a.txt")
        assert "ERROR" in tools.edit_file("a.txt", "nicht da", "x")
        assert "a.txt" in tools.glob("*.txt")
        assert "1 Treffer" in tools.grep("servus", include="*.txt", literal=True)
        assert "exit=0" in tools.run_cmd("printf ok")
        assert "unbekannte Argumente" in tools.call("read_file", {"path": "a.txt", "content": "x"})
        print("Tools: OK")

        server = HTTPServer(("127.0.0.1", 0), MockHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            assert "hello from local server" in tools.webfetch(base + "/plain")
            llm = LLM(base + "/v1", "test-model")
            messages = [
                {"role": "system", "content": "test"},
                {"role": "user", "content": "lies a.txt"},
            ]
            assert select_mode("wer bist du und was kannst du tun?", {}) == "chat"
            assert select_mode("schreibe ein skript das dateien zählt", {}) == "lite"
            assert select_mode("irgendwas", {"mode": "full"}) == "full"
            assert build_tool_list("chat", {}) == []
            assert len(build_tool_list("lite", {})) < len(TOOL_SPECS)
            config = {"max_steps": 5, "temperature": 0.2, "max_tokens": 0, "stream": False}
            stats = io.StringIO()
            with contextlib.redirect_stderr(stats):
                code = run_turn(llm, tools, messages, config, TOOL_SPECS)
            assert code == 0
            assert MockHandler.last_payload.get("chat_template_kwargs") == {
                "enable_thinking": False
            }
            assert MockHandler.last_payload.get("think") is False
            assert "tok/s" in stats.getvalue(), stats.getvalue()
            assert "Summe:" in stats.getvalue(), stats.getvalue()
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            assert len(tool_msgs) == 1, messages
            assert "servus welt" in tool_msgs[0]["content"]
            assert messages[-1].get("content") == "Fertig: hallo welt"
            print("LLM-Schleife: OK")

            think_stats = io.StringIO()
            with contextlib.redirect_stderr(think_stats):
                run_turn(
                    llm, tools, [{"role": "user", "content": "test"}],
                    {"max_steps": 1, "temperature": 0.2, "max_tokens": 64,
                     "stream": False, "thinking": True}, [],
                )
            assert MockHandler.last_payload["max_tokens"] >= 2048
            assert MockHandler.last_payload["think"] is True
            print("Thinking-Limits: OK")
        finally:
            server.shutdown()
            server.server_close()

        loop_server = HTTPServer(("127.0.0.1", 0), LoopHandler)
        threading.Thread(target=loop_server.serve_forever, daemon=True).start()
        try:
            loop_llm = LLM(f"http://127.0.0.1:{loop_server.server_port}/v1", "test")
            loop_messages = [{"role": "user", "content": "test"}]
            loop_stats = io.StringIO()
            with contextlib.redirect_stderr(loop_stats):
                code = run_turn(
                    loop_llm, tools, loop_messages,
                    {"max_steps": 12, "temperature": 0.2, "max_tokens": 0, "stream": False},
                    TOOL_SPECS,
                )
            assert code == 1, code
            assert "blockiert" in loop_stats.getvalue(), loop_stats.getvalue()
            assert "Abbruch" in loop_stats.getvalue(), loop_stats.getvalue()
            print("Wiederholungsschranke: OK")
        finally:
            loop_server.shutdown()
            loop_server.server_close()

        reason_server = HTTPServer(("127.0.0.1", 0), ReasoningHandler)
        threading.Thread(target=reason_server.serve_forever, daemon=True).start()
        try:
            reason_llm = LLM(f"http://127.0.0.1:{reason_server.server_port}/v1", "test")
            reason_stats = io.StringIO()
            with contextlib.redirect_stderr(reason_stats):
                code = run_turn(
                    reason_llm, tools, [{"role": "user", "content": "2+2?"}],
                    {"max_steps": 3, "temperature": 0.2, "max_tokens": 0, "stream": False}, [],
                )
            assert code == 1, code
            assert "nur Denken" in reason_stats.getvalue(), reason_stats.getvalue()
            print("Reasoning-only-Erkennung: OK")
        finally:
            reason_server.shutdown()
            reason_server.server_close()

        sse_server = HTTPServer(("127.0.0.1", 0), SSEHandler)
        threading.Thread(target=sse_server.serve_forever, daemon=True).start()
        try:
            sse_llm = LLM(f"http://127.0.0.1:{sse_server.server_port}/v1", "test")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_turn(
                    sse_llm, tools, [{"role": "user", "content": "test"}],
                    {"max_steps": 3, "temperature": 0.2, "max_tokens": 0, "stream": True}, [],
                )
            assert code == 0, code
            assert "Antwort!" in out.getvalue(), out.getvalue()
            assert "[denken]" in err.getvalue(), err.getvalue()
            assert "Denke nach." in err.getvalue(), err.getvalue()
            assert "tok/s" in err.getvalue(), err.getvalue()
            print("SSE-Streaming (Denken + Antwort): OK")
        finally:
            sse_server.shutdown()
            sse_server.server_close()
    print("Alle Tests bestanden.")


if __name__ == "__main__":
    main()
