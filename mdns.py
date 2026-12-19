"""Publish the customer portal on the hotspot only."""
import signal
import threading

from zeroconf import IPVersion, ServiceInfo, Zeroconf

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
while not stop.is_set():
    try:
        with Zeroconf(interfaces=["10.77.0.1"], ip_version=IPVersion.V4Only) as zc:
            service = ServiceInfo("_http._tcp.local.", "Printly._http._tcp.local.",
                                  server="printly.local.", port=80, parsed_addresses=["10.77.0.1"])
            zc.register_service(service)
            print("Kundenportal http://printly.local/ aktiv", flush=True)
            stop.wait()
            zc.unregister_service(service)
    except Exception as exc:
        print(f"mDNS nicht verfügbar: {exc}. Ersatzadresse http://10.77.0.1/",flush=True)
        stop.wait(10)
