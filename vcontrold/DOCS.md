## Poll diagnostics (1.17.1)

Independent valid records are published even when a configured command fails. Ambiguous framing or unexpected command names reject the entire response; a SET readback remains strict. Failed commands in slower groups are retried separately on the default cadence, with backoff up to 900 seconds. The usual full-group cadence remains in effect. Retained JSON at `<mqtt_topic>/pollHealth<interval>` provides cumulative counters, last errors, degradation and timestamps. Counters reset on a fresh runtime; diagnostic messages do not refresh data heartbeats. A partial data publication keeps the group alive; a complete loss of data remains unhealthy. Last known values are not overwritten with zero or fabricated values.

# Security and migration in 1.17.0

- **Local XML:** Before updating, copy any custom files from the legacy Home Assistant vcontrold folder to the app configuration folder (vito.xml and vcontrold.xml). This app no longer mounts the whole Home Assistant configuration. Existing files in the dedicated app directory still work. Remote vcontrold needs no XML migration.
- **MQTT write allowlist:** The default allows normal heat-curve, room-temperature, hot-water, mode, party, economy and circulation setters, including the HK1/HK2 naming aliases used by Vitoladens installations. Add custom commands explicitly to allowed_setters; an empty list disables writes. Maintenance, counter and raw coding setters are not enabled by default. Names are case-sensitive. Poll names start with get, diag, probe, lese or read. The broker must support MQTT 5. Retained commands and expired queued commands are rejected.
- **TLS:** Set mqtt_tls to true with an explicit hostname and optional mqtt_ca_file (relative to /config). Default TLS port 8883, unless mqtt_port is specified. The hostname and CA are verified; no insecure mode. The normal local broker configuration remains supported without TLS.
- **Timeouts:** command_timeout is the legacy ceiling used to derive default poll_timeout (at most 120s) and setter_timeout (at most 20s). lock_timeout defaults to 45s. Override individually only where necessary. setter_min_interval defaults to one second; writes older than 30s are dropped. Poll batches publish only after every response is validated.
- **Credentials:** No MQTT password in command arguments or exported shell variables; a private runtime file is removed on ordinary shutdown. Supervisor options and Bashio's own cache remain trusted secret storage; the container root user can read them.
- **Watchdog:** Health checks include the fastest poll, all individual groups and the subscribed MQTT client. Enable the Supervisor watchdog after validating the broker and daemon in your installation. A prolonged external outage can otherwise cause restart loops.
- **Release:** CI runs on amd64 and arm64; fixable HIGH/CRITICAL vulnerabilities and detected secrets block release. Unfixed findings remain in the full scan for manual review. Signed GHCR release images are not selected in config.yaml until publication and Home Assistant pull have been verified. Weekly security builds do not overwrite stable version tags.

# Home Assistant Add-on: Vcontrol add-on

This app targets current 64-bit Home Assistant systems (`aarch64`, `amd64`). The bundled vcontrold and vclient come from the maintainer fork (`anzimber/vcontrold`), based on upstream 0.98.36 and pinned to a full commit in the Dockerfile. Updating this app does not update a remote daemon.

## How to use
Once installed, the add-on fetches data from `vcontrold` and pushes it to the MQTT topic `openv` by executing the commands provided in the configuration and publishing the returned values into a corresponding topic for that specific command. A list of all possible commands and formats can be found in **/etc/vcontrold/vito.xml**.

Example: Command `getTempA` is executed and its return value is pushed into topic `openv/getTempA`.

If you want to set values / write to Vitodens, simply write to a topic that has the name of the setter command as specified in **/etc/vcontrold/vito.xml**.

Example: Writing a value to the topic `openv/setTempWWsoll` will set the target temperature for hot water to a new value. When a matching getter is configured, the bridge reads and publishes the actual value immediately after a successful write; regular polling remains the fallback.

## Configuration

