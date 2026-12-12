#!/usr/bin/env python3
"""Private MQTT transport: one connection per stream, bounded QoS 1 batches."""
import json
import math
import os
from pathlib import Path
import re
import ssl
import sys
import threading
import time

MAX_BATCH = 4096
MAX_VALUE = 65536
MAX_RESPONSE = 8 * 1024 * 1024
MAX_SETTER = 511
COMMAND = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")


def write_settings(path):
    fields = sys.stdin.buffer.read(131073).split(b"\0")
    if len(fields) != 8 or fields[-1]:
        raise ValueError("invalid credential framing")
    host, port, topic, user, password, tls, ca = [
        v.decode("utf-8") for v in fields[:-1]
    ]
    if not host or any(c.isspace() or ord(c) < 32 for c in host):
        raise ValueError("invalid MQTT host")
    if ca:
        ca_path = (Path("/config") / ca).resolve()
        if not ca_path.is_relative_to(Path("/config").resolve()) or not ca_path.is_file():
            raise ValueError("CA must be a file below /config")
        if tls != "true":
            raise ValueError("CA requires TLS")
        ca = str(ca_path)
    payload = dict(host=host, port=int(port), topic=topic, user=user,
                   password=password, tls=tls == "true", ca=ca)
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        os.fchmod(file.fileno(), 0o600)
        json.dump(payload, file)


def settings(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8") as file:
        if os.fstat(file.fileno()).st_mode & 0o077:
            raise ValueError("credential file is not private")
        return json.load(file)


def expected_commands(directory):
    expected = {}
    for line in (Path(directory) / "types.txt").read_text().splitlines():
        command, kind = line.split("\t")
        if command in expected or not COMMAND.fullmatch(command) or kind not in ("FLOAT", "STRING"):
            raise ValueError("invalid configured poll metadata")
        expected[command] = kind
    if not expected or len(expected) > MAX_BATCH:
        raise ValueError("invalid poll group size")
    return expected


def validate_poll(directory, filename):
    """Keep independent good records; reject ambiguous framing or foreign commands."""
    expected = expected_commands(directory)
    with open(filename, "rb") as file:
        raw = file.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE or not raw.endswith((b"\x1e", b"\x1e\n")):
        raise ValueError("oversize or incomplete vclient response")
    seen, good, errors = set(), {}, {}
    for row in raw.split(b"\x1e")[:-1]:
        parts = row.removeprefix(b"\n").split(b"\x1f")
        if len(parts) != 3:
            raise ValueError("ambiguous response framing")
        command = parts[0].decode("ascii")
        if command not in expected:
            raise ValueError("unexpected command")
        if command in seen:
            errors[command] = "duplicate"
            good.pop(command, None)
            continue
        seen.add(command)
        if parts[1] != b"OK":
            errors[command] = "read_error"
            continue
        if len(parts[2]) > MAX_VALUE or b"\0" in parts[2]:
            errors[command] = "invalid_value"
            continue
        try:
            value = parts[2].decode("utf-8")
        except UnicodeDecodeError:
            errors[command] = "invalid_encoding"
            continue
        if expected[command] == "FLOAT" and (
            not NUMBER.fullmatch(value) or not math.isfinite(float(value))
        ):
            errors[command] = "invalid_numeric"
            continue
        good[command] = value
    for command in expected.keys() - seen:
        errors[command] = "missing"
    return dict(values=[[k, v] for k, v in good.items()], errors=errors,
                expected=len(expected))


def parse_poll(directory, filename):
    """SET readback stays strict."""
    result = validate_poll(directory, filename)
    if result["errors"]:
        raise ValueError("invalid or incomplete readback")
    print(json.dumps(result["values"], ensure_ascii=True), flush=True)


def prepare_retry(directory, report):
    directory = Path(directory)
    expected = expected_commands(directory)
    retry = directory / "retry"
    retry.mkdir(mode=0o700, exist_ok=True)
    names = [name for name in expected if name in report["errors"]]
    (retry / "commands.txt").write_text("".join(name + "\n" for name in names))
    (retry / "types.txt").write_text("".join(f"{name}\t{expected[name]}\n" for name in names))
    template = ""
    for i, name in enumerate(names, 1):
        value = ("$R" if expected[name] == "STRING" else "$") + str(i)
        template += f"$C{i}\x1f$E{i}\x1f{value}\x1e\n"
    (retry / "template.tmpl").write_text(template)


def group_status(directory, report, outcome, mode):
    """Per-group counters and current degradation, without device payloads."""
    path = Path(directory) / "status.json"
    try:
        status = json.loads(path.read_text())
    except (OSError, ValueError):
        status = dict(polls=0, retries=0, read_failures=0, protocol_failures=0,
                      mqtt_failures=0, failed_values=0, good_values=0)
    status["retries" if mode == "retry" else "polls"] += 1
    errors = report.get("errors", {})
    status["read_failures"] += int(outcome == "read_failure")
    status["protocol_failures"] += int(outcome == "protocol_failure")
    status["mqtt_failures"] += int(outcome == "mqtt_failure")
    status["failed_values"] += len(errors)
    status["good_values"] += len(report.get("values", [])) if outcome == "published" else 0
    # A transport/MQTT failure must not clear unresolved errors from a prior
    # partial poll. A valid but unpublished record has not recovered yet.
    pending = dict(status.get("last_errors", {}))
    if outcome == "published" or outcome == "no_valid_values":
        pending = errors
    else:
        pending.update(errors)
    status.update(last_outcome=outcome, last_errors=pending,
                  degraded=bool(errors) or outcome != "published",
                  updated=int(time.time()))
    if outcome == "published":
        status["last_publish"] = int(time.time())
        if not errors:
            status["last_complete"] = int(time.time())
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status))
    temporary.replace(path)
    print(json.dumps(status, ensure_ascii=True), flush=True)


