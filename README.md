# ToolTracker

Werkzeugbestand und Verleih für den eigenen Haushalt. Selbst gehostet mit FastAPI, SQLite und Docker.

## Was es kann

- **Bestand:** Werkzeuge mit Foto, Lagerort, Kategorie und Notiz anlegen, bearbeiten und archivieren.
- **Lagerorte:** Raum, Regal und Kiste als Baum. Eine Kiste zieht mit ihrem ganzen Inhalt um.
- **Suche:** Findet Name, Ort, Kategorie und Person, auch mit Tippfehlern, und sagt gleich, wo etwas ist.
- **Viele Werkzeuge:** Serienerfassung mit der Handykamera, CSV-Import mit Vorschau, Tabelle mit Mehrfachauswahl.
- **Verleih:** Sofort verleihen oder für später reservieren, auch mehrere Werkzeuge auf einmal. Überschneidungen
  werden abgelehnt, ein Kalender zeigt den Monat.
- **Rückgabe:** Checkliste für Zubehör, Fotos vom Zustand vorher und nachher.
- **Selbst Geliehenes:** Auch was du von anderen hast, mit Erinnerung ans Zurückgeben.
- **Historie:** Je Werkzeug und je Kontakt, wer was wann hatte.
- **Erinnerungen:** Vor, an und nach der Fälligkeit per Telegram, mit Knöpfen für Rückgabe und Verlängerung.
- **Verleihen per Telegram:** „Bohrhammer an Thomas, 14 Tage“ schreiben, fertig. Feste Regeln, keine KI.
- **Nachfragen:** Freundliche Nachricht per WhatsApp oder SMS, schon vorformuliert.
- **QR-Etiketten:** Für Werkzeuge und Kisten, auf Etikettenbögen mit 70 × 37 mm.
- **Zugang:** Ein Login pro Person mit zweitem Faktor, alle mit gleichen Rechten.
- **Sicherung:** Jede Nacht eine Kopie der Datenbank, dazu ein Komplett-Download als ZIP.

## Starten im Heimnetz

```bash
docker compose up -d --build
docker compose logs tooltracker | grep Einrichtungscode
```

Öffne `http://<SERVER-IP>:8095`, gib den Einrichtungscode ein und lege dein Konto an. Danach richtest du
den zweiten Faktor mit einer Authenticator-App ein. Weitere Personen lädst du unter **Mehr** per Link ein.

## Betrieb auf einem vServer

1. Lege beim Domain-Anbieter einen A-Eintrag für die Subdomain an, der auf die IP des vServers zeigt.
2. Kopiere das Projekt auf den vServer, dann:
   ```bash
   cp .env.example .env    # Subdomain eintragen
   docker compose -f docker-compose.vserver.yml --profile caddy up -d --build
   ```
   Caddy holt das HTTPS-Zertifikat selbst. Dafür müssen die Ports 80 und 443 frei und offen sein.
3. Läuft auf dem Server schon ein Reverse Proxy (Traefik, Nginx Proxy Manager, Caddy), lass
   `--profile caddy` weg und leite die Subdomain auf `127.0.0.1:8095`. Läuft der Proxy selbst in Docker, hänge
   beide Container in dasselbe Docker-Netz und leite auf `tooltracker:8000`. Der Proxy muss `Host` und
   `X-Forwarded-Proto` weitergeben.

**Umzug vom Heimnetz:** Dort `docker compose down`, den Ordner `data` komplett auf den vServer kopieren,
dann starten. Beide dürfen nicht gleichzeitig laufen, weil immer nur eine Installation den Telegram-Bot abfragen
kann. Webhooks an Geräte im Heimnetz erreicht der vServer nicht ohne Weiteres.

**Sicherung nach Hause holen:** `deploy/sicherung-holen.sh` läuft auf dem Server zu Hause und braucht `rsync`
und einen SSH-Schlüssel für den vServer. Der Aufruf steht oben in der Datei.

**Ausgesperrt?** Jede andere Person mit Zugang kann dir einen neuen Link erzeugen. Oder auf dem Server:

```bash
docker compose exec tooltracker python -m app.manage zugang "Dein Name"
```

## Aktualisieren

```bash
git pull
docker compose up -d --build
```

Die Datenbank wird beim Start automatisch angepasst. Vorher legt ToolTracker eine Kopie unter
`data/backups/vor-update-….db` ab. Um zurückzugehen: Container stoppen, diese Kopie als `data/tools.db`
einsetzen, `tools.db-wal` und `tools.db-shm` löschen und die alte Version starten.

