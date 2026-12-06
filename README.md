# Agenten-Zentrale

Eine native macOS-App für lokale Codex-Agenten. Du kannst Rollen und Skills bearbeiten, neue Aufträge starten, Rückfragen und Freigaben beantworten und frühere lokale Chats wieder öffnen.

## Auf dem Mac starten

Du brauchst macOS 13 oder neuer, die Xcode Command Line Tools und Python 3.11 oder neuer. Für Chats und Aufträge brauchst du ausserdem eine installierte und angemeldete Codex CLI mit `app-server`. Führe diese Befehle im geklonten Repository aus.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python build.py
open build/Agenten-Zentrale.app
```

Der Build signiert die App lokal und merkt sich den Pfad zur Python-Umgebung. Lass `.venv` am selben Ort. Wenn du das Repository verschiebst, erstelle die Umgebung und die App am neuen Ort erneut.

## Den ersten Auftrag starten

Unter **Mein Team** kannst du eine Rolle anlegen. Zum Ausprobieren liegen zwei lesende Beispielrollen für Projektplanung und Textprüfung bei. Mit diesen Befehlen übernimmst du sie in dein eigenes Codex-Profil. Vorhandene gleichnamige Dateien bleiben erhalten.

```sh
mkdir -p "${CODEX_HOME:-$HOME/.codex}/agents"
cp -n examples/agents/*.toml "${CODEX_HOME:-$HOME/.codex}/agents/"
```

Öffne die App, wähle eine Rolle und starte einen Auftrag. Der Standard-Arbeitsordner ist `~/Documents/Agenten-Arbeitsbereich`. Die App muss während eines laufenden Auftrags geöffnet bleiben.

## Lokale Konfiguration

| Umgebungsvariable | Verwendung |
| --- | --- |
| `CODEX_HOME` | Codex-Profil mit Rollen, Skills und lokalen Chats. Standard ist `~/.codex`. |
| `AGENTEN_ZENTRALE_WORKSPACE` | Absoluter Pfad zum Arbeitsordner für neue Aufträge. |
| `AGENTEN_ZENTRALE_DATA_DIR` | App-Daten und lokale Sicherungen. Standard ist `~/Library/Application Support/Agenten-Zentrale-Public`. |
| `AGENTEN_ZENTRALE_CODEX_BIN` | Pfad zur Codex CLI, falls die automatische Suche sie nicht findet. |

Wenn du Variablen im Terminal setzt, starte dort `build/Agenten-Zentrale.app/Contents/MacOS/AgentenZentrale`, damit sie für den App-Prozess gelten. Die App verwendet das jeweilige lokale Codex-Profil. Für Modellanfragen gelten dessen Anbieter- und Kontoeinstellungen.

## Tests

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

Die Tests laden die Beispielrollen in einem temporären Profil und prüfen das Speichern, Sichern und Erkennen von Änderungskonflikten.
