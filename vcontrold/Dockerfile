# https://contributors.home-assistant.io/apps/guides/dockerfile/
# Manifest digest verified on both amd64 and arm64 in the 1.16.0 build logs.
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.11.1@sha256:a7e1db1748f4b3c2d5c01d680f5f85ab32bfd3a0d320d1a9647e6a74e049ed9e
FROM ${BUILD_FROM} AS compile
ARG VCONTROLD_REPOSITORY=https://github.com/anzimber/vcontrold.git
ARG VCONTROLD_REVISION=f6223f34bc558ca4c66704a4b4b7341f530f036e
RUN apt-get -o Acquire::Retries=3 update && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        build-essential cmake git libxml2-dev && \
    git init /tmp/vcontrold && \
    git -C /tmp/vcontrold remote add origin "${VCONTROLD_REPOSITORY}" && \
    git -C /tmp/vcontrold fetch --depth 1 origin "${VCONTROLD_REVISION}" && \
    git -C /tmp/vcontrold checkout --detach FETCH_HEAD && \
    test "$(git -C /tmp/vcontrold rev-parse HEAD)" = "${VCONTROLD_REVISION}" && \
    cmake -S /tmp/vcontrold -B /tmp/vcontrold/build -DMANPAGES=OFF -DBUILD_TESTING=OFF && \
    cmake --build /tmp/vcontrold/build --parallel "$(nproc)" && \
    DESTDIR=/opt/vcontrol-install cmake --install /tmp/vcontrold/build

FROM ${BUILD_FROM}
ARG BUILD_VERSION=dev
ARG BUILD_ARCH
ARG VCONTROLD_REPOSITORY=https://github.com/anzimber/vcontrold.git
ARG VCONTROLD_REVISION=f6223f34bc558ca4c66704a4b4b7341f530f036e
LABEL io.hass.version="${BUILD_VERSION}" \
      io.hass.arch="${BUILD_ARCH}" \
      io.hass.type="app" \
      io.hass.name="Vcontrol add-on" \
      io.hass.description="MQTT bridge for Viessmann vcontrold" \
      io.hass.url="https://github.com/anzimber/homeassistant-vcontrol" \
      org.opencontainers.image.title="Home Assistant App: Vcontrol" \
      org.opencontainers.image.source="https://github.com/anzimber/homeassistant-vcontrol" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.vcontrold.source="${VCONTROLD_REPOSITORY}" \
      org.opencontainers.image.vcontrold.revision="${VCONTROLD_REVISION}" \
      org.opencontainers.image.vcontrold.upstream-version="0.98.36"
RUN apt-get -o Acquire::Retries=3 update && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 upgrade -y --with-new-pkgs && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        libxml2 util-linux python3 python3-paho-mqtt ca-certificates && \
    apt-get clean && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*
# The HA base includes the Go-built tempio utility. Vcontrol uses Bashio,
# Python and sed, not tempio. Remove the unused executable from the runtime
# filesystem rather than suppressing its dependency vulnerabilities.
RUN rm -f /usr/bin/tempio
COPY --from=compile /opt/vcontrol-install/ /
COPY rootfs /
# Keep sources in their historical tree for maintainers; don't let S6 start
# them twice through legacy discovery and the explicit S6-RC user bundle.
RUN mkdir -p /usr/local/lib/vcontrol/services && \
    mv /etc/services.d/command_utils.sh /etc/services.d/get_mqtt_settings.sh \
       /etc/services.d/get_vcontrold_settings.sh /etc/services.d/healthcheck.sh \
       /etc/services.d/mqtt_transport.py /etc/services.d/vcontrold \
       /etc/services.d/vclient_pub /etc/services.d/vclient_sub /usr/local/lib/vcontrol/services/
ENV PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK --interval=30s --timeout=5s --start-period=5m --retries=3 \
    CMD ["/bin/bash", "/usr/local/lib/vcontrol/services/healthcheck.sh"]
