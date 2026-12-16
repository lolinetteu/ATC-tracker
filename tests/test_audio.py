"""Contrat des flux PCM et I/Q, sans clé ni outils RTL-SDR."""

import io
import struct
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from rtl_receiver import RtlReceiver


class AudioTest(unittest.TestCase):
    def setUp(self):
        with patch("rtl_receiver.shutil.which", return_value=True):
            self.radio = RtlReceiver("0", None, 0, None)
        self.radio.audio_rate = 12000
        self.radio.healthy = lambda: True
        self.radio.set_squelch(0)

    def capture(self, scale=1):
        block = struct.pack("=hh", 5 * scale, -8 * scale) * 1024
        self.radio.capture = SimpleNamespace(stdout=io.BytesIO(block))
        self.radio.receive(Event(), scale)

    def test_same_sequence_and_volume(self):
        self.capture()
        self.radio.set_volume(40)
        self.capture(scale=84)
        pcm = self.radio.audio_since(0)
        iq = self.radio.audio_since(0, iq=True)
        self.assertEqual(pcm[:3], iq[:3])
        self.assertEqual(pcm[:3], (12000, 2, 0))
        self.assertEqual(len(pcm[3]), 4096)
        self.assertTrue(any(pcm[3]))
        self.assertEqual(len(iq[3]), 8200)
        for offset, volume, scale in [(0, 60, 1), (4100, 40, 84)]:
            gain, i, q = struct.unpack_from("<fhh", iq[3], offset)
            self.assertAlmostEqual(gain, volume * 1.6 / scale / 32768)
            self.assertEqual((i, q), (5 * scale, -8 * scale))
        self.assertEqual(self.radio.audio_since(None, iq=True)[3], iq[3][4100:])
        self.assertEqual(self.radio.audio_since(2, iq=True)[3], b"")

    def test_mute_and_monitor(self):
        self.radio.set_squelch(100)
        self.capture()
        self.radio.set_squelch(0)
        self.radio.set_volume(0)
        self.capture()
        self.assertEqual(self.radio.audio_since(0)[3], bytes(4096))
        self.assertEqual(self.radio.audio_since(0, iq=True)[3], bytes(8200))
        self.radio.set_volume(60)
        self.capture()
        self.assertTrue(any(self.radio.audio_since(2, iq=True)[3]))

    def test_squelch_holds_through_short_fades(self):
        strong = struct.pack("=hh", 100, 0) * 1024
        weak = struct.pack("=hh", 1, 0) * 1024
        self.radio.set_squelch(35)
        for rate in (12000, 24000):
            with self.subTest(rate=rate):
                self.radio.audio_rate = rate
                held_blocks = (rate // 4 + 1023) // 1024
                first = self.radio.audio_sequence
                blocks = weak + strong + weak * (held_blocks + 1) + strong
                self.radio.capture = SimpleNamespace(stdout=io.BytesIO(blocks))
                self.radio.receive(Event(), 1)
                iq = self.radio.audio_since(first, iq=True)[3]
                scales = [struct.unpack_from("<f", iq, offset)[0]
                          for offset in range(0, len(iq), 4100)]
                self.assertEqual(list(map(bool, scales)),
                                 [False] + [True] * (1 + held_blocks) + [False, True])
