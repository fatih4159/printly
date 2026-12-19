FROM python:3.12-slim-bookworm AS web
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata cups-client sane-utils libsane1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data /link && chown 10001:10001 /data /link
COPY app.py lan.py start.sh ./
COPY templates templates
COPY static static
USER 10001:10001
CMD ["sh","start.sh"]

FROM python:3.12-slim-bookworm AS radio
RUN apt-get update && apt-get install -y --no-install-recommends hostapd dnsmasq-base iproute2 nftables network-manager && rm -rf /var/lib/apt/lists/*
RUN mkdir /link && chown 10001:10001 /link
RUN pip install --no-cache-dir "zeroconf>=0.145,<1"
COPY radio.py mdns.py /
CMD ["python","-u","/radio.py"]
