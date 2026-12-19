"""Resolve a management address without exposing the admin site on the guest AP."""
import fcntl
import os
import socket
import struct
import sys
import time
from ipaddress import IPv4Address, IPv4Network

PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
GUEST = IPv4Network("10.77.0.0/24")


def address(interface):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            data = fcntl.ioctl(sock, 0x8915, struct.pack("256s", interface.encode()))
            return socket.inet_ntoa(data[20:24])
        except OSError:
            return None


def resolve(configured, interface, wifi):
    if not interface or interface == wifi or len(interface.encode()) > 15:
        raise ValueError("ADMIN_INTERFACE muss ein eigener LAN-Adapter sein.")
    automatic = configured.lower() == "auto"
    if not automatic:
        ip = IPv4Address(configured)
        if ip in GUEST or ip.is_unspecified or ip.is_multicast:
            raise ValueError("ADMIN_IP muss eine einzelne lokale Verwaltungsadresse sein.")
    lan = address(interface)
    if lan and IPv4Address(lan) not in GUEST and any(IPv4Address(lan) in n for n in PRIVATE):
        if automatic:
            return lan
    else:
        lan = None
    if not automatic:
        with socket.socket() as test:
            try:
                test.bind((configured, 0))
                return configured
            except OSError:
                pass
    raise RuntimeError(f"ADMIN_IP={configured} nicht verfügbar. {interface}: {lan or 'keine private LAN-IP'}. "
                       "In Portainer ADMIN_IP=auto und ADMIN_INTERFACE prüfen.")


if __name__ == "__main__":
    while True:
        try:
            print(resolve(os.getenv("ADMIN_IP", "auto").strip(), os.getenv("ADMIN_INTERFACE", "eth0"),
                          os.getenv("WIFI_INTERFACE", "wlan0")))
            break
        except RuntimeError as error:
            print(f"Printly: {error} Neuer Versuch in 10 s.", file=sys.stderr)
            time.sleep(10)
