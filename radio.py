"""Logique des canaux et simulateur, indépendants du récepteur physique."""

from bisect import bisect_left, bisect_right

SPACING_HZ = {25: 25000, 8: 8333}
CHANNELS = {
    mode: tuple(base + offset for base in range(118000, 137000, 25)
                for offset in ((0,) if mode == 25 else (5, 10, 15)))
    for mode in SPACING_HZ
}
ALL_CHANNELS = frozenset(CHANNELS[25] + CHANNELS[8])


def carrier_hz(channel):
    """Le désignateur de canal est stocké en millièmes de MHz."""
    base, offset = divmod(channel, 25)
    return base * 25000 + {0: 0, 5: 0, 10: 8333, 15: 16667}[offset]


def nearest(channel, mode):
    channels = CHANNELS[mode]
    index = min(bisect_left(channels, channel), len(channels) - 1)
    if index and channel - channels[index - 1] <= channels[index] - channel:
        index -= 1
    return channels[index]


class SimulatedReceiver:
    """Surface que le futur adaptateur devra implémenter."""

    kind = "simulation"

    def close(self):
        pass

    def scan(self, carriers, spacing_hz):
        return [self.measure(carrier, spacing_hz) for carrier in carriers]

    def tune(self, carrier, spacing_hz):
        pass

    def set_volume(self, value):
        pass

    def set_squelch(self, value):
        pass

    def measure(self, carrier, spacing_hz):
        """Mesure simulée de 0 à 100, sans changer l'accord courant."""
        signals = {118000000: 74, 118025000: 48, 118050000: 91,
                   118075000: 24, 118108333: 65}
        return signals.get(carrier, 0)


class Radio:
    def __init__(self, receiver, names):
        self.receiver = receiver
        self.names = names
        self.state = dict(channel=CHANNELS[8][0], mode=8, volume=60, squelch=35, monitor=False)
        self.configure(self.state)

    def describe(self, channel):
        names = self.names.get(str(channel), [])
        return dict(channel=channel, hz=carrier_hz(channel),
                    name=names[0] if len(names) == 1 else "", names=names)

    def status(self):
        channel = self.describe(self.state["channel"])
        level = self.receiver.measure(channel["hz"], SPACING_HZ[self.state["mode"]])
        squelch_open = self.passes_squelch(level)
        return {**self.state, **channel, "squelch_open": squelch_open,
                "listening": squelch_open or self.state["monitor"],
                "receiver": self.receiver.kind}

    def passes_squelch(self, level):
        return level > 0 and level >= self.state["squelch"]

    def configure(self, changes):
        if not isinstance(changes, dict) or changes.keys() - self.state.keys():
            raise ValueError("Réglages inconnus.")
        for key, value in changes.items():
            if key == "monitor":
                if type(value) is not bool:
                    raise ValueError("L’écoute forcée doit être activée ou désactivée.")
            elif type(value) is not int:
                raise ValueError("Les réglages doivent être des entiers.")
        updated = dict(self.state, **changes)
        mode = updated["mode"]
        if mode not in SPACING_HZ:
            raise ValueError("Espacement inconnu.")
        if "mode" in changes and "channel" not in changes:
            updated["channel"] = nearest(updated["channel"], mode)
        if updated["channel"] not in CHANNELS[mode]:
            raise ValueError("Canal indisponible pour cet espacement.")
        if any(not 0 <= updated[key] <= 100 for key in ("volume", "squelch")):
            raise ValueError("Volume et squelch doivent être compris entre 0 et 100.")
        if changes.keys() & {"channel", "mode"}:
            self.receiver.tune(carrier_hz(updated["channel"]), SPACING_HZ[mode])
        if "volume" in changes:
            self.receiver.set_volume(updated["volume"])
        if changes.keys() & {"squelch", "monitor"}:
            self.receiver.set_squelch(0 if updated["monitor"] else updated["squelch"])
        self.state = updated
        return self.status()

    def scan(self, radius):
        if not 25 <= radius <= 2000:
            raise ValueError("Le rayon doit être compris entre 25 et 2 000 kHz.")
        channel, mode = self.state["channel"], self.state["mode"]
        channels = CHANNELS[mode]
        center = carrier_hz(channel)
        carriers = tuple(map(carrier_hz, channels))
        start = bisect_left(carriers, center - radius * 1000)
        end = bisect_right(carriers, center + radius * 1000)
        results = []
        levels = self.receiver.scan(carriers[start:end], SPACING_HZ[mode])
        for candidate, level in zip(channels[start:end], levels):
            if self.passes_squelch(level):
                results.append(dict(self.describe(candidate), level=level))
        return results
