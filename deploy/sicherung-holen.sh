#!/bin/sh
# Holt die Sicherung vom vServer nach Hause. Läuft auf dem Server zu Hause, z. B. per cron:
#   30 4 * * * /opt/tooltracker/sicherung-holen.sh benutzer@werkzeug.deine-domain.de:/opt/tooltracker/data /srv/sicherung/tooltracker
# Der vServer braucht dafür keinen Zugang zum Heimnetz.
set -eu

if [ $# -ne 2 ]; then
  echo "Aufruf: $0 <benutzer@server:/pfad/zu/data> <zielordner>" >&2
  exit 2
fi
source=${1%/}
target=${2%/}
mkdir -p "$target/backups" "$target/uploads"

# Ohne --delete: Was auf dem vServer verschwindet, bleibt zu Hause erhalten.
rsync -a --include='tools-*.db' --exclude='*' "$source/backups/" "$target/backups/"
rsync -a --exclude='thumbs/' "$source/uploads/" "$target/uploads/"

# Kommt nichts Neues mehr an, soll cron eine Mail schicken.
if [ -z "$(find "$target/backups" -name 'tools-*.db' -mtime -2)" ]; then
  echo "ToolTracker: Die neueste Sicherung ist älter als zwei Tage." >&2
  exit 1
fi

# Datenbank-Kopien der letzten 90 Tage behalten.
find "$target/backups" -name 'tools-*.db' -mtime +90 -exec rm -f {} +
