#!/usr/bin/with-contenv bashio

REFRESH_RATE=$(bashio::config 'refresh')
COMMAND_TIMEOUT=120
VCONTROL_HOST=localhost
VCONTROL_PORT=3002
if bashio::config.has_value 'command_timeout'; then
    COMMAND_TIMEOUT=$(bashio::config 'command_timeout')
fi
if bashio::config.has_value 'vcontrol_host'; then
    VCONTROL_HOST=$(bashio::config 'vcontrol_host')
fi
if bashio::config.has_value 'vcontrol_port'; then
    VCONTROL_PORT=$(bashio::config 'vcontrol_port')
fi

if [[ ! "${REFRESH_RATE}" =~ ^[1-9][0-9]{0,4}$ ]] || (( REFRESH_RATE > 86400 )); then
    bashio::exit.nok "refresh must be between 1 and 86400 seconds."
fi
if [[ ! "${COMMAND_TIMEOUT}" =~ ^[1-9][0-9]{0,3}$ ]] || (( COMMAND_TIMEOUT > 3600 )); then
    bashio::exit.nok "command_timeout must be between 1 and 3600 seconds."
fi
if [[ ! "${VCONTROL_PORT}" =~ ^[1-9][0-9]{0,4}$ ]] || (( VCONTROL_PORT > 65535 )); then
    bashio::exit.nok "vcontrol_port must be between 1 and 65535."
fi
# Legacy command_timeout remains a ceiling, not an unbounded write timeout.
POLL_TIMEOUT=$(( COMMAND_TIMEOUT < 120 ? COMMAND_TIMEOUT : 120 ))
SETTER_TIMEOUT=$(( COMMAND_TIMEOUT < 20 ? COMMAND_TIMEOUT : 20 ))
LOCK_TIMEOUT=45
if bashio::config.has_value 'poll_timeout'; then POLL_TIMEOUT=$(bashio::config 'poll_timeout'); fi
if bashio::config.has_value 'setter_timeout'; then SETTER_TIMEOUT=$(bashio::config 'setter_timeout'); fi
if bashio::config.has_value 'lock_timeout'; then LOCK_TIMEOUT=$(bashio::config 'lock_timeout'); fi
for setting in POLL_TIMEOUT SETTER_TIMEOUT LOCK_TIMEOUT; do
    [[ "${!setting}" =~ ^[1-9][0-9]{0,2}$ ]] || bashio::exit.nok "Invalid ${setting}."
done
(( POLL_TIMEOUT <= 600 && SETTER_TIMEOUT <= 120 && LOCK_TIMEOUT <= 600 )) || bashio::exit.nok "Timeout exceeds configured maximum."
export REFRESH_RATE COMMAND_TIMEOUT POLL_TIMEOUT SETTER_TIMEOUT LOCK_TIMEOUT VCONTROL_HOST VCONTROL_PORT
bashio::log.info "vcontrold endpoint: ${VCONTROL_HOST}:${VCONTROL_PORT}; poll timeout: ${POLL_TIMEOUT}s; setter timeout: ${SETTER_TIMEOUT}s; lock timeout: ${LOCK_TIMEOUT}s."
