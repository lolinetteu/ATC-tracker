"""Réception AM pour une clé RTL2832U, via les outils rtl-sdr."""

import csv
import shutil
import subprocess
import sys
from array import array
from collections import deque
from math import cos, hypot, isfinite, log10, pi, sin
from threading import Event, Lock, Thread


class ReceiverError(RuntimeError):
    """Le périphérique ou un outil de réception est indisponible."""


def relative_level(db, floor, ceiling):
    return round(100 * min(1, max(0, (db - floor) / (ceiling - floor))))


def spectrum_levels(output, carriers, spacing):
    bins = []
    for row in csv.reader(output.splitlines()):
        low, high, step = map(float, row[2:5])
        for index, value in enumerate(row[6:]):
            hz = low + index * step
            if hz < high:
                db = float(value)
                if isfinite(db):
                    bins.append((hz, db))
    if not bins:
        raise ReceiverError("Le balayage RTL-SDR n’a retourné aucune mesure.")
    return [
        relative_level(max((db for hz, db in bins if abs(hz - carrier) < spacing / 2),
                           default=-55), -55, -15)
        for carrier in carriers
    ]


class IQLowPass:
    """Passe-bas Butterworth d’ordre 4 sur le canal complexe centré à 0 Hz."""

    def __init__(self, rate, cutoff):
        omega = 2 * pi * cutoff / rate
        cosine = cos(omega)
        self.sections = []
        # Les deux facteurs Q donnent ensemble une réponse Butterworth.
        for q in (0.5411961, 1.3065630):
            alpha = sin(omega) / (2 * q)
            a0 = 1 + alpha
            b0 = (1 - cosine) / (2 * a0)
            self.sections.append((b0, 2 * b0, -2 * cosine / a0, (1 - alpha) / a0))
        self.state = [(0j, 0j), (0j, 0j)]

    def envelope(self, iq):
        samples = list(map(complex, iq[::2], iq[1::2]))
        for section, (b0, b1, a1, a2) in enumerate(self.sections):
            z1, z2 = self.state[section]
            for index, value in enumerate(samples):
                filtered = b0 * value + z1
                z1 = b1 * value - a1 * filtered + z2
                z2 = b0 * value - a2 * filtered
                samples[index] = filtered
            self.state[section] = z1, z2
        return list(map(abs, samples))


