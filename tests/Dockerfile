ARG ADDON_IMAGE=vcontrol-audit:local
FROM ${ADDON_IMAGE}
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 mosquitto mosquitto-clients shellcheck openssl \
    && rm -rf /var/lib/apt/lists/*
COPY tests /tests
# Ephemeral CI-only self-signed certificate. Never included in the release image.
RUN mkdir -p /config && openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
    -subj /CN=localhost -addext subjectAltName=DNS:localhost \
    -keyout /tests/runtime-test-key.pem -out /config/runtime-test-ca.pem
ENTRYPOINT ["python3", "/tests/test_runtime.py"]
