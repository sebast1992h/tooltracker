"""Notfallhilfe auf dem Server.

docker compose exec tooltracker python -m app.manage personen
docker compose exec tooltracker python -m app.manage zugang "Sebastian"
"""
import sys

from . import auth, config
from .db import get_db, get_settings, init_db


def main(args: list[str]) -> int:
    init_db()
    with get_db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY name").fetchall()
    if args == ["personen"]:
        for u in users:
            print(u["name"], "(gesperrt)" if u["disabled_at"] else "")
        return 0
    if len(args) == 2 and args[0] == "zugang":
        user = next((u for u in users if u["name"].casefold() == args[1].casefold()), None)
        if not user:
            print("Diese Person gibt es nicht.")
            return 1
        token = auth.create_invite(user["id"], days=1 / 24)
        print("Diesen Link innerhalb einer Stunde öffnen und ein neues Passwort setzen:")
        print(f"{get_settings().get('public_url') or config.PUBLIC_URL or 'http://<ADRESSE>'}/invite/{token}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