## Telegram einrichten

1. Schreibe in Telegram **@BotFather** den Befehl `/newbot` und vergib Namen und Benutzernamen (endet auf `bot`).
2. Trage den Token unter **Mehr** ein.
3. Jede Person öffnet **Mehr**, **Mein Konto**, **Telegram verbinden** und tippt im Bot auf **Starten**.

Danach verstehen sich Nachrichten wie diese:

| Nachricht | Was passiert |
| :--- | :--- |
| `Bohrhammer` | Zeigt, wo er ist, und bietet Verleih oder Rückgabe an |
| `Bohrhammer an Thomas, 14 Tage` | Verleiht sofort. Auch möglich: `bis Freitag`, `bis 5.1.`, `2 Wochen` |
| `Bohrhammer zurück` | Bucht die Rückgabe |
| `/verliehen` | Listet alles, was unterwegs ist |

Ist etwas nicht eindeutig, fragt der Bot nach. Fremde Chats bekommen keine Antwort. Erinnerungen gehen an
die Person, die verliehen hat. Der gemeinsame Telegram-Chat unter **Mehr** ist nur für Verleihe gedacht, bei
denen das nicht geht, zum Beispiel aus der Zeit vor den Konten. Telegram-Nachrichten laufen über die Server
von Telegram und enthalten Werkzeug, Name und Notiz.

## Lagerorte ordnen

Mit `>` trennst du Ebenen, zum Beispiel `Garage > Regal B > Kiste 3`. Fehlende Teile entstehen von selbst.
Nach einem Update aus der ersten Version stehen alle bisherigen Lagerorte auf der obersten Ebene. Aus
„Werkstatt Regal B“ machst du einen Unterort, indem du ihn unter **Lagerorte** öffnest, in „Regal B“
umbenennst und bei „Liegt in“ die Werkstatt einträgst.

## Bestand als CSV

Unter **Mehr** lässt sich der Bestand herunterladen, in Excel ändern und wieder einlesen. Die Spalte `ID`
ordnet Zeilen vorhandenen Werkzeugen zu. Zeilen ohne ID werden neu angelegt, außer Name und Lagerort gibt
es schon. Vor dem Speichern siehst du eine Vorschau.

## QR-Etiketten

Lege zuerst die öffentliche Adresse fest (unter **Mehr** oder mit `PUBLIC_URL`), denn sie steht in jedem Code.
Etiketten gibt es auf der Seite jedes Werkzeugs und Lagerorts, für mehrere auf einmal in der Tabellenansicht.

## Schnittstelle

`/api/summary` liefert Kennzahlen und offene Verleihe als JSON. Den nötigen Schlüssel erzeugst du unter **Mehr**:

```bash
curl -H "Authorization: Bearer <SCHLÜSSEL>" https://werkzeug.deine-domain.de/api/summary
```

Mit demselben Schlüssel löst `POST /reminders/test` alle fälligen Erinnerungen sofort aus.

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
löschen, `uploads/` zurückkopieren und wieder starten. Die Dateien enthalten auch den Telegram-Token und
die Geheimnisse der Konten, bewahre sie also geschützt auf.

## Umgebungsvariablen

Telegram-, Webhook- und Uhrzeit-Werte gelten nur beim **allerersten Start**. Danach zählt, was unter **Mehr** steht.

| Variable | Standard | Bedeutung |
| :--- | :--- | :--- |
| `TZ` | `Europe/Berlin` | Zeitzone für Fälligkeiten und Erinnerungen |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | leer | Startwerte für Telegram |
| `WEBHOOK_URL` | leer | Startwert für den Webhook |
| `PUBLIC_URL` | leer | Öffentliche Adresse für QR-Codes und Einladungen |
| `REQUIRE_2FA` | `true` | `false` macht den zweiten Faktor freiwillig (nur im Heimnetz sinnvoll) |
| `SETUP_CODE` | zufällig | Eigener Einrichtungscode statt des Codes aus dem Log |
| `COUNTRY_CODE` | `49` | Landesvorwahl für WhatsApp und SMS |
| `REMINDER_HOUR`, `REMINDER_MINUTE` | `18`, `0` | Startwert für die Uhrzeit |

## Entwickeln

```bash
pip install -r requirements-dev.txt
python -m pytest
DATA_DIR=./data uvicorn app.main:app --reload
```

Neue Datenbankfelder kommen als weitere Funktion in `MIGRATIONS` in `app/db.py` dazu.
