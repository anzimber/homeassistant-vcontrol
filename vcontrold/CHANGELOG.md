## 1.17.1

- Isolate failed, missing and duplicate poll records without publishing unvalidated values. Reject ambiguous framing and foreign commands; SET readback stays strict.
- Retry failed commands in isolation with bounded backoff between scheduled full polls. Preserve valid retained values and never invent error values.
- Publish per-group diagnostic JSON to `<mqtt_topic>/pollHealth<interval>`; separate read, protocol and MQTT failures, distinguish partial progress from total communication loss.
- Maintain original MQTT measurement topics, security configuration and register XML.

## 1.17.0

- Explicit MQTT SET allowlist, configurable rate limit and expiry; reject retained writes both at subscription and live delivery.
- Persistent MQTT v5 QoS 1 publisher with broker acknowledgements, private 0600 credentials, optional certificate-verified TLS.
- Validate complete poll responses against configured commands and types; bound input sizes, polling, writes, readback and lock acquisition.
- Remove broad Home Assistant configuration mount. Local installations using legacy XML must copy it to the app configuration directory before upgrading. Remote daemon installations are unaffected.
- Use S6-RC supervision, per-group and subscriber health checks, multi-stage build and digest-pinned base image.
- Add custom AppArmor profile, CI security scan and SBOM, gated signed image publishing, weekly clean security rebuilds.
- Remove unused base-image tempio executable to eliminate its Go dependency exposure; retain full vulnerability reporting.
- No changes to the external vcontrold daemon or bundled register XML.

<!-- https://developers.home-assistant.io/docs/add-ons/presentation#keeping-a-changelog -->

## 1.16.0

- Accept the maintained vclient fork's JSON null success marker and the legacy empty error string while rejecting missing/error responses. Add a real-client JSON contract regression test.
- Rely on Supervisor defaults for AppArmor, USB/UART and plain logging to satisfy the current app linter without broadening access.

- Update the Home Assistant Debian Trixie base to 2026.11.1; apply Debian stable/security upgrades at build time.
- Disable broad USB/UART access and provide an optional Supervisor-managed serial device selector. Local serial installations must select their adapter after upgrading; remote and network Optolink modes are unchanged.
- Enable AppArmor and migrate the deprecated addon_config map to app_config; keep both config mounts read-only.
- Schedule clean weekly dual-architecture builds, record installed Debian package versions and exercise reduced Linux capabilities in runtime tests.
- Build vcontrold and vclient from the maintainer fork, based on upstream 0.98.36, pinned to commit f6223f34bc558ca4c66704a4b4b7341f530f036e (not a released fork version). Do not change the external daemon, bundled register XML or MQTT topics.
- Use the renamed Home Assistant app linter v2.21.3 and pin workflow actions to verified commit SHAs.

## 1.15.2

- Immediately read and publish the actual value after a successful setter when a matching getter is configured.
- Log readback mismatches and failures separately from setter execution.
- Serialize polling and setter readback/publication to prevent stale MQTT updates.
- Add runtime regression tests for verified, mismatched and failed readbacks.

## 1.15.1

- Retry failed command groups on the default cadence instead of waiting for their full interval.
- Track health independently for each polling group so stale slow groups are detected.

## 1.15.0

- Allow an optional per-command polling interval in `command:TYPE:SECONDS` form.
- Schedule due groups sequentially to avoid overlapping vcontrold reads.
- Keep commands without an interval on the existing `refresh` cadence.

## 1.14.0

- Recover from MQTT service unavailability and broker restarts without halting the entire extension
- Bound vclient reads and writes with the optional `command_timeout` setting (default 120 seconds)
- Publish data directly with acknowledged, retained MQTT states; remove generated shell execution and misleading success logs
- Ignore retained setters and reject malformed or oversized writes; check daemon-reported errors
- Add a Docker healthcheck based on successful MQTT publications for Supervisor Watchdog recovery
- Wait for local serial devices while preserving network Optolink support; honor the configured local daemon port
- Validate polling intervals, ports, command types and device IDs; preserve custom and legacy XML configurations
- Update the Debian base to `trixie-2026.08.0` and migrate the retired Home Assistant builder to native Docker BuildKit
- Test both supported architectures before publishing their images; add real vclient/Mosquitto regression tests and ShellCheck
- Correct configuration paths and Home Assistant MQTT examples in the documentation

## 1.13.4

- Fix startup failure when using a legacy custom `vito.xml` from `/homeassistant/vcontrold`

## 1.13.3

- Fix MQTT publishing for `STRING` commands so text payloads stay strings in MQTT clients such as MQTT Explorer
- Clarify the `commands` configuration format in the add-on documentation and translated option descriptions

## 1.13.2

- Fix parsing of the Home Assistant `commands` list so all configured commands are loaded again

## 1.13.1

- Fix compatibility with custom `vcontrold.xml` files that still use legacy or relative `vito.xml` XInclude paths

## 1.13.0

- Align the add-on with current Home Assistant 2026 / Supervisor conventions
- Switch custom XML handling to `addon_config` with legacy `config/vcontrold` fallback
- Fix MQTT setter topic parsing, string publishing, and runtime script robustness
- Move runtime-generated files to `/run/vcontrold` and simplify the Docker build

## 1.12.5

- Code Optimization

## 1.11.0

- Allow custom vcontrold.xml

## 1.10.1

- Improve logging (@ppuetsch)

## 1.10.0

- Fix build

## 1.9.0

- Allow custom vito.xml
- Upgrade debian to bookworm

## 1.8.4

- Added polish translation (@Qbunjo)

## 1.8.3

- Deactivated exposed port by default for security reasons (@Schm1tz1)

## 1.8.2

- Fix error code check (@ppuetsch)
- Make scripts executable (@ppuetsch)

## 1.8.1

- Added vclient error handling

## 1.8.0

- Set vcontrol host&port as optional configuration
- Fix Vcontrold boot sequence

## 1.7.0

- Added feature to make mqtt broker configurable (@ppuetsch)
- Added command setBetriebArtM1 for V200KW1 (@Razzer90)

## 1.6.0

- Added feature to switch to remote vcontrold (@Schm1tz1)

## 1.5.1

- Add DE translation (@Schm1tz1)
- Update docs (@Schm1tz1 & @Bjoern3003)

## 1.5.0

- Add debug config

## 1.4.0

- Add new devices

## 1.3.5

- Add configs

## 1.2.3

- First beta release

## 1.0.0

- Initial release
