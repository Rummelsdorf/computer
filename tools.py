"""Computer (Minimal CLI Agent Harness) – Werkzeuge des Harness.

Jede Methode gibt einen String zurück und kann damit direkt als `tool`-Nachricht
an eine OpenAI-kompatible API gesendet werden.
"""

from __future__ import annotations

import json
import locale
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


def _str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return value if isinstance(value, str) else str(value)


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [gekürzt, {len(text) - limit} Zeichen entfernt]"


def _decode_output(data: bytes) -> str:
    """cmd.exe/PowerShell liefern je nach Version UTF-16, UTF-8 oder Locale-Codepage."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    for encoding in ("utf-8", locale.getpreferredencoding(False), "cp850"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


class _TextExtractor(HTMLParser):
    """Sehr einfacher HTML-zu-Text-Wandler, ohne externe Abhängigkeiten."""

    SKIP = {"script", "style", "noscript", "svg"}
    BREAKS = {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr", "section"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag in self.BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.parts.append(data)


class Toolkit:
    def __init__(
        self,
        workdir: str = ".",
        cmd_timeout: int = 60,
        max_output: int = 20000,
        web_timeout: int = 20,
        shell: str | None = None,
    ) -> None:
        self.workdir = Path(workdir).expanduser().resolve()
        self.cmd_timeout = cmd_timeout
        self.max_output = max_output
        self.web_timeout = web_timeout
        self.shell = shell

    def _resolve(self, path: str) -> Path:
        target = Path(_str(path, ".")).expanduser()
        return (target if target.is_absolute() else self.workdir / target).resolve()

    def _rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.workdir))
        except ValueError:
            return str(path)

    # ---------- Dateien ----------

    def read_file(self, path: str, offset: int = 0, limit: int = 2000) -> str:
        target = self._resolve(path)
        if not target.is_file():
            return f"ERROR: keine Datei: {target}"
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            return f"ERROR: {exc}"
        start = max(0, _int(offset, 0))
        count = min(_int(limit, 2000), 20000)
        chunk = lines[start : start + count]
        header = f"{self._rel(target)}  Zeilen {start + 1}-{start + len(chunk)} von {len(lines)}"
        return header + "\n" + _truncate("\n".join(chunk), self.max_output)

    def write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        data = _str(content)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(data, encoding="utf-8")
        except OSError as exc:
            return f"ERROR: {exc}"
        return f"OK: {len(data)} Zeichen nach {self._rel(target)} geschrieben"

    def edit_file(
        self,
        path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> str:
        target = self._resolve(path)
        try:
            text = target.read_text(encoding="utf-8")
        except OSError as exc:
            return f"ERROR: {exc}"
        old, new = _str(old_string), _str(new_string)
        if not old:
            return "ERROR: old_string darf nicht leer sein"
        hits = text.count(old)
        if hits == 0:
            return f"ERROR: old_string nicht gefunden in {self._rel(target)}"
        if hits > 1 and not replace_all:
            return (
                f"ERROR: old_string kommt {hits}x vor – mehr Kontext angeben "
                "oder replace_all=true setzen"
            )
        updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        try:
            target.write_text(updated, encoding="utf-8")
        except OSError as exc:
            return f"ERROR: {exc}"
        return f"OK: {hits} Stelle(n) in {self._rel(target)} ersetzt"

    # ---------- Shell / Suche ----------

    def run_cmd(self, command: str, timeout: int | None = None) -> str:
        command = _str(command)
        if not command.strip():
            return "ERROR: leerer Befehl"
        limit = min(_int(timeout, 0) or self.cmd_timeout, self.cmd_timeout)
        argv: list[str] | None = None
        if self.shell == "powershell":
            argv = ["powershell.exe", "-NoProfile", "-Command", command]
        elif self.shell == "cmd":
            argv = ["cmd.exe", "/c", command]
        elif self.shell:
            argv = [self.shell, "-c", command]
        try:
            if argv is None:
                proc = subprocess.run(
                    command,
                    shell=True,
                    cwd=str(self.workdir),
                    capture_output=True,
                    timeout=limit,
                )
            else:
                proc = subprocess.run(
                    argv,
                    cwd=str(self.workdir),
                    capture_output=True,
                    timeout=limit,
                )
        except subprocess.TimeoutExpired:
            return f"ERROR: Timeout nach {limit}s: {command}"
        except OSError as exc:
            return f"ERROR: {exc}"
        stdout = _truncate(_decode_output(proc.stdout), self.max_output // 2)
        stderr = _truncate(_decode_output(proc.stderr), self.max_output // 2)
        return f"exit={proc.returncode}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"

    def glob(self, pattern: str, path: str = ".") -> str:
        base = self._resolve(path)
        if not base.is_dir():
            return f"ERROR: kein Verzeichnis: {base}"
        try:
            hits = sorted(p for p in base.glob(_str(pattern, "*")) if p.is_file())
        except ValueError as exc:
            return f"ERROR: {exc}"
        lines = [self._rel(p) for p in hits[:200]]
        return _truncate("\n".join(lines) or "(keine Treffer)", self.max_output)

    def grep(
        self,
        pattern: str,
        path: str = ".",
        include: str | None = None,
        literal: bool = False,
        case_sensitive: bool = False,
        limit: int = 100,
    ) -> str:
        pattern = _str(pattern)
        if not pattern:
            return "ERROR: leeres Suchmuster"
        regex = re.compile(
            re.escape(pattern) if literal else pattern,
            0 if case_sensitive else re.IGNORECASE,
        )
        base = self._resolve(path)
        ignored = {".git", "node_modules", "__pycache__", ".venv"}
        if base.is_file():
            files = [base]
        elif base.is_dir():
            files = [
                p
                for p in base.rglob(_str(include, "*") or "*")
                if p.is_file() and not ignored.intersection(p.parts)
            ]
        else:
            return f"ERROR: Pfad existiert nicht: {base}"

        cap = max(1, min(_int(limit, 100), 1000))
        matches: list[str] = []
        total = 0
        for file in files:
            try:
                if file.stat().st_size > 2_000_000:
                    continue
                text = file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "\x00" in text[:4096]:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    total += 1
                    if len(matches) < cap:
                        matches.append(
                            f"{self._rel(file)}:{number}: {_truncate(line.strip(), 300)}"
                        )
        header = f"{total} Treffer" + (f" (zeige {cap})" if total > cap else "")
        return header + "\n" + _truncate("\n".join(matches), self.max_output)

    # ---------- Netzwerk ----------

    def webfetch(self, url: str) -> str:
        url = _str(url).strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return "ERROR: nur http(s)-URLs erlaubt"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; computer/1.0)",
                "Accept": "text/html,text/plain,application/json,*/*",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.web_timeout) as response:
                raw = response.read(1_000_000)
                content_type = response.headers.get("Content-Type", "")
                charset = response.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as exc:
            return f"ERROR: HTTP {exc.code} bei {url}"
        except Exception as exc:
            return f"ERROR: {exc}"

        text = raw.decode(charset, "replace")
        if "html" in content_type.lower():
            parser = _TextExtractor()
            parser.feed(text)
            text = "".join(parser.parts)
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
        return f"URL: {url}\n\n" + _truncate(text.strip(), self.max_output)

    def websearch(self, query: str, limit: int = 5) -> str:
        query = _str(query).strip()
        if not query:
            return "ERROR: leere Suchanfrage"
        cap = max(1, min(_int(limit, 5), 20))
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "format": "json",
                "srlimit": cap,
                "srprop": "snippet",
            }
        )
        url = "https://en.wikipedia.org/w/api.php?" + params
        request = urllib.request.Request(
            url, headers={"User-Agent": "computer/1.0 (Wikipedia-Suche)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.web_timeout) as response:
                data = json.loads(response.read().decode("utf-8", "replace"))
        except Exception as exc:
            return f"ERROR: Wikipedia-Suche fehlgeschlagen: {exc}"

        results = (data.get("query") or {}).get("search") or []
        if not results:
            return f"Keine Wikipedia-Treffer für: {query}"
        lines = []
        for item in results:
            title = item.get("title", "")
            page_url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
                title.replace(" ", "_")
            )
            snippet = re.sub(r"<[^>]+>", "", item.get("snippet", ""))
            lines.append(f"- {title}\n  {page_url}\n  {snippet}")
        return f"Wikipedia-Suche: {query}\n" + _truncate(
            "\n".join(lines), self.max_output
        )

    # ---------- Dispatch ----------

    def call(self, name: str, args: Any) -> str:
        method = getattr(self, name, None)
        if name.startswith("_") or not callable(method):
            return f"ERROR: unbekanntes Tool: {name}"
        if not isinstance(args, dict):
            return "ERROR: Tool-Argumente müssen ein JSON-Objekt sein"
        allowed = _ARG_NAMES.get(name, set())
        unknown = sorted(set(args) - allowed)
        if unknown:
            return (
                f"ERROR: unbekannte Argumente für {name}: {', '.join(unknown)}. "
                f"Erlaubt: {', '.join(sorted(allowed))}"
            )
        return method(**{key: value for key, value in args.items() if key in allowed})


def _fn(
    name: str,
    description: str,
    properties: dict[str, dict[str, Any]],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


TOOL_SPECS: list[dict[str, Any]] = [
    _fn(
        "read_file",
        "Read a UTF-8 text file. Use offset/limit for large files. "
        "Returns an error string if the file does not exist.",
        {
            "path": {"type": "string", "description": "File path (relative to workdir or absolute)"},
            "offset": {"type": "integer", "description": "First line to read, 0-based (default 0)"},
            "limit": {"type": "integer", "description": "Maximum number of lines (default 2000)"},
        },
        ["path"],
    ),
    _fn(
        "write_file",
        "Create or overwrite a UTF-8 text file; parent directories are created automatically. "
        "Read an existing file first before overwriting it.",
        {
            "path": {"type": "string", "description": "Target file path"},
            "content": {"type": "string", "description": "Complete new file content"},
        },
        ["path", "content"],
    ),
    _fn(
        "edit_file",
        "Replace exact text in a file. old_string must match exactly; set replace_all "
        "only if every occurrence should be changed.",
        {
            "path": {"type": "string", "description": "File path"},
            "old_string": {"type": "string", "description": "Exact text to replace"},
            "new_string": {"type": "string", "description": "Replacement text"},
            "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)"},
        },
        ["path", "old_string", "new_string"],
    ),
    _fn(
        "run_cmd",
        "Run a shell command in the working directory. Returns exit code, stdout and stderr.",
        {
            "command": {"type": "string", "description": "Shell command to execute"},
            "timeout": {"type": "integer", "description": "Timeout in seconds (optional)"},
        },
        ["command"],
    ),
    _fn(
        "glob",
        "Find files with a glob pattern such as '**/*.py'. Returns relative paths.",
        {
            "pattern": {"type": "string", "description": "Glob pattern"},
            "path": {"type": "string", "description": "Directory to search (default '.')"},
        },
        ["pattern"],
    ),
    _fn(
        "grep",
        "Search file contents using a regex or literal string. Returns path:line:text.",
        {
            "pattern": {"type": "string", "description": "Regex (or literal when literal=true)"},
            "path": {"type": "string", "description": "File or directory (default '.')"},
            "include": {"type": "string", "description": "Filename glob, e.g. '*.py'"},
            "literal": {"type": "boolean", "description": "Treat pattern as plain text"},
            "case_sensitive": {"type": "boolean", "description": "Case-sensitive search (default false)"},
            "limit": {"type": "integer", "description": "Maximum results (default 100)"},
        },
        ["pattern"],
    ),
    _fn(
        "webfetch",
        "Fetch a URL and return plain text (HTML tags/scripts are stripped). "
        "Use it to read a specific page found via websearch.",
        {"url": {"type": "string", "description": "http(s) URL"}},
        ["url"],
    ),
    _fn(
        "websearch",
        "Search Wikipedia without an API key. Returns titles, URLs and snippets.",
        {
            "query": {"type": "string", "description": "Search query"},
            "limit": {"type": "integer", "description": "Number of results (default 5)"},
        },
        ["query"],
    ),
]

_ARG_NAMES: dict[str, set[str]] = {
    spec["function"]["name"]: set(spec["function"]["parameters"]["properties"])
    for spec in TOOL_SPECS
}


def tool_specs(
    names: list[str] | None = None, compact: bool = False
) -> list[dict[str, Any]]:
    """Tool-Schemas auswählen und für kleine Modelle verkleinern.

    compact entfernt die Parametersbeschreibungen – das spart bei 8 Tools
    rund 600 Tokens, die auf CPU mit ~2,4 tok/s sehr teuer sind.
    """
    specs = TOOL_SPECS
    if names is not None:
        allowed = set(names)
        specs = [s for s in specs if s["function"]["name"] in allowed]
    if not compact:
        return specs

    reduced: list[dict[str, Any]] = []
    for spec in specs:
        function = spec["function"]
        parameters = function["parameters"]
        required = set(parameters.get("required", []))
        properties: dict[str, dict[str, Any]] = {}
        for key, prop in parameters.get("properties", {}).items():
            entry: dict[str, Any] = {"type": prop.get("type", "string")}
            # Pflichtargumente behalten eine kurze Beschreibung – kleine Modelle
            # verwechseln sonst read_file(path) und write_file(path, content).
            if key in required and prop.get("description"):
                entry["description"] = prop["description"].split(". ")[0][:100]
            properties[key] = entry
        reduced.append(
            {
                "type": "function",
                "function": {
                    "name": function["name"],
                    "description": function["description"].split(".")[0] + ".",
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": parameters.get("required", []),
                    },
                },
            }
        )
    return reduced
