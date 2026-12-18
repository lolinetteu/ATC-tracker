"""Installe une archive GitHub sur le Pi et vérifie le redémarrage."""

import argparse
import fcntl
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener
from zipfile import BadZipFile, ZipFile


SERVICE = "atc-tracker.service"
REQUIRED = {
    "server.py", "radio.py", "rtl_receiver.py", "canaux-france.json",
    "static/index.html", "static/app.js", "static/noise-reducer.js", "static/style.css",
}


def stage_archive(archive, directory):
    with ZipFile(archive) as source:
        entries = source.infolist()
        paths = [PurePosixPath(entry.filename) for entry in entries]
        roots = {path.parts[0] for path in paths if path.parts}
        if len(roots) != 1 or any(
            not path.parts or path.is_absolute() or ".." in path.parts
            or stat.S_ISLNK(entry.external_attr >> 16)
            for entry, path in zip(entries, paths)
        ):
            raise ValueError("L’archive doit contenir un seul dossier de projet.")
        source.extractall(directory)
    project = directory / roots.pop()
    if not all((project / filename).is_file() for filename in REQUIRED):
        raise ValueError("L’archive ne contient pas une version RTL-SDR complète d’ATC-tracker.")
    for filename in ("server.py", "radio.py", "rtl_receiver.py"):
        path = project / filename
        compile(path.read_bytes(), str(path), "exec")
    return project


def service(action):
    subprocess.run(["systemctl", "--user", action, SERVICE], check=True)


def wait_for_radio(allow_offline=False):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            try:
                response = opener.open("http://127.0.0.1:3000/api/radio", timeout=1)
            except HTTPError as error:
                response = error
            with response:
                data = json.load(response)
                if not isinstance(data, dict):
                    raise ValueError("Réponse inattendue de l’API radio.")
                ready = response.code == 200 and data.get("receiver") == "rtl-sdr"
                # Attendre qu'une tentative d'ouverture ait vraiment échoué.
                waiting = response.code == 503 and data.get("status") == "waiting-for-receiver"
                if ready or (allow_offline and waiting):
                    service("is-active")
                    return ready
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
        time.sleep(0.5)
    raise RuntimeError("ATC-tracker ne répond pas en RTL-SDR sur le port 3000.")


def update(archive, installed, allow_offline=False):
    if not (installed / "server.py").is_file() or installed.is_symlink():
        raise ValueError("Installation existante introuvable dans " + str(installed))
    workspace = Path(tempfile.mkdtemp(prefix=".atc-tracker-update-", dir=installed.parent))
    previous = workspace / "previous"
    try:
        project = stage_archive(archive, workspace / "archive")
        prepared = workspace / "prepared"
        # Conserver les fichiers locaux, par exemple un catalogue personnalisé.
        shutil.copytree(installed, prepared, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        for path in sorted(project.rglob("*"), key=lambda entry: len(entry.parts)):
            target = prepared / path.relative_to(project)
            if target.is_symlink():
                target.unlink()
            if path.is_dir():
                target.mkdir(exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        service("stop")
        try:
            installed.rename(previous)
            prepared.rename(installed)
            service("start")
            ready = wait_for_radio(allow_offline)
        except (Exception, KeyboardInterrupt):
            if previous.exists():
                service("stop")
                if installed.exists():
                    installed.rename(workspace / "failed")
                previous.rename(installed)
            service("start")
            print("Installation précédente restaurée.", file=sys.stderr)
            raise
        shutil.rmtree(previous)
        return ready
    finally:
        if previous.exists():
            print("Sauvegarde conservée dans " + str(previous), file=sys.stderr)
        else:
            shutil.rmtree(workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-offline", action="store_true",
                        help="Accepter le démarrage du serveur en attente de la clé RTL-SDR.")
    parser.add_argument("archive", nargs="?", type=Path,
                        default=Path.home() / "ATC-tracker-main.zip")
    args = parser.parse_args()
    home = Path.home()
    try:
        with (home / ".atc-tracker-update.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ready = update(args.archive.expanduser(), home / "ATC-tracker", args.allow_offline)
    except (OSError, ValueError, SyntaxError, RuntimeError, BadZipFile,
            subprocess.CalledProcessError, KeyboardInterrupt) as error:
        parser.exit(1, "Mise à jour interrompue : {}\n"
                    "Journal : journalctl --user -u atc-tracker.service -n 40\n".format(error))
    if ready:
        print("ATC-tracker est à jour et répond en RTL-SDR sur le port 3000.")
    else:
        print("ATC-tracker est à jour. Page disponible sur le port 3000, en attente de la clé RTL-SDR.")


if __name__ == "__main__":
    main()
