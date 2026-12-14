"""Favoris persistants, partagés entre les navigateurs du même serveur."""

import sqlite3

from radio import CHANNELS


class Favorites:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.database = sqlite3.connect(str(path))
        with self.database:
            self.database.execute("""
                CREATE TABLE IF NOT EXISTS favorites (
                    channel INTEGER PRIMARY KEY,
                    mode INTEGER NOT NULL,
                    name TEXT NOT NULL
                )
            """)

    def close(self):
        self.database.close()

    def list(self):
        rows = self.database.execute(
            "SELECT channel, mode, name FROM favorites ORDER BY channel"
        )
        return [dict(channel=channel, mode=mode, name=name) for channel, mode, name in rows]

    @staticmethod
    def validate(entry):
        if not isinstance(entry, dict):
            raise ValueError("Favori invalide.")
        channel, mode, name = (entry.get(key) for key in ("channel", "mode", "name"))
        if type(channel) is not int or type(mode) is not int or channel not in CHANNELS.get(mode, ()):
            raise ValueError("Canal du favori invalide.")
        if not isinstance(name, str) or not name.strip() or len(name) > 160:
            raise ValueError("Nom du favori invalide.")
        try:
            name.encode("utf-8")
        except UnicodeError:
            raise ValueError("Nom du favori invalide.") from None
        return channel, mode, name.strip()

    def update(self, change):
        if not isinstance(change, dict):
            raise ValueError("Modification de favoris invalide.")
        action = change.get("action")
        with self.database:
            if action == "save":
                self.database.execute(
                    "INSERT OR REPLACE INTO favorites VALUES (?, ?, ?)",
                    self.validate(change.get("favorite")),
                )
            elif action == "remove":
                channel = change.get("channel")
                if type(channel) is not int or not 118000 <= channel < 137000:
                    raise ValueError("Canal du favori invalide.")
                self.database.execute("DELETE FROM favorites WHERE channel = ?", (channel,))
            elif action == "import":
                entries = change.get("favorites")
                if not isinstance(entries, list):
                    raise ValueError("Liste de favoris invalide.")
                self.database.executemany(
                    "INSERT OR IGNORE INTO favorites VALUES (?, ?, ?)",
                    map(self.validate, entries),
                )
            else:
                raise ValueError("Modification de favoris inconnue.")
        return self.list()
