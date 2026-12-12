"""Exercise the real Bashio, vclient and Mosquitto binaries in a disposable image.

Run with tests/Dockerfile; no Home Assistant or heating hardware is contacted.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest


def wait_for(predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("Condition did not become true before timeout")


class Boiler(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 3002), BoilerConnection)
        self.stalled = False
        self.value = "21.5 Grad Celsius"
        self.commands = []
        self.apply_setter = False
        self.fail_getter = False
        self.failed_commands = set()


class BoilerConnection(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.wfile.write(b"vctrld>")
            for line in self.rfile:
                command = line.decode().strip()
                self.server.commands.append(command)
                if command == "quit":
                    self.wfile.write(b"good bye!\n")
                    return
                while self.server.stalled:
                    # A peer making partial progress defeats vclient's per-byte alarm.
                    self.wfile.write(b" ")
                    time.sleep(0.1)
                response = self.server.value
                if command.startswith("set") and self.server.apply_setter:
                    self.server.value = command.split(" ", 1)[1] + " Grad Celsius"
                    response = "OK"
                if command in self.server.failed_commands or (command.startswith("get") and self.server.fail_getter):
                    response = "ERR: command unknown"
                self.wfile.write((response + "\nvctrld>").encode())
        except (BrokenPipeError, ConnectionResetError):
            pass


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.processes = []
        self.logs = []
        self.broker = None
        self.boiler = Boiler()
        self.addCleanup(self.tearDown)
        threading.Thread(target=self.boiler.serve_forever, daemon=True).start()
        self.options = {
            "tty": "/dev/null", "device_id": "2098", "debug": False,
            "refresh": 1, "command_timeout": 1,
            "vcontrol_host": "127.0.0.1", "vcontrol_port": 3002,
            "mqtt_host": "127.0.0.1", "mqtt_port": 1883,
            "mqtt_topic": "openv", "allowed_setters": ["setTempWWsoll", "setUnknown"], "commands": ["getTempA:FLOAT", "getError0:STRING"],
        }
        self.cache = Path(self.tmp.name, "cache")
        self.cache.mkdir()
        os.environ["CACHE_DIR"] = str(self.cache)
        Path("/data").mkdir(exist_ok=True)
        shutil.rmtree("/run/vcontrold", ignore_errors=True)
        self.write_options()
        # Only generate runtime files: use the documented remote-daemon branch.
        options = dict(self.options, vcontrol_host="boiler.test")
        Path("/data/options.json").write_text(json.dumps(options))
        (self.cache / "addons.self.options.config.cache").write_text(json.dumps(options))
        result = self.run_script("vcontrold/run", env={"TAIL_BIN": "/bin/true"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.write_options()

    def tearDown(self):
        if getattr(self, "cleaned", False):
            return
        self.cleaned = True
        self.boiler.stalled = False
        for process in reversed(self.processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
        self.boiler.shutdown()
        self.boiler.server_close()
        for log in self.logs:
            log.close()
        self.tmp.cleanup()

    def write_options(self):
        Path("/data/options.json").write_text(json.dumps(self.options))
        (self.cache / "addons.self.options.config.cache").write_text(json.dumps(self.options))

    def run_script(self, name, *args, env=None, check=False):
        return subprocess.run(
            ["bashio", "/usr/local/lib/vcontrol/services/" + name, *args],
            env=dict(os.environ, **(env or {})), capture_output=True, text=True,
            timeout=10, check=check,
        )

    def start(self, args, name):
        path = Path(self.tmp.name, name + ".log")
        log = path.open("w")
        self.logs.append(log)
        process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append(process)
        return process, path

    def start_broker(self):
        self.broker, _ = self.start(["mosquitto", "-p", "1883"], "broker")
        def ready():
            try:
                with socket.create_connection(("127.0.0.1", 1883), timeout=0.1):
                    return True
            except OSError:
                return False
        wait_for(ready)

    def read_message(self, topic="openv/getTempA", seconds=8):
        result = subprocess.run(
            ["mosquitto_sub", "-h", "127.0.0.1", "-t", topic, "-C", "1", "-W", str(seconds)],
            capture_output=True, text=True, timeout=seconds + 2,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.rstrip("\n")

    def test_partial_poll_publishes_good_values_and_retries_only_bad(self):
        self.options["commands"] = ["getTempA:FLOAT:3600", "getError0:STRING:3600"]
        self.options["vcontrol_host"] = "boiler.test"
        self.write_options()
        result = self.run_script("vcontrold/run", env={"TAIL_BIN": "/bin/true"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.options["vcontrol_host"] = "127.0.0.1"
        self.write_options()
        self.start_broker()
        self.boiler.failed_commands.add("getError0")
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        self.assertEqual(self.read_message(), "21.500000")
        wait_for(lambda: "Partial poll" in log.read_text())
        status = json.loads(self.read_message("openv/pollHealth3600"))
        self.assertTrue(status["degraded"])
        self.assertIn("getError0", status["last_errors"])
        self.boiler.failed_commands.clear()
        self.assertEqual(self.read_message("openv/getError0"), self.boiler.value)
        self.assertEqual(self.boiler.commands.count("getTempA"), 1)
        self.assertGreaterEqual(self.boiler.commands.count("getError0"), 2)
        wait_for(lambda: not json.loads(self.read_message("openv/pollHealth3600"))["degraded"])

    def test_partial_retry_broker_outage_keeps_unpublished_commands(self):
        self.options.update(refresh=3, commands=["getTempA:FLOAT:3600",
                            "getError0:STRING:3600", "getError1:STRING:3600"],
                            vcontrol_host="boiler.test")
        self.write_options()
        result = self.run_script("vcontrold/run", env={"TAIL_BIN": "/bin/true"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.options["vcontrol_host"] = "127.0.0.1"
        self.write_options()
        self.start_broker()
        self.boiler.failed_commands.update(("getError0", "getError1"))
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        status = json.loads(self.read_message("openv/pollHealth3600"))
        self.assertTrue(status["degraded"])
        self.broker.terminate()
        self.broker.wait(timeout=3)
        self.boiler.failed_commands.remove("getError0")
        wait_for(lambda: "MQTT publication failed" in log.read_text(), seconds=35)
        retry = Path("/run/vcontrold/poll_groups/3600/retry/commands.txt")
        self.assertEqual(set(retry.read_text().splitlines()), {"getError0", "getError1"})
        self.start_broker()
        # The failed publication doubles the retry delay from 3 to 6 seconds.
        # The subsequent partial retry doubles it again to 12 seconds.
        # Observe both retries with a deadline longer than the expected backoff;
        # do not change the production scheduler just to satisfy an 8s test.
        self.assertEqual(self.read_message("openv/getError0", seconds=20), self.boiler.value)
        status_path = Path("/run/vcontrold/poll_groups/3600/status.json")
        wait_for(lambda: json.loads(status_path.read_text())["last_outcome"] == "published"
                 and json.loads(status_path.read_text())["last_errors"] == {"getError1": "read_error"},
                 seconds=10)
        wait_for(lambda: retry.read_text().splitlines() == ["getError1"], seconds=10)
        self.boiler.failed_commands.clear()
        self.assertEqual(self.read_message("openv/getError1", seconds=30), self.boiler.value)
        wait_for(lambda: not json.loads(self.read_message("openv/pollHealth3600"))["degraded"])
        self.assertEqual(self.boiler.commands.count("getTempA"), 1)
        self.assertGreaterEqual(self.boiler.commands.count("getError0"), 3)
        self.assertGreaterEqual(self.boiler.commands.count("getError1"), 4)
        self.assertFalse(retry.exists())

    def test_publisher_reports_broker_failure_and_recovers(self):
        process, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        wait_for(lambda: "failed" in log.read_text().lower())
        self.assertIsNone(process.poll(), log.read_text())
        self.start_broker()
        self.assertEqual(self.read_message(), "21.500000")

    def test_stalled_read_times_out_and_next_poll_recovers(self):
        self.options["commands"] = ["getTempA:FLOAT:3600"]
        setup_options = dict(self.options, vcontrol_host="boiler.test")
        Path("/data/options.json").write_text(json.dumps(setup_options))
        (self.cache / "addons.self.options.config.cache").write_text(json.dumps(setup_options))
        result = self.run_script("vcontrold/run", env={"TAIL_BIN": "/bin/true"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.write_options()
        self.start_broker()
        self.boiler.stalled = True
        process, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        wait_for(lambda: "timed out" in log.read_text().lower(), seconds=6)
        self.boiler.stalled = False
        self.assertIsNone(process.poll(), log.read_text())
        self.assertEqual(self.read_message(), "21.500000")

    def test_string_payload_is_data_and_cannot_execute_shell(self):
        self.start_broker()
        marker = Path(self.tmp.name, "executed")
        self.boiler.value = f'Fault "sensor" $(touch {marker}) `printf injected` \\ path'
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        self.assertEqual(self.read_message("openv/getError0"), self.boiler.value)
        self.assertFalse(marker.exists(), "Boiler data was executed as shell code")

    def test_subscriber_survives_initial_broker_unavailability(self):
        process, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: "refused" in log.read_text().lower())
        time.sleep(0.3)
        self.assertIsNone(process.poll(), log.read_text())
        self.start_broker()
        def command_received():
            subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "45"], check=True)
            return "setTempWWsoll 45" in self.boiler.commands
        wait_for(command_received)

    def test_transient_service_failure_does_not_halt_container(self):
        for service in ("vcontrold", "vclient_pub", "vclient_sub"):
            with self.subTest(service=service):
                result = self.run_script(service + "/finish", "1", "0")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_retained_setter_is_not_replayed(self):
        self.start_broker()
        subprocess.run(["mosquitto_pub", "-r", "-t", "openv/setTempWWsoll", "-m", "60"], check=True)
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        time.sleep(2)
        self.assertNotIn("setTempWWsoll 60", self.boiler.commands)

    def test_tls_verifies_hostname_and_ca(self):
        ca = Path("/config/runtime-test-ca.pem")
        key = Path("/tests/runtime-test-key.pem")
        conf = Path(self.tmp.name, "tls-broker.conf")
        conf.write_text("user root\nlistener 8883 127.0.0.1\nallow_anonymous true\n"
                        f"certfile {ca}\nkeyfile {key}\n")
        self.broker, log = self.start(["mosquitto", "-c", str(conf)], "tls-broker")
        def ready():
            try:
                with socket.create_connection(("127.0.0.1", 8883), timeout=0.1):
                    return True
            except OSError:
                return False
        wait_for(ready)
        self.options.update(mqtt_host="localhost", mqtt_port=8883,
                            mqtt_tls=True, mqtt_ca_file=ca.name)
        self.write_options()
        _, publisher_log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "tls-pub")
        wait_for(lambda: "Published" in publisher_log.read_text(), seconds=15)
        read = subprocess.run(["mosquitto_sub", "-h", "localhost", "-p", "8883",
                               "--cafile", str(ca), "-t", "openv/getTempA", "-C", "1", "-W", "5"],
                              text=True, capture_output=True, timeout=8)
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(read.stdout.strip(), "21.500000")
        # A certificate with DNS:localhost must not authenticate 127.0.0.1.
        helper = "/usr/local/lib/vcontrol/services/mqtt_transport.py"
        wrong = Path(self.tmp.name, "wrong.json")
        wrong.write_text(json.dumps(dict(host="127.0.0.1", port=8883, topic="openv",
                                         user="", password="", tls=True, ca=str(ca))))
        wrong.chmod(0o600)
        result = subprocess.run(["python3", helper, "publish", str(wrong)],
                                input='[["getTempA", "99"]]\n', text=True,
                                capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("OK", result.stdout)

    def test_persistent_mqtt_connection_across_polls(self):
        self.start_broker()
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        self.assertEqual(self.read_message(), "21.500000")
        self.boiler.value = "23.5 Grad Celsius"
        wait_for(lambda: self.read_message() == "23.500000")
        # Broker logs one bridge connection plus the short-lived test readers.
        broker_log = Path(self.tmp.name, "broker.log").read_text()
        self.assertEqual(broker_log.count("p5, c1"), 1, broker_log)

    def test_setter_lock_is_bounded(self):
        self.options["lock_timeout"] = 1
        self.write_options()
        self.start_broker()
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        lock = subprocess.Popen(["flock", "/run/vcontrold/io.lock", "sleep", "5"])
        try:
            time.sleep(0.2)
            subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "45"], check=True)
            wait_for(lambda: "Could not acquire" in log.read_text(), seconds=4)
            self.assertNotIn("setTempWWsoll 45", self.boiler.commands)
        finally:
            lock.terminate()
            lock.wait()

    def test_setter_rate_limit(self):
        self.options["setter_min_interval"] = 10
        self.write_options()
        self.start_broker()
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        self.send_setter()
        wait_for(lambda: "setTempWWsoll 45" in self.boiler.commands)
        # Separate the ingress flood limiter (100 ms) from the configurable
        # setter limiter (10 seconds here); the latter must log its rejection.
        time.sleep(0.25)
        subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "46"], check=True)
        wait_for(lambda: "Ignoring rate-limited setter" in log.read_text())
        self.assertNotIn("setTempWWsoll 46", self.boiler.commands)

    def test_setter_spacing_starts_at_dispatch_after_lock_wait(self):
        self.options.update(setter_min_interval=2, lock_timeout=10)
        self.write_options()
        self.start_broker()
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        lock = subprocess.Popen(["flock", "/run/vcontrold/io.lock", "sleep", "3"])
        try:
            time.sleep(0.2)
            self.send_setter()
            wait_for(lambda: "Received authorized setter" in log.read_text())
            lock.wait(timeout=6)
            wait_for(lambda: "setTempWWsoll 45" in self.boiler.commands)
            subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "46"], check=True)
            wait_for(lambda: "Ignoring rate-limited setter" in log.read_text())
            self.assertNotIn("setTempWWsoll 46", self.boiler.commands)
        finally:
            if lock.poll() is None:
                lock.terminate()
                lock.wait()

    def test_unauthorized_setter_is_rejected(self):
        self.start_broker()
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        subprocess.run(["mosquitto_pub", "-t", "openv/setArbitrary", "-m", "1"], check=True)
        wait_for(lambda: "Ignoring unauthorized setter" in log.read_text())
        self.assertNotIn("setArbitrary 1", self.boiler.commands)

    def test_live_retained_setter_is_rejected(self):
        self.start_broker()
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        subprocess.run(["mosquitto_pub", "-r", "-t", "openv/setTempWWsoll", "-m", "60"], check=True)
        time.sleep(1)
        self.assertNotIn("setTempWWsoll 60", self.boiler.commands)

    def test_multiline_setter_cannot_inject_another_command(self):
        self.start_broker()
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        time.sleep(1)
        subprocess.run([
            "mosquitto_pub", "-t", "openv/setTempWWsoll",
            "-m", "45\nopenv/setTempWWsoll 80",
        ], check=True)
        time.sleep(1)
        self.assertEqual(self.boiler.commands, [], "Malformed payload reached the boiler")

    def test_oversized_setter_is_not_sent_to_vclient(self):
        self.start_broker()
        self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "9" * 512], check=True)
        time.sleep(1)
        self.assertEqual(self.boiler.commands, [])

    def test_boiler_error_is_not_reported_as_successful_setter(self):
        self.start_broker()
        self.boiler.value = "ERR: command unknown"
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        subprocess.run(["mosquitto_pub", "-t", "openv/setUnknown", "-m", "1"], check=True)
        wait_for(lambda: "Failed to execute" in log.read_text())
        self.assertNotIn("executed successfully", log.read_text())

    def test_setter_json_success_and_error_contract(self):
        # Exercise the actual bundled vclient, not a mock JSON response.
        self.boiler.apply_setter = True
        result = subprocess.run(
            ["vclient", "-h", "127.0.0.1", "-p", "3002", "-J",
             "-c", "setTempWWsoll 45"],
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        reply = json.loads(result.stdout)
        self.assertEqual(len(reply), 1)
        self.assertIn("error", reply[0])
        self.assertIn(reply[0]["error"], ("", None))
        self.boiler.apply_setter = False
        self.boiler.value = "ERR: command unknown"
        rejected = subprocess.run(
            ["vclient", "-h", "127.0.0.1", "-p", "3002", "-J",
             "-c", "setUnknown 1"],
            capture_output=True, text=True, timeout=5,
        )
        error = json.loads(rejected.stdout)[0]["error"]
        self.assertIsInstance(error, str)
        self.assertTrue(error)

    def start_readback_test(self):
        self.options["commands"] = ["getTempWWsoll:FLOAT:300"]
        self.write_options()
        self.start_broker()
        _, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_sub/run"], "sub")
        wait_for(lambda: Path("/run/vcontrold/subscriber_alive").exists())
        return log

    def send_setter(self):
        subprocess.run(["mosquitto_pub", "-t", "openv/setTempWWsoll", "-m", "45"], check=True)

    def test_setter_publishes_verified_value_without_waiting_for_poll(self):
        self.boiler.apply_setter = True
        log = self.start_readback_test()
        self.send_setter()
        wait_for(lambda: "Readback verified" in log.read_text())
        self.assertEqual(self.read_message("openv/getTempWWsoll"), "45.000000")
        self.assertEqual([c for c in self.boiler.commands if c != "quit"],
                         ["setTempWWsoll 45", "getTempWWsoll"])

    def test_setter_mismatch_publishes_actual_not_requested_value(self):
        log = self.start_readback_test()
        self.send_setter()
        wait_for(lambda: "Readback mismatch" in log.read_text())
        self.assertEqual(self.read_message("openv/getTempWWsoll"), "21.500000")
        self.assertNotIn("Readback verified", log.read_text())

    def test_failed_getter_never_publishes_requested_value(self):
        self.boiler.apply_setter = True
        self.boiler.fail_getter = True
        log = self.start_readback_test()
        self.send_setter()
        wait_for(lambda: "immediate verification was incomplete" in log.read_text())
        result = subprocess.run(
            ["mosquitto_sub", "-t", "openv/getTempWWsoll", "-C", "1", "-W", "1"],
            capture_output=True, text=True, timeout=3,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_broker_restart_resumes_values(self):
        self.start_broker()
        process, log = self.start(["bashio", "/usr/local/lib/vcontrol/services/vclient_pub/run"], "pub")
        self.assertEqual(self.read_message(), "21.500000")
        self.broker.terminate()
        self.broker.wait(timeout=3)
        wait_for(lambda: "publication failed" in log.read_text().lower())
        self.boiler.value = "23.5 Grad Celsius"
        self.start_broker()
        self.assertEqual(self.read_message(), "23.500000")
        self.assertIsNone(process.poll(), log.read_text())

    def test_invalid_first_poll_command_does_not_discard_valid_commands(self):
        self.options["commands"] = ["bad command:FLOAT", "getTempA:FLOAT"]
        self.options["vcontrol_host"] = "boiler.test"
        self.write_options()
        result = self.run_script("vcontrold/run", env={"TAIL_BIN": "/bin/true"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(Path("/run/vcontrold/1_mqtt_commands.txt").read_text(), "getTempA\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