class RtlReceiver:
    kind = "rtl-sdr"
    gain_steps = (
        0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7,
        16.6, 19.7, 20.7, 22.9, 25.4, 28.0, 29.7, 32.8, 33.8, 36.4,
        37.2, 38.6, 40.2, 42.1, 43.4, 43.9, 44.5, 48.0, 49.6,
    )

    def __init__(self, device, gain, ppm, audio_device, if_cutoff=0):
        for command in ("rtl_fm", "rtl_power") + (("aplay",) if audio_device else ()):
            if not shutil.which(command):
                raise ReceiverError("Commande introuvable : " + command)
        self.options = ["-d", device, "-p", str(ppm)]
        self.initial_gain = gain
        self.audio_device = audio_device
        self.if_cutoff = if_cutoff
        self.volume = 60
        self.squelch = 35
        self.level = 0
        self.tuning = None
        self.capture = self.player = self.worker = None
        self.audio_lock = Lock()
        self.audio_blocks = deque(maxlen=6)
        self.audio_sequence = 0
        self.audio_generation = 0

    def close(self):
        for process in (self.capture, self.player):
            if process is not None and process.poll() is None:
                process.terminate()
        for process in (self.capture, self.player):
            if process is None:
                continue
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if self.worker is not None:
            self.worker.join()
        if self.capture is not None:
            self.capture.stdout.close()
        if self.player is not None:
            try:
                self.player.stdin.close()
            except BrokenPipeError:
                pass
        self.capture = self.player = self.worker = None

    def tuner_options(self, gain):
        if gain is None:
            return self.options
        return [*self.options, "-g", str(gain)]

    def tune(self, carrier, spacing_hz, gain):
        target = (carrier, spacing_hz, gain)
        previous = self.tuning
        if previous == target and self.healthy():
            return
        self.close()
        try:
            self.start(*target)
        except ReceiverError:
            if previous is not None and previous != target:
                self.start(*previous)
            raise
        self.tuning = target

    def start(self, carrier, spacing_hz, gain):
        rate = 12000 if spacing_hz == 8333 else 24000
        channel_filter = IQLowPass(rate, self.if_cutoff) if self.if_cutoff else None
        self.level = 0
        with self.audio_lock:
            self.audio_blocks.clear()
            self.audio_generation += 1
            self.audio_rate = rate
        ready = Event()
        try:
            if self.audio_device:
                self.player = subprocess.Popen(
                    ["aplay", "-q", "-D", self.audio_device, "-t", "raw",
                     "-f", "S16_LE", "-c", "1", "-r", str(rate)],
                    stdin=subprocess.PIPE,
                )
            self.capture = subprocess.Popen(
                ["rtl_fm", *self.tuner_options(gain), "-f", str(carrier), "-M", "raw",
                 "-F", "9", "-s", str(rate), "-"],
                stdout=subprocess.PIPE,
            )
            self.worker = Thread(target=self.receive, args=(ready, channel_filter), daemon=True)
            self.worker.start()
            if ready.wait(timeout=4) and self.healthy():
                return
        except OSError as error:
            self.close()
            raise ReceiverError(str(error)) from error
        self.close()
        raise ReceiverError("Aucun flux RTL-SDR. Vérifie la clé, les droits USB et le journal.")

    def healthy(self):
        return (self.capture is not None and self.capture.poll() is None
                and self.worker is not None and self.worker.is_alive()
                and (self.player is None or self.player.poll() is None))

    def receive(self, ready, channel_filter):
        dc = 0.0
        try:
            while True:
                block = self.capture.stdout.read(4096)
                if len(block) != 4096:
                    return
                iq = array("h", block)  # rtl_fm émet dans l’ordre natif du Pi.
                envelope = list(map(hypot, iq[::2], iq[1::2]))
                # Garder le réglage du squelch indépendant du filtre d’écoute.
                mean = sum(envelope) / len(envelope)
                db = 20 * log10(max(mean, 0.01) / 128)
                self.level = relative_level(db, -42, -8)
                volume = self.volume * 1.6 if self.level >= self.squelch else 0
                audio_envelope = channel_filter.envelope(iq) if channel_filter else envelope
                pcm = array("h")
                for magnitude in audio_envelope:
                    dc += 0.03 * (magnitude - dc)
                    sample = int((magnitude - dc) * volume)
                    pcm.append(max(-32768, min(32767, sample)))
                if sys.byteorder == "big":
                    pcm.byteswap()
                data = pcm.tobytes()
                with self.audio_lock:
                    self.audio_sequence += 1
                    self.audio_blocks.append((self.audio_sequence, data))
                if self.player is not None:
                    self.player.stdin.write(data)
                    self.player.stdin.flush()
                ready.set()
        except OSError:
            return

    def audio_since(self, sequence):
        if not self.healthy():
            raise ReceiverError("Le flux audio RTL-SDR est interrompu.")
        with self.audio_lock:
            if sequence is None or sequence > self.audio_sequence:
                sequence = self.audio_sequence - 1
            payload = b"".join(data for index, data in self.audio_blocks if index > sequence)
            return self.audio_rate, self.audio_sequence, self.audio_generation, payload

    def set_volume(self, value):
        self.volume = value

    def set_squelch(self, value):
        self.squelch = value

    def measure(self, carrier, spacing_hz):
        if not self.healthy():
            raise ReceiverError("Le flux RTL-SDR est interrompu. Réaccorde le canal ou redémarre le service.")
        return self.level

    def scan(self, carriers, spacing_hz):
        self.close()
        try:
            output = subprocess.run(
                ["rtl_power", *self.tuner_options(self.tuning[2]), "-f",
                 "{}:{}:{}".format(carriers[0] - spacing_hz, carriers[-1] + spacing_hz,
                                   spacing_hz // 4),
                 "-i", "1", "-1", "-"],
                stdout=subprocess.PIPE, text=True, check=True, timeout=12,
            ).stdout
            return spectrum_levels(output, carriers, spacing_hz)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ReceiverError("Échec du balayage RTL-SDR. Consulte le journal.") from error
        finally:
            self.start(*self.tuning)
