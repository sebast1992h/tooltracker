# ToolTracker – Werkzeugverwaltung & Verleih-Tracker

Leichtgewichtige Self-Hosted-Anwendung (FastAPI + SQLite + Docker) zum Verwalten von Werkzeugen mit Kategorie, Lagerort, Foto und Notizen – inklusive spontanem und geplantem Verleih, individueller Erinnerungsfrist pro Verleihvorgang sowie Benachrichtigungen über **Telegram** und **Webhook**.

---

## Features

- **Werkzeugbestand:** Name, Kategorie, Lagerort, optionales Foto und Notizen.
- **Spontaner & geplanter Verleih:** Startdatum heute für sofortigen Verleih oder ein Datum in der Zukunft für geplante Verleihe/Reservierungen.
- **Individuelle Erinnerungsfrist pro Verleih:** Frei wählbare Tage (z. B. 7, 14, 30, 60 Tage) inklusive Schnellwahl-Buttons.
- **Kontaktliste mit Autocomplete:** Kontakte lassen sich separat anlegen oder direkt beim Verleihen neu erfassen und wiederverwenden.
- **Erinnerungen per Telegram & Webhook:**
  - Täglicher Check überfälliger/fälliger Verleihe.
  - Interaktive Telegram-Buttons (`✅ Zurückgegeben`, `⏳ +7 Tage`, `⏳ +14 Tage`) per Long-Polling (kein Port-Forwarding nötig).
  - JSON-Webhooks bei Verleih, Rückgabe und Erinnerung.
- **JSON-Summary-API:** `/api/summary` liefert aktuelle Kennzahlen und aktive Verleihe (z. B. für Dashboards oder REST-Sensoren).

---

## Projektstruktur

```text
tooltracker/
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── README.md
└── app/
    ├── main.py
    └── templates/
        └── index.html
```

---

## Telegram Bot Token & Chat-ID ermitteln

### 1. Bot erstellen & `TELEGRAM_BOT_TOKEN` holen

1. Öffne in Telegram den offiziellen Bot **@BotFather** (`https://t.me/BotFather`).
2. Sende den Befehl `/newbot`.
3. Folge den Anweisungen und vergebe einen **Anzeigenamen** sowie einen **Benutzernamen** (muss auf `bot` enden, z. B. `mein_werkzeug_bot`).
4. `@BotFather` antwortet mit deinem **HTTP API Token**, etwa:
   ```text
   123456789:ABCdefGHIjklMNOpqrSTUvwxYZ1234567
   ```
   Diesen Wert trägst du als `TELEGRAM_BOT_TOKEN` ein.

### 2. `TELEGRAM_CHAT_ID` ermitteln

#### Variante A: Persönlicher Chat mit dem Bot
1. Suche deinen neu erstellten Bot in Telegram und klicke auf **Starten** (oder sende ihm eine beliebige Nachricht, z. B. `Hallo`).
2. Rufe im Browser oder per `curl` folgenden Link auf (Token ersetzen):
   ```text
   [https://api.telegram.org/bot](https://api.telegram.org/bot)<DEIN_BOT_TOKEN>/getUpdates
   ```
3. Suche in der JSON-Antwort nach `"chat":{"id": ...}`:
   ```json
   "message": {
     "chat": {
       "id": 987654321,
       "first_name": "Max",
       "type": "private"
     },
     "text": "Hallo"
   }
   ```
   Die Zahl unter `chat.id` (hier `987654321`) ist deine `TELEGRAM_CHAT_ID`.

#### Variante B: Über `@userinfobot` oder `@getidsbot`
Alternativ kannst du in Telegram `@userinfobot` oder `@getidsbot` starten – beide geben dir direkt deine numerische Chat/User-ID aus.

#### Variante C: Telegram-Gruppe
1. Füge deinen Bot der gewünschten Gruppe hinzu und schreibe eine Nachricht in die Gruppe.
2. Rufe erneut `https://api.telegram.org/bot<DEIN_BOT_TOKEN>/getUpdates` auf.
3. Gruppen-IDs beginnen in der Regel mit einem Minuszeichen, z. B. `-1001234567890`.

> **Hinweis:** Falls du die Buttons in Telegram nutzen möchtest, starte den Bot einmal aktiv mit `/start`, damit Telegram Interaktionen mit dem Bot sauber zulässt.

---

## Webhook-Konfiguration

Wenn `WEBHOOK_URL` gesetzt ist, sendet ToolTracker bei wichtigen Ereignissen einen `POST`-Request mit JSON-Body an diese URL (z. B. ein Home-Assistant-Webhook oder ein eigenes Empfänger-Skript):

### Events
- `loan_created` – neuer Verleih oder geplanter Verleih angelegt
- `loan_returned` – Werkzeug als zurückgegeben markiert
- `reminder_due` – tägliche Erinnerung ausgelöst

### Beispiel-Payload
```json
{
  "event": "reminder_due",
  "timestamp": "2026-12-08T18:00:00.123456",
  "loan": {
    "id": 1,
    "tool_id": 4,
    "contact_id": 2,
    "start_date": "2026-11-01",
    "reminder_days": 30,
    "notes": "inkl. Akku",
    "returned_at": null,
    "last_reminded_date": "2026-12-08",
    "tool_name": "Akku-Bohrschrauber",
    "tool_location": "Werkstatt",
    "contact_name": "Thomas",
    "contact_info": "",
    "due_date": "2026-12-01",
    "days_elapsed": 37,
    "days_until_due": -7,
    "state": "overdue",
    "status_label": "Überfällig seit 7 Tag(en) (37 Tage verliehen)"
  }
}
```

---

## Installation & Start mit Docker

1. Dateien in das Projektverzeichnis legen und `docker-compose.yml` anpassen (Tokens, Webhook, Zeitzone).
2. Container bauen und im Hintergrund starten:
   ```bash
   docker compose up -d --build
   ```
3. Weboberfläche öffnen:
   ```text
   http://<SERVER-IP>:8095
   ```

### Umgebungsvariablen (`docker-compose.yml`)

| Variable | Standard | Beschreibung |
| :--- | :--- | :--- |
| `TZ` | `Europe/Berlin` | Zeitzone für Datumsberechnungen und Scheduler |
| `TELEGRAM_BOT_TOKEN` | `""` | Token von `@BotFather` (leer = Telegram aus) |
| `TELEGRAM_CHAT_ID` | `""` | Ziel-Chat-ID für Erinnerungen |
| `WEBHOOK_URL` | `""` | Ziel-URL für JSON-Webhooks (leer = Webhook aus) |
| `REMINDER_HOUR` | `18` | Stunde (0–23) für den täglichen Erinnerungs-Check |
| `REMINDER_MINUTE` | `0` | Minute (0–59) für den täglichen Erinnerungs-Check |

---

## Nützliche Endpunkte & Betrieb

- **Erinnerungen sofort testen:**
  ```bash
  curl -X POST http://localhost:8095/reminders/test
  ```
- **JSON-Status abfragen:**
  ```bash
  curl http://localhost:8095/api/summary
  ```
- **Backup:** Alle persistenten Daten (SQLite-Datenbank `tools.db` und hochgeladene Werkzeugfotos unter `uploads/`) liegen im gemounteten Ordner `./data`. Ein regelmäßiges Backup dieses Ordners sichert den kompletten Bestand inklusive Historie.
- **Logs prüfen:**
  ```bash
  docker compose logs -f tooltracker
  ```