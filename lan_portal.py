"""Publish the admin portal on LAN without changing existing HTTP listeners."""
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address

from lan import GUEST, PRIVATE, resolve


class Redirect(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host", "").lower() not in ("printly.local","printly.local:80","printly.local."):
            self.send_error(404)
            return
        self.send_response(302)
        self.send_header("Location","http://printly.local:8787/login")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length","0")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class Landing(HTTPServer):
    def get_request(self):
        client, addr = super().get_request()
        client.settimeout(3)
        return client,addr

    def verify_request(self,request,addr):
        source = IPv4Address(addr[0])
        return source not in GUEST and any(source in network for network in PRIVATE)


def main():
    from zeroconf import Zeroconf, ServiceInfo, IPVersion
    stop = threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    while not stop.is_set():
        try:
            ip = resolve(os.getenv("ADMIN_IP","auto").strip(),os.getenv("ADMIN_INTERFACE","eth0"),
                         os.getenv("WIFI_INTERFACE","wlan0"))
            break
        except RuntimeError as err:
            print(err,flush=True)
            stop.wait(10)
    else:
        return
    if not any(IPv4Address(ip) in net for net in PRIVATE) or IPv4Address(ip) in GUEST:
        print("LAN-mDNS nur für private LAN-Adressen verfügbar.",flush=True)
        return
    try:
        landing = Landing((ip,80),Redirect)
    except OSError as err:
        landing = None
        print(f"LAN-Port 80 nicht verfügbar ({err}). http://printly.local:8787 verwenden.",flush=True)
    if os.getuid()==0:
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
    if landing:
        threading.Thread(target=landing.serve_forever,daemon=True).start()
    while not stop.is_set():
        try:
            with Zeroconf(interfaces=[ip],ip_version=IPVersion.V4Only) as zc:
                service = ServiceInfo("_http._tcp.local.","Printly Admin._http._tcp.local.",
                                      server="printly.local.",port=8787,parsed_addresses=[ip])
                zc.register_service(service)
                print(f"Admin im LAN http://printly.local:8787 ({ip})",flush=True)
                stop.wait()
                zc.unregister_service(service)
        except Exception as exc:
            print(f"LAN-mDNS fehlgeschlagen: {exc}. Ersatzadresse http://{ip}:8787/",flush=True)
            stop.wait(15)
    if landing:
        landing.server_close()


if __name__=="__main__":
    main()
