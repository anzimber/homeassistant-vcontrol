#!/usr/bin/with-contenv bashio

# Secrets are local shell variables only, then passed through a pipe to a
# private runtime file. They are never exported or passed as CLI arguments.
umask 077
MQTT_TOPIC=$(bashio::config 'mqtt_topic')
if [[ -z "${MQTT_TOPIC}" || "${MQTT_TOPIC}" == *['+#']* || "${MQTT_TOPIC}" =~ [[:space:][:cntrl:]] || "${MQTT_TOPIC}" == */ ]]; then
    bashio::exit.nok "mqtt_topic must be a non-empty topic prefix without wildcards, whitespace or trailing slash."
fi
MQTT_TLS=false
MQTT_CA=""
if bashio::config.true 'mqtt_tls'; then MQTT_TLS=true; fi
if bashio::config.has_value 'mqtt_ca_file'; then MQTT_CA=$(bashio::config 'mqtt_ca_file'); fi
unset MQTT_USER MQTT_PASSWORD
if bashio::config.has_value 'mqtt_host'; then
    MQTT_HOST=$(bashio::config 'mqtt_host')
    MQTT_PORT=1883
    if [[ "${MQTT_TLS}" == true ]]; then MQTT_PORT=8883; fi
    if bashio::config.has_value 'mqtt_port'; then MQTT_PORT=$(bashio::config 'mqtt_port'); fi
    MQTT_USER=""
    MQTT_PASSWORD=""
    if bashio::config.has_value 'mqtt_user'; then MQTT_USER=$(bashio::config 'mqtt_user'); fi
    if bashio::config.has_value 'mqtt_password'; then MQTT_PASSWORD=$(bashio::config 'mqtt_password'); fi
    bashio::log.info "Using configured MQTT Host: ${MQTT_HOST}:${MQTT_PORT}"
else
    if [[ "${MQTT_TLS}" == true ]]; then
        bashio::exit.nok "TLS requires an explicit MQTT hostname matching its certificate."
    fi
    while true; do
        bashio::cache.flush 'service.info.mqtt'
        if bashio::services.available mqtt \
            && MQTT_HOST=$(bashio::services mqtt host) \
            && MQTT_PORT=$(bashio::services mqtt port) \
            && MQTT_USER=$(bashio::services mqtt username) \
            && MQTT_PASSWORD=$(bashio::services mqtt password) \
            && [[ -n "${MQTT_HOST}" && "${MQTT_HOST}" != null && -n "${MQTT_PORT}" && "${MQTT_PORT}" != null ]]; then
            break
        fi
        bashio::log.warning "Waiting for the Supervisor MQTT service. Retrying in 5 seconds."
        sleep 5
    done
    [[ "${MQTT_USER}" != null ]] || MQTT_USER=""
    [[ "${MQTT_PASSWORD}" != null ]] || MQTT_PASSWORD=""
    bashio::log.info "Using internal MQTT Host: ${MQTT_HOST}:${MQTT_PORT}"
fi
if [[ ! "${MQTT_PORT}" =~ ^[1-9][0-9]{0,4}$ ]] || (( MQTT_PORT > 65535 )); then
    bashio::exit.nok "mqtt_port must be between 1 and 65535."
fi
if [[ -z "${MQTT_USER}" && -n "${MQTT_PASSWORD}" ]]; then
    bashio::exit.nok "MQTT password requires a username."
fi
MQTT_HELPER="${BASH_SOURCE[0]%/*}/mqtt_transport.py"
mkdir -p "${RUNTIME_DIR:-/run/vcontrold}"
if [[ -n "${MQTT_SETTINGS_FILE:-}" ]]; then rm -f -- "${MQTT_SETTINGS_FILE}"; fi
MQTT_SETTINGS_FILE=$(mktemp "${RUNTIME_DIR:-/run/vcontrold}/mqtt.XXXXXX")
if ! printf '%s\0' "${MQTT_HOST}" "${MQTT_PORT}" "${MQTT_TOPIC}" "${MQTT_USER}" "${MQTT_PASSWORD}" "${MQTT_TLS}" "${MQTT_CA}" | \
    python3 "${MQTT_HELPER}" settings "${MQTT_SETTINGS_FILE}"; then
    rm -f -- "${MQTT_SETTINGS_FILE}"
    bashio::exit.nok "Invalid MQTT transport configuration."
fi
unset MQTT_USER MQTT_PASSWORD
