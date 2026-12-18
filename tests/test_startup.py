"""Démarrage et reconnexion sans matériel RTL-SDR."""

import io
import unittest
from http.server import HTTPServer
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from rtl_receiver import ReceiverError, RtlReceiver, STREAM_TIMEOUT
from scripts import update
from server import RadioServer


class StartupTest(unittest.TestCase):
    def test_missing_receiver_then_reconnect_at_last_channel(self):
        receiver = Mock(initial_gain=None, gain_steps=[38.6], kind="rtl-sdr")
        receiver.measure.return_value = 60
        receiver.tune.side_effect = [ReceiverError("USB"), None, None, ReceiverError("USB"), None]
        with patch.object(HTTPServer, "__init__", return_value=None), \
                patch.object(HTTPServer, "server_close"), patch("server.print"), \
                RadioServer(("127.0.0.1", 0), receiver, {}) as server:
            waiting = []
            server.stopping.wait = lambda seconds: waiting.append((server.radio, server.waiting))
            server.service_actions()
            server.connector.join(timeout=2)
            self.assertEqual(waiting, [(None, True)])
            self.assertFalse(server.waiting)
            settings = dict(channel=123130, gain=38.6, monitor=True, volume=70)
            server.radio.configure(settings)
            receiver.healthy.return_value = False
            server.service_actions()
            server.connector.join(timeout=2)
            self.assertEqual(waiting, [(None, True), (None, True)])
            self.assertTrue(settings.items() <= server.radio.state.items())
            receiver.tune.assert_called_with(123125000, 8333, 38.6)
            receiver.set_squelch.assert_called_with(0)
        receiver.close.assert_called_once()

    def test_stalled_capture(self):
        with patch("rtl_receiver.shutil.which", return_value=True):
            receiver = RtlReceiver("0", None, 0, None)
        receiver.capture = Mock()
        receiver.capture.poll.return_value = None
        receiver.worker = Mock()
        receiver.worker.is_alive.return_value = True
        with patch("rtl_receiver.monotonic", return_value=100):
            receiver.last_block = 100
            self.assertTrue(receiver.healthy())
            receiver.last_block -= STREAM_TIMEOUT
            self.assertFalse(receiver.healthy())

    def test_offline_update_requires_explicit_waiting_state_and_active_service(self):
        for status, allow, accepted in (("connecting", True, False),
                                        ("waiting-for-receiver", False, False),
                                        ("waiting-for-receiver", True, True)):
            with self.subTest(status=status, allow=allow), \
                    patch.object(update, "build_opener") as opener, \
                    patch.object(update, "service") as service, \
                    patch("scripts.update.time.monotonic", side_effect=[0, 1, 21]), \
                    patch("scripts.update.time.sleep"):
                body = io.BytesIO(('{"status":"%s"}' % status).encode())
                opener.return_value.open.side_effect = HTTPError("", 503, "", {}, body)
                if accepted:
                    self.assertIs(update.wait_for_radio(allow), False)
                    service.assert_called_once_with("is-active")
                else:
                    with self.assertRaises(RuntimeError):
                        update.wait_for_radio(allow)
                    service.assert_not_called()