### Add-On Configuration
In the configuration section, you have 2 choices to connect to your **Vitodens** device using an **Optolink** interface:
1. For a locally connected **Optolink** USB serial cable or UART, select the adapter in `serial_device`. Supervisor maps only that device. Prefer `/dev/serial/by-id/...` where available.
2. For a remotely running **vcontrold**, set `vcontrol_host` and `vcontrol_port` and leave `serial_device` unset. No host USB/UART access is needed.
3. For a network Optolink adapter with a local daemon, leave `serial_device` unset, keep `vcontrol_host` local and set `tty` to the adapter's `host:port`.

**Migration from 1.15.x:** local serial users must select their adapter in the new `serial_device` option before starting the updated app. The old `tty` string is kept for network adapters and already available character devices; it does not grant access to host devices. Remote users need no changes. Broad USB and UART mappings are disabled; raw USB (non-TTY) devices are not supported by this selector. AppArmor is enabled. Keep Protection mode on.

Select a _refresh rate_ that provides the default polling interval and the _device id_ (typically also seen in the device identifier string) which is used to select the correct mapping for the commands that are executed.
 

The commands section can be edited and extended in YAML mode, e.g.
```yaml
commands:
  - getTempA:FLOAT:30
  - getTempWWist:FLOAT:30
  - getTempWWsoll:FLOAT:300
  - getTempKist:FLOAT
  - getTempKsoll:FLOAT
  - getTempVListM1:FLOAT
  - getTempVListM2:FLOAT
  - getTempRL17A:FLOAT
  - getTempAbgas:FLOAT
  - getTempKol:FLOAT
  - getTempSpu:FLOAT
  - getTempRaumNorSollM1:FLOAT
  - getTempRaumNorSollM2:FLOAT
  - getTempRaumRedSollM1:FLOAT
  - getTempRaumRedSollM2:FLOAT
  - getBrennerStatus:FLOAT
  - getBrennerStarts:FLOAT
  - getBrennerStunden1:FLOAT
  - getBrennerStunden2:FLOAT
  - getPumpeStatusM1:FLOAT
  - getPumpeStatusSp:FLOAT
  - getPumpeStatusZirku:FLOAT
  - getPumpeStatusM2:FLOAT
  - getError0:STRING
  - getError1:STRING
  - getError2:STRING
  - getError3:STRING
  - getError4:STRING
  - getError5:STRING
  - getError6:STRING
  - getError7:STRING
  - getError8:STRING
  - getError9:STRING
  - getNeigungM1:FLOAT
  - getNeigungM2:FLOAT
  - getNiveauM1:FLOAT
  - getNiveauM2:FLOAT
  - getBetriebPartyM1:STRING
  - getBetriebPartyM2:STRING
  - getTempPartyM1:FLOAT
  - getTempPartyM2:FLOAT
  - getBetriebSparM1:STRING
  - getBetriebSparM2:STRING
  - getTimerM1Mo:STRING
  - getTimerM2Mo:STRING
  - getTimerWWMo:STRING
```

Each list entry uses the format `command:TYPE`.
Use `FLOAT` for numeric values and `STRING` for text payloads such as error codes, timer definitions, or string-like status values that should stay strings in MQTT clients.