def make_client(config):
    import paho.mqtt.client as mqtt
    # MQTT v5 retain-as-published permits rejection of live retained SETs too.
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.reconnect_delay_set(min_delay=1, max_delay=15)
    client.max_queued_messages_set(MAX_BATCH)
    if config["user"]:
        client.username_pw_set(config["user"], config["password"])
    if config["tls"]:
        context = ssl.create_default_context(cafile=config["ca"] or None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        client.tls_set_context(context)
    return mqtt, client


def publish(config):
    mqtt, client = make_client(config)
    connected = threading.Event()
    acknowledgements = {}
    ack_lock = threading.Lock()

    def on_connect(_client, _userdata, _flags, reason, _props):
        if not reason.is_failure:
            connected.set()

    def on_disconnect(_client, _userdata, _flags, _reason, _props):
        connected.clear()

    def on_publish(_client, _userdata, mid, reason, _props):
        with ack_lock:
            acknowledgements[mid] = not reason.is_failure

    client.on_publish = on_publish
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.connect_async(config["host"], config["port"], keepalive=30)
    client.loop_start()
    try:
        for line in sys.stdin:
            try:
                rows = json.loads(line)
                if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH:
                    raise ValueError("invalid batch")
                if not connected.wait(8):
                    raise TimeoutError("MQTT connection unavailable")
                messages = []
                for command, value in rows:
                    if not COMMAND.fullmatch(command) or not isinstance(value, str) or len(value.encode()) > MAX_VALUE:
                        raise ValueError("invalid publication")
                    info = client.publish(config["topic"] + "/" + command, value, qos=1, retain=True)
                    if info.rc != mqtt.MQTT_ERR_SUCCESS:
                        raise RuntimeError("MQTT publication refused")
                    messages.append(info)
                deadline = time.monotonic() + 15
                for info in messages:
                    info.wait_for_publish(timeout=max(0, deadline - time.monotonic()))
                    if not info.is_published():
                        raise TimeoutError("MQTT acknowledgement timeout")
                    with ack_lock:
                        if not acknowledgements.pop(info.mid, False):
                            raise RuntimeError("Broker rejected publication")
                print("OK", flush=True)
            except Exception:
                # A failed batch must not be replayed after a later reconnect.
                print("ERR", flush=True)
                return 1
        return 0
    finally:
        client.disconnect()
        client.loop_stop()


def subscribe(config, heartbeat):
    mqtt, client = make_client(config)
    path = Path(heartbeat)
    path.unlink(missing_ok=True)
    ready = threading.Event()
    rejected = threading.Event()
    last = 0.0

    def on_connect(c, _userdata, _flags, reason, _props):
        if reason.is_failure:
            rejected.set()
            return
        c.subscribe(config["topic"] + "/+", options=mqtt.SubscribeOptions(
            qos=1, noLocal=True, retainAsPublished=True, retainHandling=2
        ))

    def on_subscribe(_c, _u, _mid, reasons, _p):
        if reasons and all(not reason.is_failure for reason in reasons):
            ready.set()
            path.touch()
        else:
            rejected.set()

    def on_disconnect(_c, _u, _flags, _reason, _p):
        ready.clear()
        path.unlink(missing_ok=True)

    def on_message(_c, _userdata, message):
        nonlocal last
        command = message.topic.removeprefix(config["topic"] + "/")
        if message.retain or not message.topic.startswith(config["topic"] + "/") or not re.fullmatch(r"set[A-Za-z0-9_]+", command):
            return
        if len(message.payload) + len(command) + 1 > MAX_SETTER:
            return
        try:
            value = message.payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return
        if any(ord(c) < 32 or ord(c) == 127 or c == "," for c in value):
            return
        # Coarse ingress bound, before the shell's configurable setter limit.
        now = time.monotonic()
        if now - last < 0.1:
            return
        last = now
        print(json.dumps(dict(topic=message.topic, payload=value, received=int(time.time()))), flush=True)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    try:
        client.connect(config["host"], config["port"], keepalive=30)
        client.loop_start()
        disconnected_since = time.monotonic()
        while not rejected.wait(1):
            if ready.is_set():
                path.touch()
                disconnected_since = time.monotonic()
            elif time.monotonic() - disconnected_since >= 30:
                raise TimeoutError("MQTT subscriber reconnect timeout")
        raise RuntimeError("MQTT subscriber connection or subscription rejected")
    finally:
        client.disconnect()
        client.loop_stop()
        path.unlink(missing_ok=True)


def main():
    mode, path, *args = sys.argv[1:]
    if mode == "settings":
        write_settings(path)
    elif mode == "parse":
        parse_poll(path, args[0])
    elif mode == "parse-partial":
        print(json.dumps(validate_poll(path, args[0]), ensure_ascii=True), flush=True)
    elif mode == "retry":
        prepare_retry(path, json.load(sys.stdin))
    elif mode == "status":
        group_status(path, json.load(sys.stdin), args[0], args[1])
    elif mode == "publish":
        return publish(settings(path))
    elif mode == "subscribe":
        subscribe(settings(path), args[0])
    else:
        raise ValueError("unknown mode")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as error:
        # Never emit configuration contents or credentials.
        print("MQTT transport failure: " + type(error).__name__, file=sys.stderr)
        if isinstance(error, ConnectionRefusedError):
            print("MQTT connection refused", file=sys.stderr)
        sys.exit(1)
