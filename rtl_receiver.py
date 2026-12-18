"""Réception AM pour une clé RTL2832U, via les outils rtl-sdr."""

import csv
import shutil
import struct
import subprocess
import sys
from array import array
from collections import deque
from math import hypot, isfinite, log10
from threading import Event, Lock, Thread
from time import monotonic

IQ_BLOCK_BYTES = 1024 * 4  # 1 024 paires I/Q de deux entiers signés de 16 bits.
STREAM_TIMEOUT = 5  # secondes sans bloc I/Q, même lorsque le squelch est fermé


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


class RtlReceiver:
    kind = "rtl-sdr"
    gain_steps = (
        0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7,
        16.6, 19.7, 20.7, 22.9, 25.4, 28.0, 29.7, 32.8, 33.8, 36.4,
        37.2, 38.6, 40.2, 42.1, 43.4, 43.9, 44.5, 48.0, 49.6,
    )

    def __init__(self, device, gain, ppm, audio_device, low_cpu=False):
        for command in ("rtl_fm", "rtl_power") + (("aplay",) if audio_device else ()):
            if not shutil.which(command):
                raise ReceiverError("Commande introuvable : " + command)
        self.options = ["-d", device, "-p", str(ppm)]
        self.initial_gain = gain
        self.audio_device = audio_device
        self.low_cpu = low_cpu
        self.volume = 60
        self.squelch = 35
        self.level = 0
        self.tuning = None
        self.capture = self.player = self.worker = None
        self.audio_lock = Lock()
        # Au moins une seconde d'audio à 24 kHz pour absorber les retards réseau.
        self.audio_blocks = deque(maxlen=24)
        self.audio_sequence = 0
        self.audio_generation = 0
        self.last_block = None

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
        decimation = ["-F", "9"]
        input_scale = 1
        if self.low_cpu:
            decimation = []
            # Sans -F, rtl_fm somme les échantillons de chaque bloc de décimation.
            input_scale = 1_000_000 // rate + 1
        self.level = 0
        self.last_block = None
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
                 *decimation, "-s", str(rate), "-"],
                stdout=subprocess.PIPE,
            )
            self.worker = Thread(target=self.receive, args=(ready, input_scale), daemon=True)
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
                and (self.player is None or self.player.poll() is None)
                and self.last_block is not None and monotonic() - self.last_block < STREAM_TIMEOUT)

    def receive(self, ready, input_scale):
        dc = 0.0
        hold_samples = 0
        threshold = self.squelch
        try:
            while True:
                block = self.capture.stdout.read(IQ_BLOCK_BYTES)
                if len(block) != IQ_BLOCK_BYTES:
                    return
                iq = array("h", block)  # rtl_fm émet dans l’ordre natif du Pi.
                envelope = list(map(hypot, iq[::2], iq[1::2]))
                mean = sum(envelope) / (len(envelope) * input_scale)
                db = 20 * log10(max(mean, 0.01) / 128)
                self.level = relative_level(db, -42, -8)
                current_threshold = self.squelch
                if current_threshold != threshold:
                    threshold = current_threshold
                    hold_samples = 0
                if self.level >= threshold:
                    hold_samples = self.audio_rate // 4
                    listening = True
                else:
                    listening = hold_samples > 0
                    hold_samples = max(0, hold_samples - len(envelope))
                volume = self.volume * 1.6 / input_scale if listening else 0
                if volume:
                    if sys.byteorder == "big":
                        iq.byteswap()
                        block = iq.tobytes()
                    pcm = array("h")
                    for magnitude in envelope:
                        dc += 0.03 * (magnitude - dc)
                        sample = int((magnitude - dc) * volume)
                        if sample > 32767:
                            sample = 32767
                        elif sample < -32768:
                            sample = -32768
                        pcm.append(sample)
                    if sys.byteorder == "big":
                        pcm.byteswap()
                    data = pcm.tobytes()
                else:
                    # Continuer à suivre le niveau continu pour éviter un saut à la réouverture.
                    for magnitude in envelope:
                        dc += 0.03 * (magnitude - dc)
                    data = bytes(len(envelope) * 2)
                    block = bytes(IQ_BLOCK_BYTES)
                # Le navigateur peut démoduler le même bloc avec sa phase intacte.
                # Le facteur inclut le volume et la décimation au moment de la capture.
                web_iq = struct.pack("<f", volume / 32768) + block
                with self.audio_lock:
                    self.audio_sequence += 1
                    self.audio_blocks.append((self.audio_sequence, data, web_iq))
                    self.last_block = monotonic()
                if self.player is not None:
                    self.player.stdin.write(data)
                    self.player.stdin.flush()
                ready.set()
        except OSError:
            return
        finally:
            # Ne pas attendre le délai d'ouverture si rtl_fm quitte sans émettre.
            ready.set()

    def audio_since(self, sequence, *, iq=False):
        if not self.healthy():
            raise ReceiverError("Le flux audio RTL-SDR est interrompu.")
        with self.audio_lock:
            if sequence is None or sequence > self.audio_sequence:
                sequence = self.audio_sequence - 1
            payload = b"".join(raw if iq else pcm for index, pcm, raw in self.audio_blocks
                               if index > sequence)
            return self.audio_rate, self.audio_sequence, self.audio_generation, payload

    def set_volume(self, value):
        self.volume = value

    def set_squelch(self, value):
        self.squelch = value

    def measure(self, carrier, spacing_hz):
        if not self.healthy():
            raise ReceiverError("Le flux RTL-SDR est interrompu. Reconnexion automatique en cours.")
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
