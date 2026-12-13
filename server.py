"""Serveur local ATC-tracker. Démarrage avec python3 server.py."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from radio import ALL_CHANNELS, CHANNELS, Radio, SimulatedReceiver

from rtl_receiver import ReceiverError, RtlReceiver

ROOT = Path(__file__).resolve().parent
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def json(self, value, status=200):
        self.send_content(status, "application/json", json.dumps(value).encode("utf-8"))

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in STATIC:
            filename, content_type = STATIC[url.path]
            self.send_content(200, content_type, (ROOT / "static" / filename).read_bytes())
        elif url.path == "/api/radio":
            try:
                self.json(self.server.radio.status())
            except ReceiverError as error:
                self.json({"error": str(error)}, 503)
        elif url.path == "/api/channels":
            self.json(CHANNELS)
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

    def do_POST(self):
        if self.path != "/api/radio":
            self.json({"error": "Page introuvable."}, 404)
            return
        if self.headers.get_content_type() != "application/json":
            self.json({"error": "Le format attendu est JSON."}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Taille de requête invalide.")
            try:
                changes = json.loads(self.rfile.read(length))
            except (UnicodeError, json.JSONDecodeError):
                raise ValueError("Corps JSON invalide.") from None
            self.json(self.server.radio.configure(changes))
        except ValueError as error:
            self.json({"error": str(error)}, 400)
        except ReceiverError as error:
            self.json({"error": str(error)}, 503)

    def setup(self):
        super().setup()
        self.connection.settimeout(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--catalogue", type=Path, default=ROOT / "canaux-france.json")
    parser.add_argument("--receiver", choices=("simulation", "rtl-sdr"), default="simulation")
    parser.add_argument("--sdr-device", default="0")
    parser.add_argument("--sdr-gain", type=float)
    parser.add_argument("--sdr-ppm", type=int, default=0)
    parser.add_argument("--sdr-audio-device", help="Périphérique ALSA, par exemple default.")
    args = parser.parse_args()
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
    with HTTPServer((args.host, args.port), Handler) as server:
        try:
            receiver = (RtlReceiver(args.sdr_device, args.sdr_gain, args.sdr_ppm,
                                    args.sdr_audio_device)
                        if args.receiver == "rtl-sdr" else SimulatedReceiver())
        except ReceiverError as error:
            parser.exit(1, str(error) + "\n")
        try:
            server.radio = Radio(receiver, names)
            print("ATC-tracker disponible sur le port {}".format(args.port), flush=True)
            server.serve_forever()
        except ReceiverError as error:
            parser.exit(1, str(error) + "\n")
        except KeyboardInterrupt:
            pass
        finally:
            receiver.close()


if __name__ == "__main__":
    main()
