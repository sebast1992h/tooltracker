<p align="center">
  <img src="docs/bilder/titel.png" alt="ToolTracker auf Laptop und Handy: Übersicht der verliehenen Werkzeuge mit Fälligkeit" width="100%">
</p>

# ToolTracker

**Wo liegt der Bohrhammer? Und wer hat eigentlich die Heckenschere?**

ToolTracker merkt sich, welches Werkzeug du hast, wo es liegt und wem du es geliehen hast. Er erinnert an die Rückgabe, und verleihen kannst du auch per Telegram. Alles läuft auf deinem eigenen Server, ohne Cloud-Konto und ohne Abo.

> Alle Bilder zeigen Beispieldaten.

## Inhalt

**Einrichten**

- [Welcher Weg passt zu dir?](#welcher-weg-passt-zu-dir)
- [Vorbereitung: Docker installieren](#vorbereitung-docker-installieren)
- [Weg A: Nur im Heimnetz](#weg-a-nur-im-heimnetz)
- [Weg B: Auf dem vServer mit eigener Adresse](#weg-b-auf-dem-vserver-mit-eigener-adresse)
- [Erste Anmeldung](#erste-anmeldung)
- [Telegram einrichten](#telegram-einrichten)

**Benutzen**

- [Bestand anlegen](#bestand-anlegen) · [Wiederfinden](#wiederfinden) · [Verleihen](#verleihen) · [Zurücknehmen und nachfragen](#zurücknehmen-und-nachfragen)
- [Per Telegram verleihen](#per-telegram-verleihen) · [Etiketten und Scanner](#etiketten-und-scanner)
- [Sets](#sets) · [Defektes Werkzeug](#defektes-werkzeug) · [Verbrauchsmaterial](#verbrauchsmaterial) · [Kalender](#kalender)

**Betreiben**

- [Aktualisieren](#aktualisieren) · [Sichern und wiederherstellen](#sichern-und-wiederherstellen) · [Vom Heimnetz auf den vServer umziehen](#vom-heimnetz-auf-den-vserver-umziehen)
- [Wenn etwas nicht klappt](#wenn-etwas-nicht-klappt) · [Alle Einstellungen](#alle-einstellungen) · [Für Bastler](#für-bastler)

---

# Einrichten

## Welcher Weg passt zu dir?

| | Weg A: Heimnetz | Weg B: vServer |
| :--- | :--- | :--- |
| Läuft auf | Mini-PC, NAS oder Raspberry Pi zu Hause | gemietetem Server im Internet |
| Erreichbar | nur im eigenen WLAN | von überall |
| Du brauchst | ein Gerät mit Docker | vServer mit Docker und eine Domain |
| Adresse | `http://192.168.x.x:8095` | `https://werkzeug.deine-domain.de` |
| Telegram | ja, auch von unterwegs | ja |
| Live-Scanner für Etiketten | nein, stattdessen ein Foto machen | ja |
| Kalender-Abo | aktualisiert sich nur im WLAN, nicht mit Google Kalender | überall |
| Aufwand | etwa 10 Minuten | etwa 30 Minuten |

Der Live-Scanner fehlt im Heimnetz, weil Browser die Kamera nur auf Seiten mit HTTPS freigeben.

**Unsicher?** Fang mit Weg A an. [Umziehen](#vom-heimnetz-auf-den-vserver-umziehen) kannst du später mit allen Daten. Drucke Etiketten aber erst, wenn die Adresse feststeht, denn sie steckt in jedem QR-Code.

## Vorbereitung: Docker installieren

Verbinde dich per SSH mit dem Gerät, auf dem ToolTracker laufen soll. Prüfe, ob Docker schon da ist:

```bash
docker --version
docker compose version
git --version
```

Kommen drei Versionsnummern, geh weiter zu [Weg A](#weg-a-nur-im-heimnetz) oder [Weg B](#weg-b-auf-dem-vserver-mit-eigener-adresse).

Fehlt Docker, folge der [offiziellen Anleitung für Ubuntu](https://docs.docker.com/engine/install/ubuntu/), Abschnitt „Install using the apt repository“. Für andere Systeme gibt es dort eigene Seiten. Git installierst du so:

```bash
sudo apt update && sudo apt install -y git
```

> **„permission denied“ bei Docker-Befehlen?** Stell `sudo` davor, also `sudo docker compose …`.

---

## Weg A: Nur im Heimnetz

### 1. Herunterladen

```bash
sudo mkdir -p /opt/tooltracker
sudo chown "$USER" /opt/tooltracker
git clone https://github.com/sebast1992h/tooltracker.git /opt/tooltracker
cd /opt/tooltracker
```

Alle weiteren Befehle führst du in diesem Ordner aus.

### 2. Starten

```bash
docker compose up -d --build
```

Beim ersten Mal dauert das ein paar Minuten. Ob alles läuft, zeigt:

```bash
docker compose ps
```

In der Spalte `STATUS` steht nach kurzer Zeit `healthy`.

### 3. Adresse herausfinden

```bash
hostname -I
```

Die erste Zahl ist die Adresse im Heimnetz, zum Beispiel `192.168.178.40`. Öffne am Handy oder Laptop im selben WLAN:

```
http://192.168.178.40:8095
```

Gib dem Gerät im Router eine **feste Adresse**, damit sie sich nicht ändert. In der FritzBox geht das unter **Heimnetz**, **Netzwerk**, beim Gerät auf **Bearbeiten**, dann „Diesem Netzwerkgerät immer die gleiche IPv4-Adresse zuweisen“.

### 4. Konto anlegen

Weiter bei [Erste Anmeldung](#erste-anmeldung).

> **Wichtig:** Richte im Router keine Portfreigabe auf 8095 ein. Dieser Weg hat kein HTTPS, Passwörter wären im Internet mitlesbar. Für unterwegs gibt es Weg B, oder du verbindest dich per VPN mit deinem Heimnetz.

<details>
<summary><b>Etwas anpassen, zum Beispiel den Port</b></summary>

Lege im Ordner eine Datei `.env` an und starte neu. Du brauchst nur die Zeilen, die du ändern willst:

```bash
PORT=8100
REQUIRE_2FA=false
DATA_PATH=/srv/tooltracker
```

```bash
docker compose up -d
```

`REQUIRE_2FA=false` macht den zweiten Faktor freiwillig. Das ist nur im Heimnetz sinnvoll. Alle Werte stehen unter [Alle Einstellungen](#alle-einstellungen).
</details>

<details>
<summary><b>Mit Portainer statt im Terminal</b></summary>

Der Weg über das Terminal ist einfacher zu aktualisieren. Der Container erscheint danach trotzdem in Portainer und lässt sich dort starten, stoppen und beobachten. Willst du ihn ganz in Portainer anlegen:

1. **Stacks**, **Add stack**, Name `tooltracker`, dann **Git repository**.
2. Adresse des Repositorys: `https://github.com/sebast1992h/tooltracker`
3. Repository reference: `refs/heads/main`, Compose path: `docker-compose.yml`
4. Unter **Environment variables**: `DATA_PATH` mit dem Wert `/opt/tooltracker/data`
5. **Deploy the stack**. Den Einrichtungscode findest du in den Logs des Containers.

`DATA_PATH` ist hier Pflicht. Ohne einen festen Ordner landen deine Daten im Arbeitsverzeichnis von Portainer und können beim nächsten Update verloren gehen.

Aktualisieren: Stack stoppen, unter **Images** das alte ToolTracker-Image löschen, dann im Stack **Pull and redeploy**. Ohne das Löschen verwendet Portainer oft das alte Image weiter. Die Bezeichnungen können je nach Portainer-Version etwas abweichen.
</details>

---

## Weg B: Auf dem vServer mit eigener Adresse

Am Ende erreichst du ToolTracker unter einer Adresse wie `https://werkzeug.deine-domain.de`. Ersetze sie in den Beispielen durch deine eigene.

```
Handy  →  https://werkzeug.deine-domain.de  →  Caddy (HTTPS)  →  ToolTracker
                                               └──────── dein vServer ────────┘
```

Caddy ist ein kleiner Webserver. Er liegt bei und holt sich das HTTPS-Zertifikat selbst.

### 1. Subdomain anlegen

Die IP-Adresse des vServers steht im Kundenbereich deines Anbieters. Lege dort, wo du deine Domain verwaltest, bei den DNS-Einstellungen diesen Eintrag an:

| Typ | Name | Wert |
| :--- | :--- | :--- |
| `A` | `werkzeug` | IP-Adresse des vServers, zum Beispiel `203.0.113.10` |

Einen `AAAA`-Eintrag brauchst du nicht. Gibt es für die Subdomain schon einen, der auf einen anderen Server zeigt, lösche ihn.

Prüfe vom eigenen Rechner, ob der Eintrag angekommen ist. Das kann von wenigen Minuten bis zu einigen Stunden dauern:

```bash
nslookup werkzeug.deine-domain.de
```

Weiter geht es erst, wenn hier die IP des vServers erscheint.

### 2. Ports öffnen

Von außen müssen **80** und **443** erreichbar sein. Viele Anbieter haben dafür eine eigene Firewall im Kundenbereich. Gib dort beide Ports für TCP frei. Port 8095 bleibt zu.

Schau dann auf dem vServer, ob die Ports noch frei sind:

```bash
sudo ss -tlnp | grep -E ':(80|443)\s'
```

- **Keine Ausgabe:** Alles frei. Weiter mit Schritt 3.
- **Es erscheint etwas:** Dort läuft schon ein Webserver oder Reverse Proxy. Mach Schritt 3 und nimm danach statt Schritt 4 den Abschnitt [Es läuft schon ein Reverse Proxy](#es-läuft-schon-ein-reverse-proxy).

### 3. Herunterladen

```bash
sudo mkdir -p /opt/tooltracker
sudo chown "$USER" /opt/tooltracker
git clone https://github.com/sebast1992h/tooltracker.git /opt/tooltracker
cd /opt/tooltracker
```

Alle weiteren Befehle führst du in diesem Ordner aus.

### 4. Adresse eintragen und starten

```bash
cp .env.example .env
nano .env
```

Ändere die Zeile `DOMAIN`, ohne `https://` davor:

```bash
DOMAIN=werkzeug.deine-domain.de
```

Speichern mit <kbd>Strg</kbd>+<kbd>O</kbd> und <kbd>Enter</kbd>, schließen mit <kbd>Strg</kbd>+<kbd>X</kbd>. Dann:

```bash
docker compose up -d --build
docker compose ps
```

Es laufen zwei Container, `tooltracker` und `tooltracker-caddy`.

### 5. Prüfen

Öffne `https://werkzeug.deine-domain.de`. Das Zertifikat braucht beim ersten Mal bis zu einer Minute. Du siehst die Seite „Erstes Konto anlegen“, weiter bei [Erste Anmeldung](#erste-anmeldung).

Kommt eine Fehlermeldung, hilft [Wenn etwas nicht klappt](#wenn-etwas-nicht-klappt).

### 6. Sicherung nach Hause holen

Der vServer kann ausfallen oder gekündigt werden. Richte deshalb gleich die [Sicherung nach Hause](#sicherung-vom-vserver-nach-hause-holen) ein.

### Es läuft schon ein Reverse Proxy

Dann bleibt Caddy aus, und dein vorhandener Proxy übernimmt HTTPS. Führe `cp .env.example .env` aus und trage deine `DOMAIN` ein. Die nächsten Zeilen hängen davon ab, wo der Proxy läuft.

<details>
<summary><b>Der Proxy läuft in Docker</b> (Nginx Proxy Manager, Traefik, Caddy)</summary>

1. Finde heraus, in welchem Docker-Netz er steckt. `CONTAINERNAME` siehst du mit `docker ps`:

   ```bash
   docker inspect CONTAINERNAME --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}'
   ```

2. Setze in der `.env` diese drei Werte. Die vorhandenen Zeilen `COMPOSE_FILE` und `COMPOSE_PROFILES` ersetzt du dabei:

   ```bash
   COMPOSE_FILE=docker-compose.vserver.yml:docker-compose.proxynetz.yml
   COMPOSE_PROFILES=
   PROXY_NETWORK=name_aus_schritt_1
   ```

3. Starte mit `docker compose up -d --build`.

4. Leite die Subdomain im Proxy auf `tooltracker`, Port `8000`, Schema `http`.

**Nginx Proxy Manager:** **Hosts**, **Proxy Hosts**, **Add Proxy Host**. Domain eintragen, Scheme `http`, Forward Hostname `tooltracker`, Forward Port `8000`. Im Reiter **SSL** ein neues Zertifikat anfordern und **Force SSL** einschalten.
</details>

<details>
<summary><b>Der Proxy ist direkt auf dem Server installiert</b> (nginx, Caddy, Apache)</summary>

1. Setze in der `.env`:

   ```bash
   COMPOSE_FILE=docker-compose.vserver.yml
   COMPOSE_PROFILES=
   ```

2. Starte mit `docker compose up -d --build`.

3. Leite die Subdomain auf `127.0.0.1:8095`.

**Caddy**, in `/etc/caddy/Caddyfile`:

```
werkzeug.deine-domain.de {
    reverse_proxy 127.0.0.1:8095
}
```

**nginx**, im `server`-Block mit deinem Zertifikat:

```nginx
client_max_body_size 32m;

location / {
    proxy_pass http://127.0.0.1:8095;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```
</details>

Jeder Proxy muss `Host` und `X-Forwarded-Proto` weitergeben, damit ToolTracker weiß, dass er über HTTPS läuft. Caddy, Traefik und Nginx Proxy Manager machen das von selbst.

---

## Erste Anmeldung

<p align="center">
  <img src="docs/bilder/einrichtung-konto.png" alt="Erstes Konto anlegen mit Einrichtungscode, Name und Passwort" width="32%">
  <img src="docs/bilder/einrichtung-zweiter-faktor.png" alt="QR-Code für die Authenticator-App" width="32%">
  <img src="docs/bilder/einrichtung-notfallcodes.png" alt="Liste der Notfallcodes" width="32%">
</p>

1. **Einrichtungscode holen.** So kann niemand Fremdes das erste Konto anlegen:

   ```bash
   docker compose logs tooltracker | grep Einrichtungscode
   ```

   Stehen dort mehrere Codes, gilt der letzte.
2. **Konto anlegen** mit Code, Name und Passwort (mindestens 10 Zeichen).
3. **Zweiten Faktor einrichten.** Scanne den QR-Code mit einer Authenticator-App. Am Handy selbst tippst du auf **Auf diesem Gerät hinzufügen**. Gib danach den sechsstelligen Code ein.
4. **Notfallcodes sichern**, am besten im Passwortmanager. Damit kommst du hinein, wenn das Handy weg ist.
5. **Öffentliche Adresse festlegen.** Trage sie im Heimnetz unter **Mehr** ein, zum Beispiel `http://192.168.178.40:8095`. Auf dem vServer kommt sie aus der `.env`, und das Feld bleibt leer.

### Weitere Personen einladen

<img src="docs/bilder/personen.png" alt="Personen mit Zugang und ein frischer Einladungslink" width="30%" align="right">

Unter **Mehr**, **Personen mit Zugang** tippst du auf **Person einladen** und schickst ihr den Link. Er gilt 7 Tage und nur einmal. Alle haben die gleichen Rechte. Wer Werkzeug nur ausleiht, braucht keinen Zugang.

Verlässt jemand den Haushalt, meldet **Sperren** die Person sofort überall ab.

### Als App aufs Handy

Am iPhone in Safari auf **Teilen**, **Zum Home-Bildschirm**. Auf Android im Chrome-Menü auf **Zum Startbildschirm hinzufügen**.

<br clear="right">

## Telegram einrichten

Telegram ist freiwillig. Du bekommst damit Erinnerungen und kannst per Chat verleihen, auch von unterwegs, wenn ToolTracker nur im Heimnetz läuft.

<img src="docs/bilder/telegram-verbinden.png" alt="Mein Konto mit dem Knopf zum Öffnen des Bots" width="30%" align="right">

1. Öffne in Telegram den Chat mit **@BotFather** und schreib `/newbot`.
2. Vergib einen Namen und einen Benutzernamen, der auf `bot` endet. Du bekommst einen **Token**, eine lange Zeichenfolge mit Doppelpunkt.
3. Trage den Token in ToolTracker unter **Mehr** bei „Telegram-Bot-Token“ ein und speichere.
4. Jede Person öffnet **Mehr**, **Mein Konto**, **Telegram verbinden**, dann **Bot in Telegram öffnen**, und tippt dort auf **Starten**.
5. Zum Testen unter **Mehr** bei „Verbindung testen“ auf **Telegram** tippen.

Erinnerungen gehen an die Person, die verliehen hat. Fremde bekommen vom Bot keine Antwort. Die Nachrichten laufen über die Server von Telegram und enthalten Werkzeug, Name und Notiz.

<br clear="right">

---

# Benutzen

## Bestand anlegen

<p align="center">
  <img src="docs/bilder/serie.png" alt="Serienerfassung: Foto, Name, weiter" width="32%">
  <img src="docs/bilder/lagerorte.png" alt="Lagerorte als Baum aus Räumen, Regalen und Kisten" width="32%">
  <img src="docs/bilder/csv-vorschau.png" alt="Vorschau vor dem Einlesen einer CSV-Datei" width="32%">
</p>

**Am schnellsten geht die Serie.** Tippe auf **Bestand**, **Anlegen**, **Serie starten**. Dann nur noch Foto, Name, weiter. Lagerort und Kategorie bleiben stehen, bis du sie änderst.

**Lagerorte** haben Ebenen, getrennt mit `>`, zum Beispiel `Garage > Regal B > Kiste 3`. Neue Orte entstehen beim Eintippen. Ziehst du eine Kiste um, kommt ihr ganzer Inhalt mit.

**Du hast schon eine Liste?** Unter **Mehr**, **Bestand aus CSV einlesen** liest du sie aus Excel oder Numbers ein. Pflicht ist nur die Spalte `Name`, möglich sind auch `Kategorie`, `Lagerort` und `Notiz`. Vor dem Speichern siehst du, was passiert.

**Viele auf einmal ändern:** **Als Tabelle** zeigt den Bestand mit Auswahlkästchen zum Verschieben, Zuordnen, Verleihen und Archivieren.

<img src="docs/bilder/laptop-tabelle.png" alt="Bestand als Tabelle am Laptop mit mehreren ausgewählten Werkzeugen" width="100%">

## Wiederfinden

<p align="center">
  <img src="docs/bilder/suche.png" alt="Suche nach sage findet die Stichsäge in Werkstatt, Regal B" width="32%">
  <img src="docs/bilder/bestand.png" alt="Bestand als Liste mit Filtern" width="32%">
  <img src="docs/bilder/werkzeug.png" alt="Seite eines Werkzeugs mit Foto, Lagerort und Zubehör" width="32%">
</p>

Die Suche ist immer oben. Sie findet Werkzeug, Ort und Person, auch mit Tippfehlern, und zeigt sofort, wo etwas liegt oder wer es hat. Auf der Seite eines Werkzeugs siehst du außerdem, wer es früher schon hatte.

## Verleihen

<p align="center">
  <img src="docs/bilder/verleihen.png" alt="Verleihen: Werkzeuge, Person und Dauer auswählen" width="32%">
  <img src="docs/bilder/verliehen.png" alt="Übersicht der verliehenen Werkzeuge" width="32%">
  <img src="docs/bilder/weitergeben.png" alt="Ein verliehenes Werkzeug direkt an die nächste Person weitergeben" width="32%">
</p>

1. Auf **Verleihen** tippen und das Werkzeug wählen, gern auch mehrere.
2. Person antippen oder einen neuen Namen eingeben.
3. Dauer wählen, fertig.

Der Balken wächst wie ein ausgeklappter Zollstock. Ist er voll und rot, ist das Werkzeug überfällig.

- **Reservieren:** Unter „Beginn, Notiz und Kontaktdaten“ ein Datum in der Zukunft wählen. Überschneidungen lehnt ToolTracker ab.
- **Weitergeben:** Geht der Bohrhammer von Thomas direkt an Jens, tippe auf **Mehr**, **Weitergeben**. Der Verleih bei Thomas endet, der bei Jens beginnt.
- **Warteliste:** Auf der Seite des Werkzeugs **Jemanden vormerken**. Kommt es zurück, bekommst du eine Nachricht.
- **Selbst etwas geliehen?** Der Link auf der Startseite merkt sich, was du anderen zurückgeben musst, und erinnert dich daran.

## Zurücknehmen und nachfragen

<p align="center">
  <img src="docs/bilder/rueckgabe.png" alt="Rückgabe mit Checkliste für Zubehör" width="32%">
  <img src="docs/bilder/nachfragen.png" alt="Vorformulierte Nachricht für WhatsApp oder SMS" width="32%">
</p>

**Zurück** öffnet eine Checkliste für das Zubehör. Fehlt ein Akku, nimm den Haken weg. Dazu passen Fotos vom Zustand und eine Schadensmeldung. Unten steht, wohin das Werkzeug gehört.

**Nachfragen** öffnet WhatsApp oder SMS mit einem freundlichen, fertigen Text. Abgeschickt wird erst, wenn du es tust.

## Per Telegram verleihen

<p align="center">
  <img src="docs/bilder/telegram-person.png" alt="Simulierter Chat: Werkzeug schreiben, Person antippen" width="32%">
  <img src="docs/bilder/telegram-dauer.png" alt="Simulierter Chat: Dauer antippen" width="32%">
  <img src="docs/bilder/telegram-kurzform.png" alt="Simulierter Chat: Verleih und Rückgabe in einem Satz" width="32%">
</p>

<p align="center"><sub>Nachgestellter Chat mit den echten Antworten des Bots.</sub></p>

Schreib dem Bot den Namen eines Werkzeugs, den Rest erledigst du mit Knöpfen. Oder alles in einem Satz:

| Du schreibst | Das passiert |
| :--- | :--- |
| `Bohrhammer` | zeigt, wo er ist, und bietet Verleih oder Rückgabe an |
| `Bohrhammer an Thomas, 14 Tage` | verleiht ihn sofort |
| `Bohrhammer an Thomas bis Freitag` | geht auch mit `bis 5.1.`, `2 Wochen` oder `morgen` |
| `Reifenwechsel an Thomas, 2 Tage` | verleiht ein ganzes [Set](#sets) |
| `Bohrhammer zurück` | bucht die Rückgabe |
| `Bohrhammer defekt: Kabel gebrochen` | meldet den Schaden und sperrt das Werkzeug |
| `/verliehen` | listet alles, was unterwegs ist |
| `/einkaufen` | zeigt, welches Material knapp wird |
| `/abbrechen` | bricht den angefangenen Verleih ab |
| `/hilfe` | erklärt die Befehle |

Ist etwas unklar, fragt der Bot nach. Vertippt? Unter jeder Buchung gibt es **Rückgängig**.

<p align="center">
  <img src="docs/bilder/telegram-erinnerung.png" alt="Simulierter Chat: Erinnerungen mit Knöpfen für Rückgabe, Verlängerung und Weitergabe" width="32%">
  <img src="docs/bilder/telegram-defekt.png" alt="Simulierter Chat: Defekt melden und ein Set verleihen" width="32%">
</p>

**Erinnerungen** kommen zwei Tage vorher, am Fälligkeitstag und danach alle sieben Tage. Uhrzeit und Abstände änderst du unter **Mehr**.

## Etiketten und Scanner

<img src="docs/bilder/scanner.png" alt="Scanner mit zwei erfassten Werkzeugen und dem Ziel Regal B" width="32%" align="right">

**Drucken:** QR-Etiketten gibt es für Werkzeuge, Lagerorte, Sets und Material, jeweils auf deren Seite. Für mehrere Werkzeuge auf einmal wählst du sie in der Tabelle aus. Gedruckt wird auf A4-Bögen mit 3 × 8 Etiketten (70 × 37 mm), mit 100 % Größe und ohne Ränder.

> Lege vor dem Drucken unter **Mehr** die öffentliche Adresse fest. Sie steckt in jedem Code.

**Scannen:** Das Symbol neben der Suche öffnet den Scanner. Halte die Kamera nacheinander auf mehrere Etiketten. Dann alles auf einmal:

- **Verleihen** oder **Zurücknehmen**
- **Umräumen:** Zum Schluss das Etikett am Regal scannen, dann **Umräumen** tippen.

Ohne HTTPS, also im Heimnetz, nimmst du **Foto auswerten**. Die normale Kamera-App des Handys kann die Etiketten auch lesen und öffnet die passende Seite.

<br clear="right">

<img src="docs/bilder/laptop-etiketten.png" alt="Druckansicht der QR-Etiketten" width="100%">

## Sets

<img src="docs/bilder/sets.png" alt="Sets Reifenwechsel und Streichen" width="30%" align="right">

Ein Set fasst zusammen, was du meistens gemeinsam brauchst, zum Beispiel „Streichen“ oder „Reifenwechsel“. Du verleihst dann alles auf einmal. Was gerade fehlt oder defekt ist, wird genannt und weggelassen.

Anlegen unter **Bestand**, **Sets**. Oder in der Tabelle mehrere Werkzeuge auswählen und bei „Als Set speichern“ einen Namen eingeben.

<br clear="right">

## Defektes Werkzeug

<img src="docs/bilder/defekt.png" alt="Als defekt gemeldeter Wagenheber" width="30%" align="right">

Auf der Seite des Werkzeugs **Defekt melden** antippen, kurz beschreiben, wenn du magst mit Foto. Bis zum Tippen auf **Repariert** kann es niemand verleihen.

Alles Defekte findest du im Bestand über den Status-Filter.

<br clear="right">

## Verbrauchsmaterial

<img src="docs/bilder/material.png" alt="Material mit Einkaufsliste" width="30%" align="right">

Schrauben, Dübel und Schleifpapier legst du unter **Bestand**, **Material** an, mit Menge und einer Grenze, ab der gewarnt wird. Nimmst du etwas heraus, trägst du die Menge bei **Entnommen** ein.

Was knapp wird, landet auf der **Einkaufsliste** und kommt als Nachricht per Telegram. Im Laden hilft `/einkaufen`.

<br clear="right">

## Kalender

<img src="docs/bilder/laptop-kalender.png" alt="Monatsansicht mit Verleihen, Reservierungen und Überfälligem" width="100%">

Der Kalender auf der Startseite zeigt, was wann verliehen oder reserviert ist.

### Im eigenen Kalender anzeigen

<img src="docs/bilder/kalender-abo.png" alt="Kalender-Abo mit persönlichem Link" width="30%" align="right">

Unter **Mehr**, **Mein Konto** auf **Kalender-Link erzeugen**, dann **Auf diesem Gerät abonnieren**. Bei Google fügst du den Link am Computer unter „Weitere Kalender“, „Per URL“ ein. Google holt Änderungen oft erst nach Stunden. Behalte den Link für dich, denn wer ihn kennt, sieht die Termine.

<br clear="right">

<details>
<summary><b>Dunkle Ansicht</b></summary>

ToolTracker folgt der Einstellung deines Geräts.

<img src="docs/bilder/dunkel.png" alt="Übersicht in der dunklen Ansicht" width="32%">
</details>

---

# Betreiben

Alle Befehle führst du im Ordner von ToolTracker aus, also nach `cd /opt/tooltracker`. Sie sind im Heimnetz und auf dem vServer gleich.

| Aufgabe | Befehl |
| :--- | :--- |
| Läuft alles? | `docker compose ps` |
| Protokoll ansehen | `docker compose logs --tail 50` |
| Neu starten | `docker compose restart` |
| Anhalten | `docker compose down` |
| Starten | `docker compose up -d` |

## Aktualisieren

```bash
cd /opt/tooltracker
git pull
docker compose up -d --build
```

Deine Daten bleiben erhalten. Muss die Datenbank angepasst werden, passiert das beim Start, und vorher entsteht eine Kopie unter `data/backups/vor-update-….db`.

Alte Docker-Images belegen mit der Zeit Platz. `docker image prune` räumt sie weg.

## Sichern und wiederherstellen

Alles Wichtige liegt im Ordner `data`:

| Ordner | Inhalt |
| :--- | :--- |
| `data/tools.db` | Datenbank |
| `data/uploads/` | Fotos |
| `data/backups/` | nächtliche Kopien der Datenbank, die letzten 14 Tage |

Die nächtlichen Kopien helfen bei Bedienfehlern, aber nicht, wenn die Festplatte ausfällt. Dafür brauchst du eine **Kopie auf einem anderen Gerät**.

**Von Hand:** Unter **Mehr**, **Alles als ZIP herunterladen**. Die Datei enthält Datenbank und Fotos.

Bewahre Sicherungen geschützt auf. Sie enthalten auch den Telegram-Token und die Geheimnisse der Konten.

### Sicherung vom vServer nach Hause holen

Ein Gerät zu Hause holt sich jede Nacht die neuen Dateien. Der vServer braucht dafür keinen Zugang zu deinem Heimnetz. Diese Schritte machst du **auf dem Gerät zu Hause**:

1. Programm und Skript holen:

   ```bash
   sudo apt install -y rsync
   mkdir -p ~/tooltracker-sicherung
   cd ~/tooltracker-sicherung
   curl -fO https://raw.githubusercontent.com/sebast1992h/tooltracker/main/deploy/sicherung-holen.sh
   chmod +x sicherung-holen.sh
   ```

   Auch auf dem vServer muss `rsync` installiert sein.

2. SSH-Schlüssel anlegen, falls noch keiner da ist, und auf dem vServer hinterlegen. `benutzer` ist dein Anmeldename dort. Lass die Passphrase leer, sonst kann die Sicherung nachts nicht allein laufen:

   ```bash
   ls ~/.ssh/id_ed25519 || ssh-keygen -t ed25519
   ssh-copy-id benutzer@werkzeug.deine-domain.de
   ```

3. Einmal ausprobieren:

   ```bash
   ./sicherung-holen.sh benutzer@werkzeug.deine-domain.de:/opt/tooltracker/data ~/tooltracker-sicherung/daten
   ls daten/backups
   ```

4. Jede Nacht um 4:30 Uhr laufen lassen. `crontab -e` öffnen und diese Zeile anfügen:

   ```
   30 4 * * * $HOME/tooltracker-sicherung/sicherung-holen.sh benutzer@werkzeug.deine-domain.de:/opt/tooltracker/data $HOME/tooltracker-sicherung/daten
   ```

Was auf dem vServer gelöscht wird, bleibt zu Hause erhalten. Datenbank-Kopien werden 90 Tage aufgehoben.

### Wiederherstellen

**Einen früheren Stand der Datenbank** zurückholen, zum Beispiel vom 26. Dezember:

```bash
cd /opt/tooltracker
ls data/backups
docker compose stop
sudo rm -f data/tools.db data/tools.db-wal data/tools.db-shm
sudo cp data/backups/tools-2026-12-26.db data/tools.db
docker compose start
```

**Alles aus einer ZIP-Datei**, auch auf einem neuen Server. Installiere ToolTracker dort wie oben beschrieben, dann:

```bash
sudo apt install -y unzip
cd /opt/tooltracker
docker compose stop
sudo rm -f data/tools.db data/tools.db-wal data/tools.db-shm
sudo unzip -o ~/DATEINAME.zip -d data
docker compose start
```

**Aus der Sicherung zu Hause:** Die neueste Datei aus `daten/backups` als `data/tools.db` einsetzen und `daten/uploads` nach `data/uploads` kopieren.

## Vom Heimnetz auf den vServer umziehen

1. Auf dem vServer die Schritte 1 bis 3 von [Weg B](#weg-b-auf-dem-vserver-mit-eigener-adresse) erledigen, aber **noch nicht starten**.
2. Zu Hause anhalten und die Daten einpacken:

   ```bash
   cd /opt/tooltracker
   docker compose down
   sudo tar czf /tmp/tooltracker-daten.tgz data
   sudo chown "$USER" /tmp/tooltracker-daten.tgz
   scp /tmp/tooltracker-daten.tgz benutzer@IP-DES-VSERVERS:/tmp/
   ```

3. Auf dem vServer auspacken:

   ```bash
   cd /opt/tooltracker
   sudo tar xzf /tmp/tooltracker-daten.tgz
   ls data
   ```

   Hier müssen `tools.db` und `uploads` erscheinen.
4. Weiter mit Schritt 4 von Weg B. Konten, Passwörter und Verleihe sind schon da.
5. Unter **Mehr** das Feld „Öffentliche Adresse“ leeren, damit die neue Adresse aus der `.env` gilt.
6. Klappt alles, lösche die gepackte Datei auf beiden Geräten: `rm -f /tmp/tooltracker-daten.tgz`

Lass die alte Installation aus. Zwei gleichzeitig stören sich, weil immer nur eine den Telegram-Bot abfragen kann. Schon gedruckte Etiketten erkennt der Scanner in der App weiterhin. Die Kamera-App des Handys würde aber noch die alte Adresse öffnen.

## Wenn etwas nicht klappt

Der erste Blick geht ins Protokoll: `docker compose logs --tail 50`

<details>
<summary><b>Die Seite öffnet sich nicht (Heimnetz)</b></summary>

- Ist das Handy im selben WLAN und nicht im Gastnetz?
- Steht `http://` davor und `:8095` dahinter?
- Zeigt `docker compose ps` den Container als `healthy`?
- „port is already allocated“ beim Start: Der Port ist belegt. Trage in der `.env` einen anderen ein, zum Beispiel `PORT=8100`, und starte neu.
</details>

<details>
<summary><b>Zertifikatsfehler oder keine Verbindung (vServer)</b></summary>

Meistens ist die Adresse noch nicht erreichbar. Prüfe der Reihe nach:

1. `nslookup werkzeug.deine-domain.de` zeigt die IP des vServers.
2. Es gibt keinen `AAAA`-Eintrag, der auf einen anderen Server zeigt.
3. Port 80 und 443 sind in der Firewall des Anbieters offen.
4. `DOMAIN` in der `.env` ist richtig geschrieben und ohne `https://`.
5. `docker compose logs caddy` nennt den genauen Grund.

Danach `docker compose restart caddy`. Probiere nicht in kurzer Folge immer wieder, denn die Zertifizierungsstelle sperrt nach mehreren Fehlversuchen für einige Zeit.
</details>

<details>
<summary><b>„Bitte DOMAIN in .env eintragen“</b></summary>

Die Datei `.env` fehlt, oder der Befehl läuft im falschen Ordner. `cd /opt/tooltracker`, dann Schritt 4 von Weg B.
</details>

<details>
<summary><b>Fehler 502 hinter dem eigenen Proxy</b></summary>

Der Proxy erreicht ToolTracker nicht. Läuft er in Docker, müssen beide im selben Netz sein, und das Ziel ist `tooltracker:8000`, nicht `127.0.0.1`. Siehe [Es läuft schon ein Reverse Proxy](#es-läuft-schon-ein-reverse-proxy).
</details>

<details>
<summary><b>„Die Anfrage kam nicht von dieser Seite“</b></summary>

Du hast ToolTracker unter einer anderen Adresse geöffnet, als eingestellt ist, und der Proxy gibt sie nicht weiter. Prüfe `DOMAIN` in der `.env` und das Feld „Öffentliche Adresse“ unter **Mehr**. Bei nginx muss außerdem `proxy_set_header Host $host;` gesetzt sein.
</details>

<details>
<summary><b>Ausgesperrt: Passwort vergessen oder Handy verloren</b></summary>

- Mit einem Notfallcode anmelden, statt mit dem Code aus der App.
- Eine andere Person mit Zugang öffnet **Mehr**, **Personen mit Zugang** und tippt bei dir auf **Neuer Link**.
- Oder auf dem Server einen Link erzeugen. Er gilt eine Stunde:

  ```bash
  docker compose exec tooltracker python -m app.manage personen
  docker compose exec tooltracker python -m app.manage zugang "Dein Name"
  ```

Nach zu vielen Fehlversuchen ist die Anmeldung 15 Minuten gesperrt.
</details>

<details>
<summary><b>Telegram antwortet nicht</b></summary>

- Unter **Mehr**, „Verbindung testen“ zeigt, ob der Token stimmt.
- Jede Person muss ihren Chat unter **Mein Konto** selbst verbinden.
- Läuft irgendwo noch eine zweite Installation mit demselben Bot? Dann bekommt nur eine die Nachrichten.
</details>

<details>
<summary><b>Der Scanner zeigt kein Kamerabild</b></summary>

- Im Heimnetz ohne HTTPS geht nur **Foto auswerten**.
- Hast du die Kamera einmal abgelehnt, erlaube sie in den Einstellungen des Browsers für diese Seite.
</details>

## Alle Einstellungen

Fast alles stellst du in der App unter **Mehr** ein.

<img src="docs/bilder/einstellungen.png" alt="Einstellungen für Erinnerungen, Telegram und Adresse" width="32%">

Diese Werte kommen in die Datei `.env`. Danach `docker compose up -d` ausführen.

| Wert | Standard | Bedeutung |
| :--- | :--- | :--- |
| `DOMAIN` | | Deine Subdomain (nur vServer) |
| `COMPOSE_FILE`, `COMPOSE_PROFILES` | | Wählen den vServer-Betrieb und Caddy, siehe `.env.example` |
| `PROXY_NETWORK` | | Docker-Netz eines vorhandenen Proxys (nur vServer) |
| `DATA_PATH` | `./data` | Ordner für Datenbank, Fotos und Sicherungen |
| `PORT` | `8095` | Port im Heimnetz (nur Heimnetz) |
| `PUBLIC_URL` | | Adresse für Etiketten und Einladungen (nur Heimnetz). Ein Eintrag unter **Mehr** hat Vorrang |
| `REQUIRE_2FA` | `true` | `false` macht den zweiten Faktor freiwillig (nur Heimnetz) |
| `SETUP_CODE` | zufällig | Eigener Einrichtungscode |
| `COUNTRY_CODE` | `49` | Landesvorwahl für WhatsApp und SMS |
| `TZ` | `Europe/Berlin` | Zeitzone |

## Für Bastler

<details>
<summary><b>Kennzahlen abfragen (API)</b></summary>

Erzeuge unter **Mehr**, „Andere Systeme“ einen Schlüssel. `/api/summary` liefert Kennzahlen und offene Verleihe als JSON:

```bash
curl -H "Authorization: Bearer DEIN_SCHLÜSSEL" https://werkzeug.deine-domain.de/api/summary
```

Mit demselben Schlüssel verschickt `POST /reminders/test` alle fälligen Erinnerungen sofort.
</details>

<details>
<summary><b>Webhook</b></summary>

Ist unter **Mehr** eine Webhook-Adresse hinterlegt, schickt ToolTracker bei jedem Ereignis einen `POST` mit `{"event": …, "timestamp": …, "loan": {…}}`.

| Ereignis | Wann |
| :--- | :--- |
| `loan_created` | verliehen, reserviert, weitergegeben oder Rückgabe rückgängig gemacht |
| `loan_returned` | zurückgegeben oder weitergegeben |
| `loan_canceled` | Reservierung storniert |
| `reminder_due` | Erinnerung zugestellt |

Geräte im Heimnetz erreicht ein vServer nicht ohne Weiteres.
</details>

<details>
<summary><b>Entwickeln</b></summary>

FastAPI, Jinja2 und SQLite, ohne Build-Schritt.

```bash
pip install -r requirements-dev.txt
python -m pytest
DATA_DIR=./data uvicorn app.main:app --reload
```

Neue Datenbankfelder kommen als weitere Funktion in `MIGRATIONS` in `app/db.py` dazu. Die Befehle dieser Anleitung für Heimnetz und vServer werden in `.github/workflows/tests.yml` bei jedem Push ausgeführt.
</details>

Der QR-Leser im Scanner ist [jsQR](https://github.com/cozmo/jsQR) (Apache-2.0), wenn der Browser keinen eigenen mitbringt.
