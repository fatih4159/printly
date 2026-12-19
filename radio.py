import os
import time
import signal
import json
import re
import subprocess as sp
from pathlib import Path

iface = os.getenv("WIFI_INTERFACE", "wlan0")
country = os.getenv("COUNTRY", "DE")
if not re.fullmatch(r"[a-zA-Z0-9_-]{1,15}", iface) or not re.fullmatch("[A-Z]{2}", country):
    raise ValueError("WIFI_INTERFACE / COUNTRY")
link = Path("/link")
children = []
os.umask(0o077)


def run(*args, check=True, **kwargs):
    return sp.run(args, check=check, timeout=12, text=True, **kwargs)


def status(msg):
    tmp = link / "radio.tmp"
    tmp.write_text(msg)
    tmp.chmod(0o644)
    tmp.replace(link / "status")


def stop():
    for process in children:
        process.terminate()
        try:
            process.wait(3)
        except sp.TimeoutExpired:
            process.kill()
            process.wait()
    children.clear()
    run("ip","link","set",iface,"down",check=False)
    run("ip","addr","del","10.77.0.1/24","dev",iface,check=False)
    Path("/run/printly/ap.conf").unlink(missing_ok=True)


def start(job):
    key = job["key"]
    i = job["id"]
    if not re.fullmatch("[a-f0-9]{20}",key) or i != 0:
        raise ValueError
    Path("/run/printly/ap.conf").write_text(f"""interface={iface}
driver=nl80211
country_code={country}
ssid=Printly
hw_mode=g
channel=6
ap_isolate=1
max_num_sta=12
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase={key}
""")
    run("ip","addr","replace","10.77.0.1/24","dev",iface)
    run("ip","link","set",iface,"up")
    children.append(sp.Popen(["hostapd","/run/printly/ap.conf"]))
    children.append(sp.Popen(["dnsmasq","-k","--conf-file=/dev/null","--bind-interfaces",
        "--interface="+iface,"--except-interface=lo","--no-resolv","--no-hosts",
        "--address=/printly.local/10.77.0.1","--address=/#/10.77.0.1","--dhcp-range=10.77.0.10,10.77.0.60,10m",
        "--dhcp-option=3,10.77.0.1","--dhcp-option=6,10.77.0.1","--dhcp-leasefile=/run/printly/leases"]))
    time.sleep(1)
    children.append(sp.Popen(["python","-u","/mdns.py"]))


def quit_service(*_):
    raise SystemExit


signal.signal(signal.SIGTERM, quit_service)
signal.signal(signal.SIGINT, quit_service)
run("ip","link","show",iface)
if run("nmcli","-g","GENERAL.STATE","dev","show",iface,capture_output=True).stdout.startswith("100"):
    raise SystemExit("WLAN ist verbunden. Bitte dedizierten freien Adapter verwenden.")
run("nmcli","dev","set",iface,"managed","no")
current = None
lan_portal = None
try:
    stop()
    run("nft","delete","table","inet","printly",check=False,stderr=sp.DEVNULL)
    run("nft","-f","-",input=f"""
table inet printly {{
 chain redirect_http {{
  type nat hook prerouting priority -110; policy accept;
  iifname "{iface}" ip daddr 10.77.0.1 tcp dport 80 redirect to :8080
 }}
 chain local {{
  type filter hook input priority -10; policy accept;
  iifname != "{iface}" tcp dport 8080 drop
  iifname "{iface}" udp dport 67 accept
  iifname "{iface}" ip daddr {{ 224.0.0.251, 10.77.0.1 }} udp dport 5353 accept
  iifname "{iface}" ip daddr 10.77.0.1 udp dport 53 accept
  iifname "{iface}" ip daddr 10.77.0.1 tcp dport {{ 53, 8080 }} accept
  iifname "{iface}" drop
 }}
 chain isolation {{
  type filter hook forward priority -10; policy accept;
  iifname "{iface}" drop
  oifname "{iface}" drop
 }}
}}
""")
    lan_portal = sp.Popen(["python","-u","/lan_portal.py"])
    while True:
        job = json.loads((link/"desired").read_text()) if (link/"desired").exists() else {}
        target = (job.get("id"), job.get("key")) if job.get("status")=="shared" else None
        if current != target:
            status("starting")
            if current and not target:
                time.sleep(3)
            stop()
            if target:
                start(job)
            current = target
        if any(p.poll() is not None for p in children):
            raise RuntimeError("WLAN-Dienst beendet")
        status(job.get("status", str(current[0])) if current else "idle")
        time.sleep(1)
except Exception:
    status("Fehler beim WLAN-Start. Portainer-Logs prüfen.")
    raise
finally:
    if lan_portal and lan_portal.poll() is None:
        lan_portal.terminate()
        try:
            lan_portal.wait(4)
        except sp.TimeoutExpired:
            lan_portal.kill()
            lan_portal.wait()
    stop()
    run("nft","delete","table","inet","printly",check=False)
    run("nmcli","dev","set",iface,"managed","yes",check=False)
