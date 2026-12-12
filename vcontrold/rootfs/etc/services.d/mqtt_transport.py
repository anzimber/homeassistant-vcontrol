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


def parse_poll(directory, filename):
    """Validate all records before publishing: exact membership, type, count."""
    directory = Path(directory)
    expected = {}
    for line in (directory / "types.txt").read_text().splitlines():
        command, kind = line.split("\t")
        if command in expected or not COMMAND.fullmatch(command) or kind not in ("FLOAT", "STRING"):
            raise ValueError("invalid configured poll metadata")
        expected[command] = kind
    if not expected or len(expected) > MAX_BATCH:
        raise ValueError("invalid poll group size")
    with open(filename, "rb") as file:
        raw = file.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("poll response too large")
    if not raw.endswith((b"\x1e", b"\x1e\n")):
        raise ValueError("incomplete vclient response")
    rows = raw.split(b"\x1e")
    if rows[-1] not in (b"", b"\n"):
        raise ValueError("trailing vclient data")
    seen = set()
    result = []
    for row in rows[:-1]:
        parts = row.removeprefix(b"\n").split(b"\x1f")
        if len(parts) != 3:
            raise ValueError("malformed vclient response")
        command, status, value = (p.decode("utf-8") for p in parts)
        if command not in expected or command in seen or status != "OK":
            raise ValueError("unexpected, duplicate or failed vclient response")
        if len(parts[2]) > MAX_VALUE or "\0" in value:
            raise ValueError("invalid response size")
        if expected[command] == "FLOAT" and (
            not NUMBER.fullmatch(value) or not math.isfinite(float(value))
        ):
            raise ValueError("nonfinite or invalid numeric response")
        seen.add(command)
        result.append([command, value])
    if seen != set(expected):
        raise ValueError("missing vclient response")
    print(json.dumps(result, ensure_ascii=True), flush=True)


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
