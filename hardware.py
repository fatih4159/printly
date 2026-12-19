"""Discover local devices and print over USB without a running CUPS scheduler."""
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

USB = "/usr/lib/cups/backend-available/usb"
DRIVERS = Path("/opt/printly-ppd")


def model_key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower()).removesuffix("series")


def drivers():
    result = {}
    for ppd in DRIVERS.glob("*.ppd"):
        match = re.search(r'^\*ModelName:\s*"([^"]+)"',ppd.read_text(errors="replace"),re.M)
        if match:
            name = model_key(match[1]).removeprefix("brother")
            result[name] = str(ppd)
    return result


def probe(command):
    return subprocess.run(command, env={**os.environ,"LC_ALL":"C"}, check=True,
                          capture_output=True, timeout=15, text=True, errors="replace").stdout


def usb_devices():
    found = {}
    supported = drivers()
    for line in probe([USB]).splitlines():
        fields = line.split()
        if len(fields)<2 or not fields[1].startswith("usb://"):
            continue
        uri = fields[1]
        parts = urlsplit(uri)
        brand = unquote(parts.netloc)
        model = unquote(parts.path.lstrip("/"))
        name = f"{brand} {model}"
        driver = supported.get(model_key(model).removeprefix("brother")) if brand.lower()=="brother" else None
        if uri in found:
            driver = None
        found[uri] = (name,driver)
    return found


def discover():
    printers, scanners, notes = {}, {}, []
    try:
        for line in probe(["lpstat","-p"]).splitlines():
            if line.startswith("printer ") and len(line.split())>=2:
                queue = line.split()[1]
                printers["cups:"+queue] = "CUPS · "+queue
    except (OSError,subprocess.SubprocessError):
        notes.append("Keine CUPS-Warteschlangen erreichbar.")
    try:
        for uri,(name,driver) in usb_devices().items():
            if driver:
                printers[uri] = "USB · "+name
            else:
                notes.append(name+" · kein eindeutiges USB-Druckziel mit passendem brlaser-Treiber. Bitte über CUPS einrichten.")
    except (OSError,subprocess.SubprocessError):
        notes.append("USB-Suche fehlgeschlagen. Berechtigungen prüfen.")
    try:
        for line in probe(["scanimage","-L"]).splitlines():
            match = re.match(r"^device [`'](.+)' is (.+)$",line)
            if match:
                scanners[match[1]] = match[2]
    except (OSError,subprocess.SubprocessError):
        notes.append("SANE-Suche fehlgeschlagen. Treiber und USB-Rechte prüfen.")
    for key, path in brother_scanners().items():
        scanners[key] = "Brother DCP-7030 · USB direkt (experimentell)"
        if not os.access(path, os.R_OK | os.W_OK):
            notes.append(f"{path} · USB-Rechte prüfen (SCANNER_GID).")
    if not scanners:
        notes.append("Kein SANE-Scanner gefunden. Kamera und Import bleiben verfügbar.")
    return printers, scanners, notes


def print_usb(uri, path, job, copies, orientation):
    # Recheck the exact URI and model before converting any customer data.
    name, ppd = usb_devices().get(uri,(None,None))
    if not ppd:
        raise FileNotFoundError("USB-Drucker fehlt oder Treiber nicht verfügbar")
    direction = "4" if orientation=="landscape" else "3"
    with tempfile.TemporaryFile() as output:
        subprocess.run(["/usr/sbin/cupsfilter","-p",ppd,"-e","-i","application/pdf",
                        "-m","printer/printly","-o","media=A4","-o","fit-to-page",
                        "-o","orientation-requested="+direction,str(path)],
                       stdout=output,stderr=subprocess.PIPE,timeout=45,check=True)
        if not output.tell():
            raise OSError("Leere Druckdaten")
        output.seek(0)
        # With stdin instead of a filename the backend cannot rewind for copies.
        # Supply a seekable descriptor as filename, keeping the temporary file anonymous.
        subprocess.run([USB,str(job),"printly",f"Printly-{job}",str(copies),"",
                        f"/proc/self/fd/{output.fileno()}"],pass_fds=(output.fileno(),),
                       env={**os.environ,"DEVICE_URI":uri,"PPD":ppd},
                       capture_output=True,timeout=50,check=True)
    return "USB · "+name


DCP_PREFIX = "dcp7030:"
USB_SYS = Path("/sys/bus/usb/devices")


def brother_scanners():
    devices = {}
    for entry in USB_SYS.glob("*"):
        try:
            if (entry / "idVendor").read_text().strip() != "04f9" or (
                    entry / "idProduct").read_text().strip() != "01ea":
                continue
            bus = int((entry / "busnum").read_text())
            address = int((entry / "devnum").read_text())
            devices[f"{DCP_PREFIX}{bus:03d}:{address:03d}"] = f"/dev/bus/usb/{bus:03d}/{address:03d}"
        except (OSError, ValueError):
            continue
    return devices


class ScanError(OSError):
    pass


def brother_image(device):
    from PIL import Image
    path = brother_scanners().get(device)
    if not path:
        raise ScanError("USB-Adresse geändert oder Gerät getrennt. Unter Geräte erneut suchen und speichern.")
    try:
        raw = subprocess.run(["/usr/local/bin/dcp7030", path], timeout=85,
                             capture_output=True, check=True).stdout
    except subprocess.TimeoutExpired as exc:
        raise ScanError("Keine Antwort nach 85 Sekunden.") from exc
    except subprocess.CalledProcessError as exc:
        msg = (exc.stderr or b"").decode(errors="replace").strip()[:250]
        if "errno 13:" in msg or "errno 1:" in msg:
            try:
                gid = os.stat(path).st_gid
                msg += f" USB-Gruppe {gid}, Containergruppen {os.getgroups()}. USB-Rechte und SCANNER_GID prüfen."
            except OSError:
                msg += " USB-Rechte prüfen."
        elif "errno 16:" in msg:
            msg += " Gerät belegt. Druck oder anderen Scan beenden."
        elif exc.returncode == -14:
            msg = "Zeitlimit von 80 Sekunden erreicht."
        raise ScanError(msg or f"USB-Helfer beendet (Code {exc.returncode}).") from exc
    except OSError as exc:
        raise ScanError(f"USB-Helfer nicht startbar (errno {exc.errno}). Web-Image neu bauen.") from exc
    width = int.from_bytes(raw[1:3], "little")
    stride = width + 3
    height, tail = divmod(len(raw), stride)
    if not (2300 <= width <= 2550 and 3300 <= height <= 3600 and not tail):
        raise ScanError(f"A4-Daten unvollständig ({len(raw)} Bytes, {width} × {height}, Rest {tail}).")
    header = b"@" + raw[1:3]
    if any(raw[i:i+3] != header for i in range(0, len(raw), stride)):
        raise ScanError(f"Unerwartetes Zeilenformat bei {width} × {height}.")
    return Image.frombytes("L", (width, height), raw[3:], "raw", "L", stride, 1)
