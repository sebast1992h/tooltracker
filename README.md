# ToolTracker

Werkzeugbestand und Verleih für den eigenen Haushalt. Selbst gehostet mit FastAPI, SQLite und Docker.

## Was es kann

- **Bestand:** Werkzeuge mit Foto, Lagerort, Kategorie und Notiz anlegen, bearbeiten und archivieren.
- **Lagerorte:** Raum, Regal und Kiste als Baum. Eine Kiste zieht mit ihrem ganzen Inhalt um.
- **Suche:** Findet Name, Ort, Kategorie und Person, auch mit Tippfehlern, und sagt gleich, wo etwas ist.
- **Viele Werkzeuge:** Serienerfassung mit der Handykamera, CSV-Import mit Vorschau, Tabelle mit Mehrfachauswahl.
- **Verleih:** Sofort verleihen oder für später reservieren. Überschneidungen werden abgelehnt.
- **Historie:** Je Werkzeug und je Kontakt, wer was wann hatte.
- **Erinnerungen:** Per Telegram mit Knöpfen für Rückgabe und Verlängerung, dazu optional ein Webhook.
- **Sicherung:** Jede Nacht eine Kopie der Datenbank, dazu ein Komplett-Download als ZIP.

> **Wichtig:** Diese Version hat noch keinen Login. Betreibe sie nur im Heimnetz.

## Starten

```bash
docker compose up -d --build
```

Danach im Browser `http://<SERVER-IP>:8095` öffnen. Telegram und Webhook richtest du unter **Mehr** ein.

## Aktualisieren

```bash
git pull
docker compose up -d --build
```

Die Datenbank wird beim Start automatisch angepasst. Vorher legt ToolTracker eine Kopie unter
`data/backups/vor-update-….db` ab. Um zurückzugehen: Container stoppen, diese Kopie als `data/tools.db`
einsetzen, `tools.db-wal` und `tools.db-shm` löschen und die alte Version starten.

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
   https://api.telegram.org/bot<DEIN_BOT_TOKEN>/getUpdates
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

## Lagerorte ordnen

Mit `>` trennst du Ebenen, zum Beispiel `Garage > Regal B > Kiste 3`. Fehlende Teile entstehen von selbst.
Nach einem Update aus der ersten Version stehen alle bisherigen Lagerorte auf der obersten Ebene. Aus
„Werkstatt Regal B“ machst du einen Unterort, indem du ihn unter **Lagerorte** öffnest, in „Regal B“
umbenennst und bei „Liegt in“ die Werkstatt einträgst.

## Bestand als CSV

Unter **Mehr** lässt sich der Bestand herunterladen, in Excel ändern und wieder einlesen. Die Spalte `ID`
ordnet Zeilen vorhandenen Werkzeugen zu. Zeilen ohne ID werden neu angelegt, außer Name und Lagerort gibt
es schon. Vor dem Speichern siehst du eine Vorschau.

## Webhook

Ist eine Webhook-Adresse hinterlegt, schickt ToolTracker bei jedem Ereignis einen `POST` mit JSON:
`{"event": …, "timestamp": …, "loan": {…}}`.

| Ereignis | Wann |
| :--- | :--- |
| `loan_created` | Verliehen, reserviert oder eine Rückgabe rückgängig gemacht |
| `loan_returned` | Zurückgegeben, im Web oder per Telegram |
| `loan_canceled` | Reservierung storniert |
| `reminder_due` | Erinnerung zugestellt |

## Sicherung und Wiederherstellung

- `data/tools.db`: die Datenbank
- `data/uploads/`: die Fotos
- `data/backups/`: Kopien der Datenbank der letzten 14 Tage

Kopiere `data/backups` und `data/uploads` regelmäßig auf ein anderes Gerät. Zum Wiederherstellen den
Container stoppen, die gewünschte Kopie als `data/tools.db` einsetzen, `tools.db-wal` und `tools.db-shm`
löschen, `uploads/` zurückkopieren und wieder starten. Die Dateien enthalten auch den Telegram-Token.

## Umgebungsvariablen

Telegram-, Webhook- und Uhrzeit-Werte gelten nur beim **allerersten Start**. Danach zählt, was unter **Mehr** steht.

| Variable | Standard | Bedeutung |
| :--- | :--- | :--- |
| `TZ` | `Europe/Berlin` | Zeitzone für Fälligkeiten und Erinnerungen |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | leer | Startwerte für Telegram |
| `WEBHOOK_URL` | leer | Startwert für den Webhook |
| `REMINDER_HOUR`, `REMINDER_MINUTE` | `18`, `0` | Startwert für die Uhrzeit |

## Entwickeln

```bash
pip install -r requirements-dev.txt
python -m pytest
DATA_DIR=./data uvicorn app.main:app --reload
```

Neue Datenbankfelder kommen als weitere Funktion in `MIGRATIONS` in `app/db.py` dazu.
