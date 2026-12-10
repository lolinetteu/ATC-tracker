"""Génère le catalogue France à partir des deux exports CSV OurAirports."""

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radio import ALL_CHANNELS


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def import_catalogue(airports_path, frequencies_path):
    airports = {
        row["id"]: row for row in rows(airports_path)
        if row["iso_country"] == "FR" and row["type"] != "closed"
    }
    names = defaultdict(set)
    for row in rows(frequencies_path):
        airport = airports.get(row["airport_ref"])
        if airport is None:
            continue
        try:
            channel = Decimal(row["frequency_mhz"]) * 1000
        except InvalidOperation:
            continue
        if not channel.is_finite() or channel not in ALL_CHANNELS:
            continue
        service = row["description"].strip() or row["type"].strip()
        label = "{} ({})".format(airport["name"], airport["ident"])
        if service:
            label += " · " + service
        names[int(channel)].add(label)
    return {str(channel): sorted(names[channel]) for channel in sorted(names)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("airports", type=Path)
    parser.add_argument("frequencies", type=Path)
    args = parser.parse_args()
    catalogue = import_catalogue(args.airports, args.frequencies)
    if not catalogue:
        parser.error("Aucun canal français valide trouvé.")
    print(json.dumps(catalogue, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
