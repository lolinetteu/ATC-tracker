"""Serveur local ATC-tracker. Démarrage avec python3 server.py."""

import argparse
import json
import os
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from math import isfinite
from pathlib import Path
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

from favorites import Favorites
from radio import ALL_CHANNELS, CHANNELS, Radio

from rtl_receiver import ReceiverError, RtlReceiver

ROOT = Path(__file__).resolve().parent
STATIC = {
    "/": ("index.html", "text/html"),
    "/noise-reducer.js": ("noise-reducer.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


class RadioServer(HTTPServer):
    """Garder HTTP disponible pendant l'ouverture du récepteur USB."""

    def __init__(self, address, receiver, names):
        self.receiver = receiver
        self.names = names
        self.radio = None
        self.connector = None
        self.waiting = False
        self.stopping = Event()
        super().__init__(address, Handler)

    def service_actions(self):
        # HTTPServer appelle cette méthode entre les requêtes. La reconnexion
        # ne peut donc pas prendre la clé pendant un accord ou un balayage.
        if self.connector is not None and self.connector.is_alive():
            return
        if self.radio is not None and self.receiver.healthy():
            return
        previous = self.radio
        self.radio = None
        self.connector = Thread(target=self.connect_radio, args=(previous,), daemon=True)
        self.connector.start()

    def connect_radio(self, previous):
        while not self.stopping.is_set():
            try:
                if previous is None:
                    radio = Radio(self.receiver, self.names)
                else:
                    previous.configure(previous.state)
                    radio = previous
            except ReceiverError as error:
                if not self.waiting:
                    print(str(error), file=sys.stderr, flush=True)
                self.waiting = True
                self.stopping.wait(5)
                continue
            self.waiting = False
            self.radio = radio
            print("Récepteur RTL-SDR prêt.", flush=True)
            return

    def server_close(self):
        self.stopping.set()
        if self.connector is not None:
            self.connector.join()
        self.receiver.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Éviter les traces répétitives de lecture audio et d'attente de la clé.
        path = urlsplit(getattr(self, "path", "")).path
        if code == 200 and path == "/api/audio":
            return
        if code == 503 and self.server.radio is None and path in ("/api/audio", "/api/radio"):
            return
        super().log_request(code, size)

    def send_content(self, status, content_type, payload, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in headers:
            self.send_header(key, str(value))
        self.end_headers()
        self.wfile.write(payload)

    def json(self, value, status=200):
        self.send_content(status, "application/json; charset=utf-8", json.dumps(value).encode("utf-8"))

    def radio_available(self):
        if self.server.radio is not None:
            return True
        if self.server.waiting:
            message = "Récepteur RTL-SDR indisponible. Vérifie la clé USB. Nouvelle tentative automatique."
            status = "waiting-for-receiver"
        else:
            message = "Connexion au récepteur RTL-SDR en cours…"
            status = "connecting"
        self.json({"error": message, "status": status}, 503)
        return False

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ("/api/radio", "/api/audio", "/api/scan") and not self.radio_available():
            return
        if url.path in STATIC:
            filename, content_type = STATIC[url.path]
            self.send_content(200, content_type + "; charset=utf-8", (ROOT / "static" / filename).read_bytes())
        elif url.path == "/api/radio":
            try:
                self.json(self.server.radio.status())
            except ReceiverError as error:
                self.json({"error": str(error)}, 503)
        elif url.path == "/api/channels":
            self.json(CHANNELS)
        elif url.path == "/api/favorites":
            try:
                self.json(self.server.favorites.list())
            except sqlite3.Error:
                self.json({"error": "Impossible de lire les favoris sur le Pi."}, 503)
        elif url.path == "/api/audio":
            self.send_audio(url.query)
        elif url.path == "/api/scan":
            try:
                radius = int(parse_qs(url.query).get("radius", ["100"])[0])
                self.json(self.server.radio.scan(radius))
            except ValueError:
                self.json({"error": "Rayon invalide (25 à 2 000 kHz)."}, 400)
            except ReceiverError as error:
                self.json({"error": str(error)}, 503)
        else:
            self.json({"error": "Page introuvable."}, 404)

    def send_audio(self, query):
        receiver = self.server.radio.receiver
        try:
            params = parse_qs(query)
            values = params.get("after")
            sequence = int(values[0]) if values else None
            if sequence is not None and sequence < 0:
                raise ValueError
        except ValueError:
            self.json({"error": "Position audio invalide."}, 400)
            return
        audio_format = params.get("format", ["pcm"])[0]
        if audio_format not in ("pcm", "iq"):
            self.json({"error": "Format audio inconnu."}, 400)
            return
        try:
            rate, sequence, generation, payload = receiver.audio_since(sequence, iq=audio_format == "iq")
        except ReceiverError as error:
            self.json({"error": str(error)}, 503)
            return
        self.send_content(200, "application/octet-stream", payload, (
            ("X-Audio-Rate", rate), ("X-Audio-Sequence", sequence),
            ("X-Audio-Generation", generation), ("X-Audio-Format", audio_format),
        ))

    def do_POST(self):
        if self.path not in ("/api/radio", "/api/favorites"):
            self.json({"error": "Page introuvable."}, 404)
            return
        if self.headers.get_content_type() != "application/json":
            self.json({"error": "Le format attendu est JSON."}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 2048 if self.path == "/api/radio" else 4 * 1024 * 1024
            if not 0 < length <= limit:
                raise ValueError("Taille de requête invalide.")
            try:
                changes = json.loads(self.rfile.read(length))
            except (UnicodeError, json.JSONDecodeError):
                raise ValueError("Corps JSON invalide.") from None
            if self.path == "/api/radio":
                if self.radio_available():
                    self.json(self.server.radio.configure(changes))
            else:
                self.json(self.server.favorites.update(changes))
        except ValueError as error:
            self.json({"error": str(error)}, 400)
        except ReceiverError as error:
            self.json({"error": str(error)}, 503)
        except sqlite3.Error:
            self.json({"error": "Impossible d’enregistrer les favoris sur le Pi."}, 503)

    def setup(self):
        super().setup()
        self.connection.settimeout(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--catalogue", type=Path, default=ROOT / "canaux-france.json")
    parser.add_argument("--receiver", choices=("rtl-sdr",), help=argparse.SUPPRESS)
    parser.add_argument("--sdr-device", default="0")
    parser.add_argument("--sdr-gain", type=float)
    parser.add_argument("--sdr-ppm", type=int, default=0)
    parser.add_argument("--sdr-low-cpu", action="store_true",
                        help="Utiliser la décimation simple de rtl_fm.")
    parser.add_argument("--sdr-if-cutoff", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--sdr-audio-device", help="Périphérique ALSA, par exemple default.")
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    parser.add_argument("--favorites-db", type=Path,
                        default=data_home / "atc-tracker" / "favorites.sqlite3")
    args = parser.parse_args()
    if args.sdr_gain is not None and not isfinite(args.sdr_gain):
        parser.error("--sdr-gain doit être une valeur finie en dB.")
    if args.sdr_if_cutoff:
        print("Option --sdr-if-cutoff ignorée : le filtre I/Q a été retiré.", file=sys.stderr)
    valid_keys = {str(channel) for channel in ALL_CHANNELS}
    try:
        names = json.loads(args.catalogue.read_text(encoding="utf-8"))
        if not isinstance(names, dict):
            raise ValueError("Le catalogue doit être un objet JSON.")
        for key, entries in names.items():
            if isinstance(entries, str):
                entries = [entries] if entries.strip() else []
            if key not in valid_keys or not isinstance(entries, list) or any(
                not isinstance(name, str) or not name.strip() for name in entries
            ):
                raise ValueError("Entrée de catalogue invalide : {}".format(key))
            names[key] = entries
    except (OSError, ValueError) as error:
        parser.error(str(error))
    try:
        receiver = RtlReceiver(args.sdr_device, args.sdr_gain, args.sdr_ppm,
                               args.sdr_audio_device, low_cpu=args.sdr_low_cpu)
    except ReceiverError as error:
        parser.exit(1, str(error) + "\n")
    with RadioServer((args.host, args.port), receiver, names) as server:
        try:
            server.favorites = Favorites(args.favorites_db.expanduser())
            server.service_actions()
            print("ATC-tracker disponible sur le port {}".format(args.port), flush=True)
            server.serve_forever()
        except (OSError, sqlite3.Error) as error:
            parser.exit(1, str(error) + "\n")
        except KeyboardInterrupt:
            pass
        finally:
            if hasattr(server, "favorites"):
                server.favorites.close()


if __name__ == "__main__":
    main()
