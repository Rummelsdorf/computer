# Computer (Minimal CLI Agent Harness)

Computer (Minimal CLI Agent Harness) – minimaler Agenten-Harness für Android/Termux mit lokalem LLM.
Nur Python-Standardbibliothek – kein `pip install` nötig.

## Voraussetzungen

```sh
pkg update
pkg install python
```

Das LLM muss eine OpenAI-kompatible Endpoint-URL anbieten (z. B. `llama-server`
aus llama.cpp, Ollama, vLLM oder ein entfernter Server). Wichtig: Das Modell
muss **Function/Tool Calling** unterstützen.

Beispiel mit llama.cpp in Termux:

```sh
llama-server -m ~/models/model.gguf --host 127.0.0.1 --port 8080 -c 8192
```

Der Harness nutzt standardmäßig `http://127.0.0.1:8080/v1`.

## Einrichtung

```sh
cd ~/computer
cp config.example.json config.json
# config.json anpassen: base_url und model
python agent.py
```

Alternativ ganz ohne Datei:

```sh
export LLM_BASE_URL=http://127.0.0.1:8080/v1
export LLM_MODEL=mein-model
python agent.py -p "Was liegt in diesem Verzeichnis?"
```

Reihenfolge der Einstellungen: CLI-Argument > Umgebungsvariable > `config.json` > Default.

| Option | Bedeutung |
| --- | --- |
| `--base-url` | Basis-URL, `/v1` wird bei Bedarf ergänzt |
| `--model` | Modellname (erforderlich) |
| `--api-key` | Optionaler Bearer-Token |
| `--workdir` | Arbeitsverzeichnis für Datei- und Shell-Tools |
| `-p / --prompt` | Einmalige Anfrage statt interaktiver Schleife |
| `--max-steps` | Max. Tool-Runden pro Anfrage (Default 20) |
| `--timeout` | LLM-Timeout in Sekunden (Default 600, Kaltstart!) |
| `--cmd-timeout` | Shell-Timeout in Sekunden (Default 60) |
| `--max-output` | Maximale Zeichen pro Tool-Ausgabe (Default 20000) |
| `--web-timeout` | Netzwerk-Timeout in Sekunden (Default 20) |
| `--temperature` | Sampling-Temperatur (Default 0.2) |
| `--shell` | Shell für `run_cmd`: `powershell`, `cmd` oder Pfad |
| `--config` | Pfad zur `config.json` (Default: neben Skript bzw. `.pyz`) |
| `--mode` | `auto`, `full`, `lite`, `chat` – Prompt-/Tool-Umfang |
| `--max-tokens` | Maximale Output-Tokens pro Antwort (Default 512) |

## Tools

| Tool | Zweck |
| --- | --- |
| `read_file` | Textdatei lesen, mit `offset`/`limit` für große Dateien |
| `write_file` | Datei schreiben (Verzeichnisse werden angelegt) |
| `edit_file` | Exakten Text ersetzen, Eindeutigkeit wird geprüft |
| `run_cmd` | Shell-Befehl im Arbeitsverzeichnis ausführen |
| `glob` | Dateien per Glob-Muster finden, z. B. `**/*.py` |
| `grep` | Regex- oder Literalsuche in Dateien (`path:line:text`) |
| `webfetch` | URL laden und als reinen Text zurückgeben |
| `websearch` | Wikipedia-Suche ohne API-Key (Titel, URL, Snippet) |

## Hinweise

- `run_cmd` läuft mit den Rechten des Termux-Nutzers – der Harness ist kein
  Sandbox-System. Nur mit Modellen verwenden, denen du vertraust.
- Dateipfade sind relativ zu `--workdir`; absolute Pfade funktionieren ebenfalls.
- Tool-Ausgaben werden gekürzt, damit der Kontext auf dem Handy nicht explodiert.
- `websearch` und `webfetch` brauchen Internetzugriff in Termux.

## Als einzelne Datei / Binary?

`sh build.sh` erzeugt `computer.pyz` – eine einzelne ausführbare Datei mit
dem gesamten Code. Das ist **keine kompilierte Binary und nicht schneller**, aber
praktisch für die Verteilung:

```sh
sh build.sh
./computer.pyz -p "Was liegt hier?"
```

Ist Nuitka installiert, baut das Script zusätzlich `computer-native` als
echte Binary. Das braucht auf Termux `pkg install clang cmake make` und
`python3 -m pip install nuitka`; der Build ist auf dem Handy langsam und nicht
immer problemlos (Bionic/Android). Die `.pyz`-Variante ist die robuste Wahl.

**Zur Geschwindigkeit:** Der Python-Start kostet hier ~23 ms, das Importieren
der drei Module ~76 ms. Die eigentliche LLM-Inferenz und der Netzwerk-Request
liegen im Sekundenbereich – daran ändert auch eine native Binary nichts.
Nennenswert optimieren kann man höchstens die Kontextgröße des Modells oder
`--max-output`.

## Install-Skript und `computer`

`install.sh` kopiert den Harness nach `~/.local/share/computer`, legt
`~/.local/bin/computer` an, ergänzt den PATH in `.bashrc`/`.profile` (mit Backup)
und fragt interaktiv nach Server und Modell:

```sh
sh install.sh
# scannt :8080, :9931, :11434, :1234, :5000, :8000 und bietet gefundene Modelle zur Auswahl
# Nummern gelten nur für erreichbare Server; eigene URL direkt eingeben oder mit 'm'
# das Modell kann auch manuell eingegeben werden
```

Noninteraktiv, z. B. für Skripte:

```sh
sh install.sh --base-url http://127.0.0.1:9931/v1 \
  --model LocalAI-functioncall-llama3.2-1b-v0.4.Q8_0 --yes
```

