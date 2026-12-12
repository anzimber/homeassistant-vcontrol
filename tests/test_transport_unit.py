import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

PATH = Path(__file__).resolve().parents[1] / "vcontrold/rootfs/etc/services.d/mqtt_transport.py"
spec = importlib.util.spec_from_file_location("transport", PATH)
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


class PollValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "types.txt").write_text("getA\tFLOAT\ndiagB\tSTRING\n")
        self.output = self.root / "values"

    def parse(self, data):
        self.output.write_bytes(data)
        out = io.StringIO()
        with redirect_stdout(out):
            transport.parse_poll(self.root, self.output)
        return json.loads(out.getvalue())

    def test_valid(self):
        self.assertEqual(self.parse(b"getA\x1fOK\x1f21.5\x1e\ndiagB\x1fOK\x1fhello\nworld\x1e\n"),
                         [["getA", "21.5"], ["diagB", "hello\nworld"]])

    def test_malformed_or_partial(self):
        for data in (
            b"getA\x1fOK\x1f21.5\x1e",
            b"getA\x1fOK\x1fnan\x1e\ndiagB\x1fOK\x1fx\x1e",
            b"getA\x1fOK\x1f1e9999\x1e\ndiagB\x1fOK\x1fx\x1e",
            b"getA\x1fOK\x1f21\x1e\ngetA\x1fOK\x1f22\x1e",
            b"getA\x1fOK\x1f21\x1e\nsetBad\x1fOK\x1fx\x1e",
            b"getA\x1fERR\x1f21\x1e\ndiagB\x1fOK\x1fx\x1e",
            b"getA\x1fOK\x1f21\x1e\ndiagB\x1fOK\x1fx\x1fextra\x1e",
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.parse(data)

    def test_partial_and_targeted_retry(self):
        for bad, reason in ((b"ERR\x1ferror", "read_error"),
                            (b"OK\x1fnan", "invalid_numeric"),
                            (b"OK\x1f\xff", "invalid_encoding")):
            with self.subTest(reason=reason):
                self.output.write_bytes(b"getA\x1f" + bad + b"\x1e\ndiagB\x1fOK\x1fgood\x1e\n")
                report = transport.validate_poll(self.root, self.output)
                self.assertEqual(report["values"], [["diagB", "good"]])
                self.assertEqual(report["errors"], {"getA": reason})
                transport.prepare_retry(self.root, report)
                self.assertEqual((self.root / "retry/commands.txt").read_text(), "getA\n")
                self.assertEqual((self.root / "retry/types.txt").read_text(), "getA\tFLOAT\n")
                self.assertEqual((self.root / "retry/template.tmpl").read_bytes(),
                                 b"$C1\x1f$E1\x1f$1\x1e\n")

    def test_duplicate_is_never_published(self):
        self.output.write_bytes(b"getA\x1fOK\x1f1\x1e\ngetA\x1fOK\x1f2\x1e\ndiagB\x1fOK\x1fgood\x1e\n")
        report = transport.validate_poll(self.root, self.output)
        self.assertEqual(report["values"], [["diagB", "good"]])
        self.assertEqual(report["errors"], {"getA": "duplicate"})

    def test_missing_isolated_but_foreign_rejected(self):
        self.output.write_bytes(b"getA\x1fOK\x1f21\x1e\n")
        report = transport.validate_poll(self.root, self.output)
        self.assertEqual(report["errors"], {"diagB": "missing"})
        self.output.write_bytes(b"getA\x1fOK\x1f21\x1e\nsetBad\x1fOK\x1fx\x1e\n")
        with self.assertRaises(ValueError):
            transport.validate_poll(self.root, self.output)

    def test_failed_mqtt_retry_preserves_pending_diagnostics(self):
        report = {"values": [["getA", "21"]], "errors": {"diagB": "read_error"}}
        with redirect_stdout(io.StringIO()):
            transport.group_status(self.root, report, "published", "full")
            transport.group_status(self.root, {"values": [["diagB", "ok"]], "errors": {}},
                                   "mqtt_failure", "retry")
        status = json.loads((self.root / "status.json").read_text())
        self.assertTrue(status["degraded"])
        self.assertEqual(status["last_errors"], {"diagB": "read_error"})
        self.assertEqual(status["mqtt_failures"], 1)
        self.assertEqual(status["good_values"], 1)

    def test_insecure_credentials_rejected(self):
        path = self.root / "credentials"
        path.write_text("{}")
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            transport.settings(path)


class SubscriberRecovery(unittest.TestCase):
    def test_rejected_connack_leaves_transport_for_credential_refresh(self):
        class Reason:
            is_failure = True

        class Client:
            def connect(self, *_args, **_kwargs):
                pass

            def loop_start(self):
                self.on_connect(self, None, None, Reason(), None)

            def disconnect(self):
                pass

            def loop_stop(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            heartbeat = Path(directory) / "subscriber_alive"
            with patch.object(transport, "make_client", return_value=(None, Client())):
                with self.assertRaises(RuntimeError):
                    transport.subscribe(dict(host="localhost", port=1883), heartbeat)
            self.assertFalse(heartbeat.exists())


if __name__ == "__main__":
    unittest.main()
