import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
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

    def test_insecure_credentials_rejected(self):
        path = self.root / "credentials"
        path.write_text("{}")
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            transport.settings(path)


if __name__ == "__main__":
    unittest.main()
