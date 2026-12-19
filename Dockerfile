FROM debian:bookworm-slim AS scannerbuild
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev linux-libc-dev
COPY dcp7030.c /tmp/
RUN gcc -O2 -Wall /tmp/dcp7030.c -o /dcp7030

FROM node:22-bookworm-slim AS qrbuild
WORKDIR /qr
RUN npm install --ignore-scripts --no-audit --no-fund jsqr@1.4.0

FROM python:3.12-slim-bookworm AS web
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata cups-client cups cups-ppdc cups-filters ghostscript printer-driver-brlaser sane-utils libsane1 && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /opt/printly-ppd && ppdc -d /opt/printly-ppd /usr/share/cups/drv/brlaser.drv && chmod -R a+rX /opt/printly-ppd && chmod 755 /usr/lib/cups/backend-available/usb
COPY --from=scannerbuild /dcp7030 /usr/local/bin/dcp7030
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data /link && chown 10001:10001 /data /link
COPY app.py hardware.py lan.py start.sh ./
COPY templates templates
COPY static static
COPY --from=qrbuild /qr/node_modules/jsqr/ static/jsqr/
USER 10001:10001
CMD ["sh","start.sh"]

FROM python:3.12-slim-bookworm AS radio
RUN apt-get update && apt-get install -y --no-install-recommends hostapd dnsmasq-base iproute2 nftables network-manager && rm -rf /var/lib/apt/lists/*
RUN mkdir /link && chown 10001:10001 /link
RUN pip install --no-cache-dir "zeroconf>=0.145,<1"
COPY radio.py mdns.py lan.py lan_portal.py /
CMD ["python","-u","/radio.py"]