### Integration into Home Assistant
To create entities in Home Assistant, you need to configure MQTT sensors - short example with getters and setters (taken from https://github.com/Alexandre-io/homeassistant-vcontrol/issues/7):
```yaml
mqtt:
  binary_sensor:
    - name: "Status Zirklulationspumpe"
      unique_id: "vcontroldgetPumpeStatusZirku"
      state_topic: "openv/getPumpeStatusZirku"
      device_class: running
      value_template: "{% if(value | int == 0) %}OFF{% else %}ON{% endif %}"
      device:
        identifiers: vcontrold
        manufacturer: Viessmann
  sensor:
    - name: "Aussentemperatur"
      unique_id: "vcontroldgetTempA"
      device_class: temperature
      state_topic: "openv/getTempA"
      unit_of_measurement: "°C"
      value_template: |-
        {{ value | float | round(2) }}
      device:
        identifiers: vcontrold
        manufacturer: Viessmann

  switch:
    - name: "Betriebsart Party"
      unique_id: "vcontroldgetBetriebPartyM1"
      state_topic: "openv/getBetriebPartyM1"
      command_topic: "openv/setBetriebPartyM1"
      device:
        identifiers: vcontrold
        manufacturer: Viessmann
      value_template: | 
        {{ value | float | round(0) }}
      payload_on: "1"
      payload_off: "0"
      state_on: "1"
      state_off: "0"
```
### Custom vito.xml / vcontrold.xml configuration file

The add-on uses the public add-on config folder for custom XML files. It verifies the existence of `vito.xml` and `vcontrold.xml` during startup.

Place the files in the Home Assistant path:
```
addon_configs/<repository_id>_vcontrold/vito.xml
addon_configs/<repository_id>_vcontrold/vcontrold.xml
```

Version 1.17.0 removes the broad Home Assistant configuration mount. Before upgrading a local daemon, migrate any files in the former legacy folder to the dedicated read-only app configuration mount.

The repository ID is part of the directory name shown by Home Assistant; it is not
literally `vcontrold`. For a local installation the prefix is `local`. Inside the
container this directory is mounted at `/config`. Custom files in `/config` take precedence over the bundled defaults. Your
original XML files are never rewritten.

### Reliability and recovery (1.17.0)

- For USB Optolink adapters, prefer the stable `/dev/serial/by-id/...` path shown in
  **Settings → System → Hardware**. `/dev/ttyUSB0` can identify a different adapter
  after a host reboot. The extension waits for a missing local serial device and
  retries daemon failures. Network serial endpoints (`host:port`) remain supported.
- Each command can optionally specify its own polling interval in seconds, for example
  `getTempA:FLOAT:30` or `getError0:STRING:3600`. Entries without an interval
  continue to use `refresh`. Valid intervals are 1–86400 seconds.
- The add-on runs due command groups sequentially through one `vclient` publisher;
  it does not start overlapping read cycles. A command group may run later than its
  configured interval if a previous vcontrold read is still in progress. A failed
  group is retried after the default `refresh` interval; the healthcheck tracks each
  group's last successful poll independently.
- `refresh` is the default interval for commands that do not specify one (1–86400 seconds).
  `poll_timeout`, `setter_timeout` and `lock_timeout` bound the read, write and lock durations separately. A failed poll is retried; setters are never automatically replayed after a timeout.
- The internal MQTT service is optional when `mqtt_host` specifies an external broker.
  Without `mqtt_host`, the extension waits for Supervisor's MQTT service and refreshes
  its credentials after connection failures. Install/start Mosquitto or configure an
  external broker if that waiting message persists.
- States are published with QoS 1 and retain enabled. Home Assistant receives the last
  known value when it reconnects. This value can be old if the boiler is offline:
  consider `expire_after` on MQTT sensors, adjusted to your polling interval.
  MQTT setter messages must be sent **without retain**; retained setters are ignored
  both on reconnect and during live delivery. Send one explicitly allowed setter per message, without commas or control characters.
- Enable **Start on boot** and **Watchdog** in the extension's information tab.
  Existing user choices are preserved by an update. The Docker healthcheck tracks
  actual MQTT publications, not merely a running process or open TCP port. With the
  watchdog enabled, Supervisor can restart an unhealthy container.
- Each poll group has a health budget of `max(180, 2 × interval + poll_timeout + 60)` seconds; the fastest group also defines the global budget. First polls have a finite startup budget based on group count. The subscriber heartbeat must be fresh. Docker checks every 30 seconds with three consecutive failures and a five-minute start period.

### If values stop after a Home Assistant update

1. Check the extension log. `Published N values to MQTT` confirms broker receipt.
   `MQTT publication failed` identifies the broker/authentication side;
   `vclient read timed out` identifies the daemon/Optolink side;
   `Waiting for serial device` identifies USB enumeration or a changed device path.
2. Check the Mosquitto and Supervisor logs at the same timestamp. Distinguish a Core
   restart from an OS/host restart: only the latter normally re-enumerates USB devices.
3. Check the configured `state_topic`, `mqtt_topic` and broker address. The daemon
   can keep running while publication fails. Enable Watchdog for sustained failures.
4. For a support report, include Core, Supervisor, OS and extension versions; local
   USB, network Optolink or remote daemon mode; and relevant logs with credentials removed.

For maintainers, see the [local test instructions](../README.md#development).