Danach:

```sh
computer ich brauche ein skript das alle .txt-Dateien zählt
```

`computer` übergibt **alles nach dem Befehl als einziges Prompt-Argument** an
`agent.py -p`; alle anderen Flags stammen aus
`~/.config/computer/config.json`. Ist der LLM-Server nicht erreichbar, gibt es
einen klaren Fehler mit Start-Hinweis statt eines Python-Tracebacks. Mit
`python3 ~/.local/share/computer/configure.py` kannst du Server/Modell später
neu wählen. Das gleiche Config-File nutzt auch der Windows-Shim `computer.cmd`.

## Kleine Modelle, Zeit und Token-Rate

Prompt-Tokens sind auf CPU teuer (hier gemessen: ~2,4 tok/s). `mode: auto` wählt
je nach Anfrage:

- `chat` – kurze Fragen ohne Tool-Bedarf: sehr kurzer Prompt, **keine** Tool-Schemas
- `lite` – Arbeitsaufträge: kurzer Prompt + 6 kompakte Tool-Schemas (~600–900 Tokens weniger als `full`)
- `full` – alle 8 Tools mit ausführlichen Beschreibungen

`max_tokens` begrenzt die Antwortlänge. Mit `COMPUTER_MODE=chat computer ...` kannst
du den Modus temporär überschreiben, ohne die Config zu ändern.

Wiederholt ein Modell denselben Tool-Call, wird er ab dem 2. Mal blockiert und
nach dem 4. Mal mit Exit-Code 1 abgebrochen – das verhindert Endlosschleifen.
**Reasoning-Modelle** (Qwen3.5, R1 …): `thinking: false` ist Default. Es schaltet
das Denken über `chat_template_kwargs.enable_thinking` (llama.cpp) bzw. `think`
(Ollama) ab – sonst frisst der Denktext das komplette `max_tokens`-Budget und
`content` bleibt leer. Mit `--thinking true` oder `"thinking": true` wieder
einschalten. Kommt trotzdem nur `reasoning_content` zurück, zeigt der Harness
einen Hinweis und beendet sich mit Exit-Code 1.

Mit `thinking: true` erhöht der Harness die Limits automatisch:
`max_tokens` mindestens `think_min_tokens` (2048) und Timeout mindestens
`think_timeout` (1800 s). Bei ~3 tok/s reicht das für gut 11 Minuten Denken.
Ohne Denken bleiben 512 Tokens / 600 s. Beides lässt sich in der Config oder
mit `--think-min-tokens` / `--think-timeout` überschreiben.

**Streaming** ist Default (`stream: true`): Denken erscheint zeichenweise auf
`stderr` mit `[denken]`-Prefix, die eigentliche Antwort zeichenweise auf
`stdout`. Mit `--stream false` bzw. `"stream": false` gibt es wieder die
Komplett-Antwort. Tool-Calls werden aus den SSE-Deltas zusammengesetzt.

Ein 1B-Modell bleibt aber auch mit diesen Constraints beim Tool-Calling unzuverlässig;
für echte Datei-/Shell-Aufgaben ist ein grösseres Tool-Calling-Modell nötig
(z. B. `qwen3.5:2b-agent` über Ollama oder `Qwen3.5-4B-IQ4_XS` im Router).

**Kaltstart:** Der llama.cpp-Router lädt Modelle erst beim ersten Request. Das
dauert hier ~3 Minuten – deshalb Default-Timeout 600 s. Danach ist es deutlich
schneller.

Beispielausgabe auf `stderr`:

```
[12:03:10] computer gestartet
[12:03:10] Harness gestartet | ... | modus: auto
[12:03:10] Modus: chat | Tools: 0 | max_tokens: 512
[12:03:31] LLM 1: Prompt 63 tok (2.4 tok/s, 26.2s) | Output 41 tok (10.3 tok/s, 4.0s)
[12:03:31] Summe: 1 Call(s) | Prompt 63 tok | Output 41 tok | Dauer 21.4s
[12:03:31] computer beendet (Dauer 21.5s, exit=0)
```

Tokens/s kommen aus den `timings` von llama.cpp; bei anderen Servern steht dort `–`.

## Windows

Läuft ebenfalls, da nur die Standardbibliothek genutzt wird. Unterschiede:

- Start mit `py -3 agent.py` statt `./agent.py`; Shebang-Zeilen ignoriert Windows.
- `build.sh` nicht in `cmd` nutzbar – stattdessen `build.bat` ausführen.
- Die `.pyz` mit `py -3 computer.pyz` starten (Doppelklick hängt von der
  Dateizuordnung ab).
- `run_cmd` nutzt standardmäßig `cmd.exe`. Mit `--shell powershell` (oder
  `"shell": "powershell"` in `config.json`) wird PowerShell verwendet.
- Das System-Prompt erkennt Windows automatisch und weist das Modell auf
  Windows-Befehle hin; unter Termux/Linux auf Unix-Befehle.
- Bei Umlauten in der Kommandoausgabe `set PYTHONUTF8=1` setzen oder
  PowerShell 7 (`pwsh`) verwenden. Die Ausgabe wird automatisch nach UTF-8,
  UTF-16 (BOM) oder der System-Codepage dekodiert.
- Für den `computer`-Befehl: Harness nach `%USERPROFILE%\.local\share\computer`
  kopieren, `computer.cmd` in ein PATH-Verzeichnis legen und
  `py -3 %USERPROFILE%\.local\share\computer\configure.py` ausführen.
  Danach: `computer ich brauche ein skript das ...`

## Test

```sh
python selftest.py
```

Der Selftest läuft komplett offline gegen einen lokalen Mock-Server und prüft
Tools sowie die Tool-Call-Schleife.
