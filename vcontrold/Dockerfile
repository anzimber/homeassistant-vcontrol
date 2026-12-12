# https://contributors.home-assistant.io/apps/guides/dockerfile/
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.11.1
FROM ${BUILD_FROM}

ARG BUILD_VERSION=dev
ARG BUILD_ARCH
LABEL \
    io.hass.version="${BUILD_VERSION}" \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.type="app" \
    io.hass.name="Vcontrol add-on" \
    io.hass.description="MQTT bridge for Viessmann vcontrold" \
    io.hass.url="https://github.com/anzimber/homeassistant-vcontrol" \
    org.opencontainers.image.title="Home Assistant Add-on: Vcontrol add-on" \
    org.opencontainers.image.description="MQTT bridge for Viessmann vcontrold." \
    org.opencontainers.image.source="https://github.com/anzimber/homeassistant-vcontrol" \
    org.opencontainers.image.licenses="Apache-2.0"

ARG VCONTROLD_REPOSITORY=https://github.com/anzimber/vcontrold.git
ARG VCONTROLD_REVISION=f6223f34bc558ca4c66704a4b4b7341f530f036e
LABEL org.opencontainers.image.vcontrold.source="${VCONTROLD_REPOSITORY}" \
      org.opencontainers.image.vcontrold.revision="${VCONTROLD_REVISION}" \
      org.opencontainers.image.vcontrold.upstream-version="0.98.36"

RUN \
    apt-get -o Acquire::Retries=3 update && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 upgrade -y --with-new-pkgs && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        build-essential \
        cmake \
        git \
        libxml2 \
        libxml2-dev \
        util-linux \
        mosquitto-clients && \
    git init /tmp/vcontrold && \
    git -C /tmp/vcontrold remote add origin "${VCONTROLD_REPOSITORY}" && \
    git -C /tmp/vcontrold fetch --depth 1 origin "${VCONTROLD_REVISION}" && \
    git -C /tmp/vcontrold checkout --detach FETCH_HEAD && \
    test "$(git -C /tmp/vcontrold rev-parse HEAD)" = "${VCONTROLD_REVISION}" && \
    cmake -S /tmp/vcontrold -B /tmp/vcontrold/build -DMANPAGES=OFF -DBUILD_TESTING=OFF && \
    cmake --build /tmp/vcontrold/build --parallel "$(nproc)" && \
    cmake --install /tmp/vcontrold/build && \
    apt-get purge -y --auto-remove \
        build-essential \
        cmake \
        git \
        libxml2-dev && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*

# Copy root filesystem
COPY rootfs /

HEALTHCHECK --interval=30s --timeout=5s --start-period=5m --retries=3 \
    CMD ["/bin/bash", "/etc/services.d/healthcheck.sh"]
