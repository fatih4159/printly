import os
import zipfile
import hardware
import re
from decimal import Decimal
from datetime import datetime
from zoneinfo import ZoneInfo
import io
import time
import json
import secrets
import sqlite3
import subprocess
from pathlib import Path
from ipaddress import ip_address, ip_network

import qrcode
from flask import (Flask, request, session, abort, redirect, render_template,
                   send_file, g)
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from flask import flash

admin = Flask(__name__)
guest = Flask("guest", root_path=admin.root_path)
admin.secret_key = secrets.token_bytes(32)
admin.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                    PERMANENT_SESSION_LIFETIME=28800, MAX_CONTENT_LENGTH=21*1024**2)
guest.config["MAX_CONTENT_LENGTH"] = 21 * 1024**2
root = Path(os.getenv("DATA", "/data"))
link = Path(os.getenv("LINK", "/link"))
admin_pin = os.environ.get("ADMIN_PIN", "")
if not re.fullmatch(r"[0-9]{4}", admin_pin):
    raise ValueError("ADMIN_PIN in Portainer muss genau vier Ziffern enthalten.")
LOGIN_WINDOW = 15 * 60
LOGIN_LIMIT = 5
printer = os.getenv("PRINTER","")
Image.MAX_IMAGE_PIXELS = 24000000


def db():
    if "db" not in g:
        g.db = sqlite3.connect(root / "jobs.db", timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, created INTEGER, state TEXT,
            key TEXT, token TEXT, pages INTEGER, size INTEGER, receipt TEXT)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS scans(
            id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            customer TEXT, pin TEXT, attempts INTEGER DEFAULT 0, started INTEGER DEFAULT 0)""")
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("""CREATE TABLE IF NOT EXISTS acknowledgements(
            job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            version TEXT, confirmed INTEGER, channel TEXT)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS drafts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
            name TEXT, pages INTEGER, size INTEGER, pdf BLOB)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS billed_rates(
            job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            first_page INTEGER, next_page INTEGER)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS equipment(
            id INTEGER PRIMARY KEY, destination TEXT, scanner TEXT)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS tariffs(
            id INTEGER PRIMARY KEY, print_first INTEGER, print_next INTEGER,
            scan_first INTEGER, scan_next INTEGER)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS entries(
            job INTEGER REFERENCES jobs(id) ON DELETE CASCADE, name TEXT, pages INTEGER)""")
        g.db.execute("""CREATE TABLE IF NOT EXISTS totals(
            job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            copies INTEGER, orientation TEXT, amount INTEGER)""")
        g.db.execute("CREATE TABLE IF NOT EXISTS bundles(job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE, plan TEXT)")
        g.db.execute("""CREATE TABLE IF NOT EXISTS scan_modes(
            job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            mode TEXT, print_job INTEGER UNIQUE REFERENCES jobs(id) ON DELETE SET NULL)""")
        g.db.execute("CREATE TABLE IF NOT EXISTS hotspot(id INTEGER PRIMARY KEY, key TEXT)")
        g.db.execute("""CREATE TABLE IF NOT EXISTS access_attempts(
            job INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            attempts INTEGER NOT NULL DEFAULT 0)""")
        g.db.execute("CREATE TABLE IF NOT EXISTS failures(ts INTEGER)")
    return g.db


@admin.teardown_appcontext
@guest.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()


def now():
    return int(time.time())


@guest.template_filter("deletion_time")
@admin.template_filter("deletion_time")
def deletion_time(created):
    return datetime.fromtimestamp(created+86400,ZoneInfo("Europe/Berlin")).strftime("%d.%m.%Y um %H:%M Uhr")


def acknowledge(c,i,channel):
    c.execute("INSERT OR IGNORE INTO acknowledgements VALUES(?,?,?,?)",(i,"v1",now(),channel))


def acknowledged(i):
    return bool(db().execute("SELECT 1 FROM acknowledgements WHERE job=? AND version='v1'",(i,)).fetchone())


def active():
    return db().execute("""SELECT j.*,s.customer,s.pin,s.attempts,
        CASE WHEN j.state='open' THEN j.created+600 ELSE MIN(j.created+86400,s.started+900) END AS deadline
        FROM jobs j LEFT JOIN scans s ON j.id=s.id
        WHERE (j.state='open' AND j.created>?) OR
        (j.state IN ('scan','released') AND j.id NOT IN (SELECT job FROM scan_modes WHERE mode='direct') AND s.started>? AND j.created>?)
        ORDER BY j.id DESC LIMIT 1""",(now()-600,now()-900,now()-86400)).fetchone()


def customer_code(previous=None):
    while True:
        code = f"{secrets.randbelow(10000):04d}"
        if code not in (previous, admin_pin):
            return code


@admin.post("/orders/<int:i>/renew-code")
def renew_code(i):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        job = active()
        if not job or job["id"] != i or request.form.get("generation") != job["token"]:
            abort(409)
        c.execute("UPDATE jobs SET key=?,token=? WHERE id=?",
                  (customer_code(job["key"]),secrets.token_hex(24),i))
        c.execute("DELETE FROM drafts WHERE job=?",(i,))
        c.execute("DELETE FROM access_attempts WHERE job=?",(i,))
    return redirect(f"/orders/{i}",303)


def wifi_key():
    with db() as c:
        c.execute("INSERT OR IGNORE INTO hotspot VALUES(1,?)", (secrets.token_hex(10),))
        return c.execute("SELECT key FROM hotspot WHERE id=1").fetchone()[0]


def sync():
    payload = dict(id=0, status="shared", key=wifi_key())
    tmp = link / f"next-{os.getpid()}"
    tmp.write_text(json.dumps(payload))
    tmp.replace(link / "desired")


def cleanup():
    for path in root.glob("*.pdf"):
        if path.stem.isdigit() and not db().execute("SELECT 1 FROM jobs WHERE id=? AND (created>? OR state='sending')", (int(path.stem), now()-86400)).fetchone():
            path.unlink(missing_ok=True)
    with db() as c:
        c.execute("UPDATE jobs SET state='expired', key=NULL, token=NULL WHERE state='open' AND created<=?", (now()-600,))
        c.execute("""UPDATE jobs SET state='waiting', key=NULL, token=NULL
            WHERE state IN ('scan','released') AND id IN
            (SELECT id FROM scans WHERE started<=? AND id NOT IN (SELECT job FROM scan_modes WHERE mode='direct'))""",(now()-900,))
        c.execute("DELETE FROM jobs WHERE created<=? AND state!='sending'", (now()-86400,))
        c.execute("DELETE FROM drafts WHERE job IN (SELECT id FROM jobs WHERE state NOT IN ('open','scan','released'))")
        c.execute("DELETE FROM failures WHERE ts<=?", (now()-LOGIN_WINDOW,))


@admin.after_request
@guest.after_request
def headers(r):
    r.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                      "Referrer-Policy": "no-referrer",
                      "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return r


@admin.before_request
def guard():
    cleanup()
    if request.endpoint == "static":
        return
    if request.method == "POST" and (not session.get("csrf") or request.form.get("csrf") != session["csrf"]):
        abort(403)
    session.setdefault("csrf", secrets.token_hex(24))
    if request.endpoint != "login" and not session.get("ok"):
        return redirect("/login")


@admin.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            failures, oldest = c.execute("SELECT COUNT(*),MIN(ts) FROM failures").fetchone()
            if failures >= LOGIN_LIMIT:
                wait = max(1, oldest + LOGIN_WINDOW - now())
                return (render_template("login.html", error=f"Zu viele Fehlversuche. Bitte in {(wait+59)//60} Min. erneut versuchen."),
                        429, {"Retry-After":str(wait)})
            entered = request.form.get("pin","")
            if re.fullmatch(r"[0-9]{4}", entered) and secrets.compare_digest(entered, admin_pin):
                c.execute("DELETE FROM failures")
                session.clear()
                session.permanent = True
                session["ok"] = True
                return redirect("/")
            c.execute("INSERT INTO failures VALUES(?)", (now(),))
        return render_template("login.html", error="Die vierstellige PIN stimmt nicht."), 401
    return render_template("login.html")


@admin.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


def display_name(file):
    return file.filename.replace(chr(92),"/").split("/")[-1][:200] or "Dokument"


def rates():
    row = db().execute("SELECT * FROM tariffs WHERE id=1").fetchone()
    if row:
        return {k:row[k] for k in row.keys() if k != "id"}
    return dict(print_first=50,print_next=None,scan_first=25,scan_next=0)


def price(tariff, kind, pages):
    first, extra = tariff[kind+"_first"], tariff[kind+"_next"]
    if not pages or (pages>1 and extra is None):
        return None
    return first + (pages-1)*(extra or 0)


def snapshot(c,i,kind,copies,orientation):
    pages = c.execute("SELECT pages FROM jobs WHERE id=?", (i,)).fetchone()[0]
    tariff = rates()
    amount = price(tariff,kind,pages*copies)
    c.execute("INSERT OR REPLACE INTO billed_rates VALUES(?,?,?)",
              (i,tariff[kind+"_first"],tariff[kind+"_next"]))
    c.execute("INSERT OR REPLACE INTO totals VALUES(?,?,?,?)",(i,copies,orientation,amount))


@admin.template_filter("euro")
def euro(cents):
    return f"{cents//100},{cents%100:02d} €" if cents is not None else "–"


@admin.get("/prices/current")
def current_prices():
    return rates()


@admin.post("/prices")
def save_prices():
    values = []
    for key in ("print_first","print_next","scan_first","scan_next"):
        value = request.form.get(key,"").strip().replace(",",".")
        if not value and key=="print_next":
            values.append(None)
            continue
        if not re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,2})?",value):
            flash("Bitte gültige Eurobeträge mit höchstens zwei Nachkommastellen eingeben.")
            return redirect("/?view=prices")
        values.append(int(Decimal(value)*100))
    with db() as c:
        c.execute("INSERT OR REPLACE INTO tariffs(id,print_first,print_next,scan_first,scan_next) VALUES(1,?,?,?,?)",values)
    flash("Preise gespeichert.")
    return redirect("/?view=prices")


@admin.get("/")
@admin.get("/orders/<int:order_id>")
def home(order_id=None):
    job = active()
    locked = False
    if job and order_id == job["id"]:
        if not re.fullmatch(r"[0-9]{4}", job["key"] or "") or job["key"] == admin_pin:
            with db() as c:
                c.execute("UPDATE jobs SET key=? WHERE id=? AND token=?",
                          (customer_code(),order_id,job["token"]))
            job = active()
        locked = bool(db().execute("SELECT 1 FROM access_attempts WHERE job=? AND attempts>=5",(order_id,)).fetchone())
    status = (link / "status").read_text() if (link / "status").exists() else ""
    ready = status == "shared" and time.time()-(link/"status").stat().st_mtime < 6
    tariff = rates()
    entries = {}
    args = () if order_id is None else (order_id,)
    for entry in db().execute("SELECT * FROM entries " + ("WHERE job=? " if args else "") + "ORDER BY rowid",args):
        entries.setdefault(entry["job"],[]).append(entry)
    modes = {r["job"]:r for r in db().execute("SELECT * FROM scan_modes")}
    parents = {r["print_job"]:r["job"] for r in modes.values() if r["print_job"]}
    jobs = []
    for row in db().execute("""SELECT j.*,s.customer,t.copies,t.orientation,t.amount,b.first_page,b.next_page
            FROM jobs j LEFT JOIN scans s ON j.id=s.id LEFT JOIN totals t ON j.id=t.job
            LEFT JOIN billed_rates b ON b.job=j.id """ +
            ("WHERE j.id=? " if args else "") + "ORDER BY j.id DESC",args):
        item = dict(row)
        kind = "scan" if row["customer"] else "print"
        item.update(expires=datetime.fromtimestamp(row["created"]+86400,ZoneInfo("Europe/Berlin")).strftime("%d.%m. um %H:%M"),
                    kind=kind,files=entries.get(row["id"],[]),
                    stamp=datetime.fromtimestamp(row["created"],ZoneInfo("Europe/Berlin")).strftime("%d.%m. · %H:%M"))
        if row["state"] in ("review","scan","waiting"):
            item.update(first_page=tariff[kind+"_first"],next_page=tariff[kind+"_next"],
                        copies=1,orientation=None,amount=price(tariff,kind,row["pages"]))
        item["units"] = (row["pages"] or 0)*(item["copies"] or 1)
        mode = modes.get(row["id"],{})
        item.update(mode=mode["mode"] if mode else "", parent=parents.get(row["id"]),
                    child=mode["print_job"] if mode else None)
        if item["child"]:
            child = db().execute("SELECT state,pages,amount FROM jobs LEFT JOIN totals ON jobs.id=totals.job WHERE id=?", (item["child"],)).fetchone()
            amount = price(tariff,"print",child["pages"]) if child["state"]=="review" else child["amount"]
            item["print_amount"] = amount
            item["combined"] = item["amount"]+amount if None not in (amount,item["amount"]) else None
        jobs.append(item)
    target, scanner = equipment()
    if order_id is not None and not jobs:
        abort(404)
    if args and jobs[0]["mode"]=="direct":
        job = jobs[0] if jobs[0]["state"]=="scan" else None
    return render_template("order.html" if args else "home.html", jobs=jobs,locked=locked,accepted=acknowledged(order_id) if args else False,retained=bool(args and document(order_id).is_file()),
                           j=jobs[0] if args else None, groups=groups(order_id,jobs[0]["pages"]) if args and jobs[0]["customer"] else [], job=job, ready=ready, printer=target_label(target),target=target,
                           scanner=scanner or "Automatisch",
                           left=job and job["deadline"]-now() if job and "deadline" in job.keys() else None, status=status, rates=tariff,
                           prices=not args and request.args.get("view")=="prices")


@admin.post("/new")
def new():
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not active():
            c.execute("INSERT INTO jobs(created,state,key,token) VALUES(?,'open',?,?)",
                      (now(), customer_code(), secrets.token_hex(24)))
    sync()
    current = active()
    return redirect(f"/orders/{current['id']}" if current else "/")


@admin.get("/qr/<int:i>")
def qr(i):
    job = active()
    if not job or job["id"] != i:
        abort(404)
    buf = io.BytesIO()
    origin = "https://printly.cynefa.com" if os.getenv("PRINTLY_TUNNEL") == "1" else "http://printly.local"
    qrcode.make(f"{origin}/#order={job['token']}").save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


@admin.get("/wifi.png")
def wifi():
    buf = io.BytesIO()
    qrcode.make(f"WIFI:T:WPA;S:Printly;P:{wifi_key()};;").save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


def document(i):
    return root / f"{i}.pdf"


@admin.get("/file/<int:i>")
def preview(i):
    if not document(i).is_file() or not db().execute("SELECT 1 FROM jobs WHERE id=? AND state IN ('completed','sent','review','unknown','scan','released','waiting') AND pages>0", (i,)).fetchone():
        abort(404)
    return send_file(document(i), as_attachment=True, download_name=f"Printly-{i}.pdf")


@admin.post("/orders/<int:i>/complete")
def complete(i):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT state,pages,token FROM jobs WHERE id=?", (i,)).fetchone()
        if not row:
            abort(404)
        if row["state"]=="completed":
            return redirect(f"/orders/{i}",303)
        if (row["state"] not in ("sent","review","scan","released","waiting")
                or not row["pages"] or not document(i).is_file()
                or request.form.get("state")!=row["state"]
                or request.form.get("pages",type=int)!=row["pages"]
                or (row["token"] and request.form.get("generation")!=row["token"])):
            flash("Auftrag geändert oder noch nicht bereit. Bitte erneut prüfen.")
            return redirect(f"/orders/{i}",303)
        if row["state"] in ("scan","waiting"):
            snapshot(c,i,"scan",1,None)
        elif row["state"]=="review":
            snapshot(c,i,"print",1,None)
            c.execute("UPDATE jobs SET receipt='Ohne Druck abgeschlossen' WHERE id=?",(i,))
        c.execute("UPDATE jobs SET state='completed',token=NULL,key=NULL WHERE id=?",(i,))
        c.execute("DELETE FROM drafts WHERE job=?",(i,))
        c.execute("UPDATE scans SET pin=NULL WHERE id=?",(i,))
        c.execute("DELETE FROM access_attempts WHERE job=?",(i,))
    flash(f"Auftrag #{i} abgeschlossen. Die Dokumente bleiben bis zur regulären Löschung verfügbar.")
    return redirect("/",303)


@admin.post("/delete/<int:i>")
def delete(i):
    with db() as c:
        if not c.execute("DELETE FROM jobs WHERE id=? AND state!='sending'", (i,)).rowcount:
            abort(409)
        document(i).unlink(missing_ok=True)
    sync()
    return redirect("/")


@admin.post("/print/<int:i>")
def submit(i):
    orientation = request.form.get("orientation", "portrait")
    if orientation not in ("portrait", "landscape"):
        abort(400)
    copies = request.form.get("copies", type=int)
    if not copies or not 1 <= copies <= 20 or request.form.get("approve") != "yes":
        abort(400)
    target, _ = equipment()
    if not target:
        flash("Bitte unter Geräte einen Drucker auswählen.")
        return redirect("/devices")
    if request.form.get("target",target) != target:
        flash("Der Drucker wurde gewechselt. Bitte das neue Ziel prüfen.")
        return redirect(f"/orders/{i}")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        tariff = rates()
        extra = tariff["print_next"]
        revision = f"{tariff['print_first']}:{extra if extra is not None else ''}"
        if "tariff" in request.form and request.form["tariff"] != revision:
            flash("Preise geändert. Bitte den aktuellen Betrag prüfen und erneut freigeben.")
            return redirect(f"/orders/{i}")
        if not c.execute("UPDATE jobs SET state='sending' WHERE id=? AND state='review'", (i,)).rowcount:
            abort(409)
        snapshot(c, i, "print", copies, orientation)
    try:
        if target.startswith("usb://"):
            result = ("sent",hardware.print_usb(target,document(i),i,copies,orientation),i)
        else:
            p = subprocess.run(["lp", "-d", target[5:], "-n", str(copies), "-o", "media=A4",
                                "-o", "orientation-requested=" + ("4" if orientation == "landscape" else "3"),
                                "-o", "fit-to-page",
                                "-t", f"Printly-{i}", str(document(i))],
                               capture_output=True, timeout=30, check=True, text=True)
            result = ("sent", p.stdout.strip()[:160], i)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        result = ("unknown", target_label(target)+" prüfen, bevor du erneut freigibst.", i)
    with db() as c:
        c.execute("UPDATE jobs SET state=?,receipt=? WHERE id=?", result)
    return redirect(f"/orders/{i}")


@admin.post("/reset/<int:i>")
def reset(i):
    with db() as c:
        c.execute("UPDATE jobs SET state='review',receipt=NULL WHERE id=? AND state='unknown'", (i,))
    return redirect(f"/orders/{i}")


@guest.before_request
def network():
    g.online = request.remote_addr == "127.0.0.1"
    if g.online:
        if (os.getenv("PRINTLY_TUNNEL") != "1" or request.host.lower() != "printly.cynefa.com"
                or request.headers.get("X-Forwarded-Proto") != "https"):
            abort(403)
    job = active()
    cookie = request.cookies.get("printly_order","")
    g.portal_job = job if job and secrets.compare_digest(cookie.encode(), job["token"].encode()) else None
    if job and (not (link/"status").exists() or (link/"status").read_text() != "shared" or time.time()-(link/"status").stat().st_mtime > 6):
        abort(503)
    if g.online:
        return
    if ip_address(request.remote_addr) not in ip_network("10.77.0.0/24"):
        abort(403)
    if request.host.lower() not in ("10.77.0.1","printly.local","printly.local."):
        if request.method != "GET":
            abort(403)
        return redirect("http://printly.local/")


@guest.post("/join")
def join():
    code = request.form.get("code","").strip()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        job = active()
        if not job:
            return render_template("join.html",error="Kein aktiver Auftrag. Bitte am Tresen melden."),403
        qr = secrets.compare_digest(job["token"].encode(),code.encode())
        if not qr:
            if g.online:
                return render_template("join.html", error="Bitte den aktuellen Auftrags-QR-Code scannen."),403
            if not re.fullmatch(r"[0-9]{4}",code):
                return render_template("join.html",error="Bitte vier Ziffern eingeben."),403
            attempt = c.execute("SELECT attempts FROM access_attempts WHERE job=?",(job["id"],)).fetchone()
            if attempt and attempt[0]>=5:
                return render_template("join.html",error="Code gesperrt. Bitte am Tresen einen neuen Code anfordern."),429
            if not secrets.compare_digest(job["key"] or "",code) or code==admin_pin:
                c.execute("""INSERT INTO access_attempts VALUES(?,1)
                    ON CONFLICT(job) DO UPDATE SET attempts=attempts+1""",(job["id"],))
                return render_template("join.html",error="Dieser Code ist ungültig oder abgelaufen."),403
    response = redirect("/",303)
    response.set_cookie("printly_order",job["token"],secure=g.online,httponly=True,samesite="Strict",
                        max_age=max(1, job["deadline"]-now()))
    return response


@guest.get("/leave")
def leave():
    response = redirect("/")
    response.delete_cookie("printly_order")
    return response


@guest.get("/")
@guest.get("/<path:path>")
def portal(path=""):
    if path:
        return redirect("/")
    if not g.portal_job:
        return render_template("join.html")
    if g.portal_job["state"] != "open" and not acknowledged(g.portal_job["id"]):
        return render_template("scan_confirm.html",job=g.portal_job)
    if g.portal_job["state"] != "open":
        combo = can_upload(g.portal_job)
        if combo and request.args.get("print"):
            return upload_view(g.portal_job)
        return render_template("receive.html", combo=combo, printed=db().execute("SELECT 1 FROM scan_modes WHERE job=? AND print_job IS NOT NULL",(g.portal_job["id"],)).fetchone(), job=g.portal_job, groups=groups(g.portal_job["id"],g.portal_job["pages"]))
    return upload_view(g.portal_job)


@guest.post("/confirm-scan")
@admin.post("/confirm-scan")
def confirm_scan():
    from flask import current_app
    counter = current_app._get_current_object() is admin
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        job = active()
        if (not job or job["state"] not in ("scan","released")
                or request.form.get("generation")!=job["token"]
                or (not counter and not g.portal_job)):
            abort(403)
        if request.form.get("ack")!="v1":
            abort(400)
        acknowledge(c,job["id"],"counter" if counter else "customer")
    return redirect(f"/orders/{job['id']}" if counter else "/",303)


def normalize(data):
    if data.startswith(b"%PDF-"):
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValueError
        return data, len(reader.pages)
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as img:
        if img.width * img.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError
        image = ImageOps.exif_transpose(img).convert("RGBA")
        sheet = Image.new("RGB", (1240, 1754), "white")
        image.thumbnail((1160, 1674))
        sheet.paste(image, ((1240-image.width)//2, (1754-image.height)//2), image)
        out = io.BytesIO()
        sheet.save(out, format="PDF", resolution=150)
        return out.getvalue(), 1


@guest.errorhandler(413)
def large(_):
    if not g.portal_job or g.portal_job["state"] != "open":
        return "Datei zu groß.",413
    return upload_view(g.portal_job,"Bitte insgesamt maximal 20 MB hochladen.",413)


def print_files(files):
    if not files or len(files)>10 or not all(files):
        raise ValueError("Bitte 1 bis 10 Dateien wählen.")
    if sum(f.seek(0,2) for f in files)>20*1024**2:
        raise ValueError("Bitte insgesamt höchstens 20 MB auswählen.")
    entries = []
    pages = 0
    try:
        writer = PdfWriter()
        for f in files:
            f.seek(0)
            pdf, n = normalize(f.read())
            pages += n
            if pages > 100:
                raise ValueError
            entries.append((display_name(f),n))
            if len(files)>1:
                writer.append(io.BytesIO(pdf))
        if len(files)>1:
            out = io.BytesIO()
            writer.write(out)
            pdf = out.getvalue()
    except Exception as exc:
        raise ValueError("Bitte nur JPG, PNG oder ungeschützte PDFs mit insgesamt bis zu 100 Seiten wählen.") from exc
    return pdf, entries


def store_document(c, i, pdf, entries):
    c.executemany("INSERT INTO entries VALUES(?,?,?)",[(i,name,n) for name,n in entries])
    document(i).write_bytes(pdf)


def create_direct(pdf, entries, counter=False, scan=None):
    with db() as c:
        i = c.execute("INSERT INTO jobs(created,state,pages,size) VALUES(?,'review',?,?)",
                      (now(),sum(n for _,n in entries),len(pdf))).lastrowid
        store_document(c,i,pdf,entries)
        if scan and c.execute("""UPDATE scan_modes SET print_job=? WHERE job=? AND mode='combo'
                AND print_job IS NULL AND NOT EXISTS (SELECT 1 FROM drafts WHERE job=?)
                AND EXISTS (SELECT 1 FROM jobs WHERE id=? AND state IN ('scan','released','waiting'))""",
                (i,scan,scan,scan)).rowcount:
            c.execute("UPDATE jobs SET created=(SELECT created FROM jobs WHERE id=?) WHERE id=?",(scan,i))
        if counter:
            acknowledge(c,i,"counter")
    return redirect(f"/orders/{i}",code=303)


@admin.errorhandler(413)
def too_large(_):
    flash("Die Dateien sind zu groß. Bitte insgesamt höchstens 20 MB auswählen.")
    return redirect("/direct" if request.path=="/direct" else "/",code=303)


@admin.route("/direct",methods=["GET","POST"])
def direct():
    if request.method=="POST":
        if request.form.get("ack")!="v1":
            flash("Bitte die Hinweise zur Datenverarbeitung bestätigen.")
            return render_template("direct.html",printer=target_label(equipment()[0])),400
        try:
            pdf, entries = print_files(request.files.getlist("file"))
        except ValueError as exc:
            flash(str(exc))
        else:
            return create_direct(pdf,entries,counter=True)
    return render_template("direct.html",printer=target_label(equipment()[0]))


@admin.post("/scans/<int:i>/print-copy")
def print_scan(i):
    row = db().execute("""SELECT pages,state FROM jobs JOIN scans USING(id)
        WHERE id=? AND state IN ('completed','scan','released','waiting') AND pages>0""",(i,)).fetchone()
    if not row or not document(i).is_file():
        abort(404)
    if row["pages"]!=request.form.get("pages",type=int):
        flash("Seitenzahl geändert. Bitte den Scan erneut prüfen.")
        return redirect(f"/orders/{i}",code=303)
    choice = request.form.get("part","all")
    if choice=="all":
        return create_direct(document(i).read_bytes(),[(f"Scan #{i}.pdf",row["pages"])],scan=i)
    plan = groups(i,row["pages"])
    if row["state"] not in ("released","completed") or choice not in {str(n+1) for n in range(len(plan))}:
        abort(400)
    pages = plan[int(choice)-1]
    if request.form.get("plan") != json.dumps(plan):
        flash("PDF-Aufteilung geändert. Bitte die Auswahl prüfen.")
        return redirect(f"/orders/{i}",code=303)
    pdf = part(PdfReader(document(i)),pages)
    return create_direct(pdf,[(f"Scan #{i} · PDF {choice}.pdf",len(pages))],scan=i)


def draft_rows(i):
    return db().execute("SELECT id,name,pages,size FROM drafts WHERE job=? ORDER BY id",(i,)).fetchall()


def version(rows):
    return ",".join(str(row["id"]) for row in rows)


def can_upload(job):
    return job["state"]=="open" or (acknowledged(job["id"]) and db().execute(
        "SELECT 1 FROM scan_modes WHERE job=? AND mode='combo' AND print_job IS NULL",
        (job["id"],)).fetchone() is not None)


def upload_view(job,error=None,status=200):
    rows = draft_rows(job["id"])
    total = sum(row["pages"] for row in rows)
    return render_template("upload.html",job=job,rows=rows,revision=version(rows),
                           total=total,error=error),status


@guest.post("/")
def upload():
    job = g.portal_job
    if not job or not can_upload(job) or request.form.get("token")!=job["token"]:
        abort(403)
    i = job["id"]
    action = request.form.get("action","add")
    pending = []
    if action=="add":
        files = request.files.getlist("file")
        if not files or len(files)>10 or not all(files):
            return upload_view(job,"Bitte 1 bis 10 Dateien wählen.",400)
        for f in files:
            try:
                data = f.read()
                pdf,n = normalize(data)
            except Exception:
                return upload_view(job,"Bitte gültige JPG-, PNG- oder ungeschützte PDF-Dateien auswählen.",400)
            pending.append((i,display_name(f),n,len(data),pdf))
            if sum(p[2] for p in pending)>100 or sum(len(p[4]) for p in pending)>50*1024**2:
                return upload_view(job,"Die ausgewählten Dokumente sind zu groß.",400)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        current = active()
        if not current or current["id"]!=i or current["token"]!=job["token"] or not can_upload(current):
            abort(409)
        rows = draft_rows(i)
        if action=="add":
            if (len(rows)+len(pending)>10 or
                sum(r["pages"] for r in rows)+sum(p[2] for p in pending)>100 or
                sum(r["size"] for r in rows)+sum(p[3] for p in pending)>20*1024**2):
                return upload_view(job,"Zusammen maximal 10 Dateien, 20 MB und 100 Seiten.",400)
            c.executemany("INSERT INTO drafts(job,name,pages,size,pdf) VALUES(?,?,?,?,?)",pending)
            return redirect("/?print=1" if job["state"]!="open" else "/",303)
        if action=="remove":
            c.execute("DELETE FROM drafts WHERE job=? AND id=?",(i,request.form.get("id",type=int)))
            return redirect("/?print=1" if job["state"]!="open" else "/",303)
        if action!="confirm" or not rows:
            abort(400)
        if request.form.get("revision")!=version(rows):
            return upload_view(job,"Die Liste hat sich geändert. Bitte nochmals prüfen.",409)
        if request.form.get("ack")!="v1":
            return upload_view(job,"Bitte die Hinweise zur Datenverarbeitung, Löschung und Haftung bestätigen.",400)
        entries = [(r["name"],r["pages"]) for r in rows]
        try:
            writer = PdfWriter()
            for row in c.execute("SELECT pdf FROM drafts WHERE job=? ORDER BY id",(i,)):
                pdf = row[0]
                if len(rows)>1:
                    writer.append(io.BytesIO(pdf))
            if len(rows)>1:
                out = io.BytesIO()
                writer.write(out)
                pdf = out.getvalue()
        except Exception:
            return upload_view(job,"Zusammenführen fehlgeschlagen. Bitte die Dateien prüfen.",400)
        if job["state"]!="open":
            child = c.execute("INSERT INTO jobs(created,state,pages,size) VALUES(?,'review',?,?)",
                              (job["created"],sum(n for _,n in entries),len(pdf))).lastrowid
            c.execute("UPDATE scan_modes SET print_job=? WHERE job=?", (child,i))
            store_document(c,child,pdf,entries)
            acknowledge(c,child,"customer")
            c.execute("DELETE FROM drafts WHERE job=?",(i,))
            return redirect("/",303)
        c.execute("""UPDATE jobs SET state='review',pages=?,size=?,key=NULL,token=NULL
                     WHERE id=?""",(sum(n for _,n in entries),len(pdf),i))
        store_document(c,i,pdf,entries)
        acknowledge(c,i,"customer")
        c.execute("DELETE FROM drafts WHERE job=?",(i,))
    sync()
    return render_template("upload.html",done=True,job=job)


@admin.post("/orders/<int:i>/reprint")
def reprint(i):
    row = db().execute("""SELECT pages FROM jobs WHERE id=? AND state IN ('sent','completed')
                         AND NOT EXISTS (SELECT 1 FROM scans WHERE scans.id=jobs.id)""",(i,)).fetchone()
    if not row or not document(i).is_file():
        abort(404)
    entries = [(r["name"],r["pages"]) for r in db().execute(
        "SELECT name,pages FROM entries WHERE job=? ORDER BY rowid",(i,))]
    if not entries or sum(n for _,n in entries)!=row["pages"]:
        entries = [(f"Auftrag #{i}.pdf",row["pages"])]
    selected = set(request.form.getlist("entry"))
    if not selected:
        flash("Bitte mindestens ein Dokument auswählen.")
        return redirect(f"/orders/{i}",303)
    indices = {str(k) for k in range(len(entries))}
    if not selected <= indices:
        abort(400)
    if selected==indices:
        return create_direct(document(i).read_bytes(),entries)
    pages, chosen = [], []
    start = 1
    for k,(name,count) in enumerate(entries):
        if str(k) in selected:
            pages.extend(range(start,start+count))
            chosen.append((name,count))
        start += count
    return create_direct(part(PdfReader(document(i)),pages),chosen)


@admin.post("/scans")
def register():
    customer = request.form.get("customer", "").strip()
    if len(customer)>40:
        abort(400)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        i = c.execute("INSERT INTO jobs(created,state,pages) VALUES(?,'waiting',0)", (now(),)).lastrowid
        c.execute("INSERT INTO scans(id,customer) VALUES(?,?)", (i,customer or f"Kunde {i}"))
        mode = request.form.get("mode")
        if mode in ("combo","direct"):
            c.execute("INSERT INTO scan_modes(job,mode) VALUES(?,?)",(i,mode))
        if mode=="direct":
            if request.form.get("ack")!="v1":
                abort(400)
            c.execute("UPDATE jobs SET state='scan',token=? WHERE id=?", (secrets.token_hex(20),i))
            c.execute("UPDATE scans SET customer='Direktscan' WHERE id=?",(i,))
            acknowledge(c,i,"counter")
        elif mode!="wait" and request.form.get("start")=="now":
            if active():
                flash("Ein anderer Auftrag ist aktiv. Der Scan wurde vorgemerkt.")
            else:
                start_scan(c,i)
    return redirect(f"/orders/{i}")


def start_scan(c,i):
    if not c.execute("""UPDATE jobs SET state='scan', key=?,token=?
            WHERE id=? AND state='waiting'""", (customer_code(),secrets.token_hex(20),i)).rowcount:
        abort(409)
    c.execute("DELETE FROM access_attempts WHERE job=?",(i,))
    c.execute("UPDATE scans SET started=?,pin=?,attempts=0 WHERE id=?",
              (now(),f"{secrets.randbelow(1000000):06}",i))


@admin.post("/scans/<int:i>/select")
def select_scan(i):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if active():
            abort(409)
        start_scan(c,i)
    sync()
    return redirect(f"/orders/{i}")


def current_scan(i):
    job = db().execute("""SELECT j.* FROM jobs j JOIN scan_modes m ON m.job=j.id
        WHERE j.id=? AND mode='direct' AND state='scan'""",(i,)).fetchone()
    if job and request.endpoint!="append_scan":
        abort(409)
    job = job or active()
    if (not job or job["id"] != i or job["state"] not in ("scan","released")
            or request.form.get("generation") != job["token"]
            or request.form.get("pages", type=int) != job["pages"]):
        abort(409)
    return job


@admin.post("/scans/<int:i>/<action>")
def manage_scan(i, action):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        job = current_scan(i)
        if action == "pause":
            c.execute("DELETE FROM drafts WHERE job=?",(i,))
            c.execute("UPDATE jobs SET state='waiting',key=NULL,token=NULL WHERE id=?", (i,))
            c.execute("UPDATE scans SET pin=NULL WHERE id=?", (i,))
        elif action == "release" and job["state"] == "scan" and job["pages"] and request.form.get("approve") == "yes":
            if not acknowledged(i):
                abort(403)
            tariff = rates()
            if "scan_rate" in request.form and request.form["scan_rate"] != f"{tariff['scan_first']}:{tariff['scan_next']}":
                flash("Scanpreise geändert. Bitte den Betrag erneut prüfen.")
                return redirect(f"/orders/{i}")
            labels = request.form.getlist("bundle") or ["1"] * job["pages"]
            if len(labels) != job["pages"] or any(x not in {str(n+1) for n in range(job["pages"])} for x in labels):
                abort(400)
            c.execute("INSERT OR REPLACE INTO bundles VALUES(?,?)",(i,json.dumps(labels)))
            snapshot(c, i, "scan", 1, None)
            c.execute("UPDATE jobs SET state='released' WHERE id=?", (i,))
        elif action == "revoke" and job["state"] == "released":
            c.execute("UPDATE jobs SET state='scan' WHERE id=?", (i,))
        else:
            abort(409)
    sync()
    return redirect("/" if action=="pause" else f"/orders/{i}")


def read_scanner():
    command = ["scanimage","--format=png","--resolution","300"]
    _, device = equipment()
    if device and device.startswith(hardware.DCP_PREFIX):
        with hardware.brother_image(device) as page:
            buf = io.BytesIO()
            page.save(buf, format="PDF", resolution=300)
            return buf.getvalue()
    if device:
        command.extend(["--device-name",device])
    result = subprocess.run(command, timeout=90, check=True, capture_output=True)
    with Image.open(io.BytesIO(result.stdout), formats=["PNG"]) as image:
        buf = io.BytesIO()
        image.convert("RGB").save(buf,format="PDF",resolution=300)
        return buf.getvalue()


def equipment():
    row = db().execute("SELECT destination,scanner FROM equipment WHERE id=1").fetchone()
    if row:
        return tuple(row)
    return ("cups:"+printer if printer else "",os.getenv("SCAN_DEVICE",""))


def target_label(target):
    if target.startswith("usb://"):
        return "USB · "+hardware.unquote(target[6:].split("?")[0]).replace("/"," ")
    return "CUPS · "+target[5:] if target else "Kein Drucker gewählt"


@admin.route("/devices",methods=["GET","POST"])
def devices():
    if request.method=="POST" and request.form.get("action")=="reset":
        with db() as c:
            c.execute("DELETE FROM equipment")
        flash("Portainer-Vorgaben wiederhergestellt.")
        return redirect("/devices")
    current, scanner = equipment()
    printers, scanners, notes = hardware.discover()
    if request.method=="POST" and request.form.get("action")=="save":
        destination = request.form.get("destination","")
        device = request.form.get("scanner","")
        if ((destination and destination != current and destination not in printers) or
                (device and device != scanner and device not in scanners)):
            flash("Gerät nicht mehr verfügbar. Auswahl prüfen und erneut speichern.")
        else:
            with db() as c:
                c.execute("INSERT OR REPLACE INTO equipment VALUES(1,?,?)",(destination,device))
            flash("Geräte gespeichert.")
            return redirect("/")
    return render_template("devices.html",current=current,scanner=scanner,printers=printers,
                           scanners=scanners,notes=notes,label=target_label(current))


@admin.post("/scans/<int:i>/append")
def append_scan(i):
    job = current_scan(i)
    if not acknowledged(i):
        abort(403)
    if job["state"] != "scan":
        abort(409)
    source = request.form.get("source")
    if source=="device" and "scanner" in request.form and request.form["scanner"] != (equipment()[1] or "Automatisch"):
        flash("Der Scanner wurde gewechselt. Bitte die Auswahl prüfen.")
        return redirect(f"/orders/{i}")
    if source != "device" and not request.files.get("file"):
        abort(400)
    try:
        if source == "device":
            pdf = read_scanner()
        else:
            pdf, _ = normalize(request.files["file"].read())
        writer = PdfWriter()
        if job["pages"]:
            writer.append(str(document(i)))
        writer.append(io.BytesIO(pdf))
        count = len(writer.pages)
        if not job["pages"] < count <= 100:
            raise ValueError
        buf = io.BytesIO()
        writer.write(buf)
        if buf.tell() > 50*1024**2:
            raise ValueError
    except hardware.ScanError as exc:
        admin.logger.warning("DCP-7030: %s", exc)
        flash(f"Brother DCP-7030 · {exc}")
        return redirect(f"/orders/{i}")
    except (OSError, subprocess.SubprocessError):
        flash("Scan fehlgeschlagen. Gerät und Treiber prüfen oder Datei importieren.")
        return redirect(f"/orders/{i}")
    except Exception:
        flash("Datei nicht verarbeitet. Maximal 100 Seiten und 50 MB insgesamt.")
        return redirect(f"/orders/{i}")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if current_scan(i)["state"] != "scan":
            abort(409)
        name = f"Scanner · Seite {count}" if source=="device" else display_name(request.files["file"])
        c.execute("INSERT INTO entries VALUES(?,?,?)",(i,name,count-job["pages"]))
        temp = document(i).with_suffix(".tmp")
        temp.write_bytes(buf.getvalue())
        temp.replace(document(i))
        c.execute("UPDATE jobs SET pages=?,size=? WHERE id=?", (count,buf.tell(),i))
    return redirect(f"/orders/{i}")


def groups(i, pages):
    row = db().execute("SELECT plan FROM bundles WHERE job=?", (i,)).fetchone()
    labels = json.loads(row[0]) if row else []
    result = {}
    for page in range(pages or 0):
        label = labels[page] if page < len(labels) else (labels[-1] if labels else "1")
        result.setdefault(int(label), []).append(page+1)
    return [result[k] for k in sorted(result)]


def part(reader, pages):
    writer = PdfWriter()
    for page in pages:
        writer.add_page(reader.pages[page-1])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@guest.post("/download/<int:i>")
def download(i):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        job = active()
        if (not job or not g.portal_job or job["id"] != i or job["state"] != "released" or not acknowledged(i)
                or job["token"] != g.portal_job["token"] or job["attempts"] >= 5):
            abort(403)
        if not secrets.compare_digest(job["pin"].encode(),request.form.get("pin","").encode()):
            c.execute("UPDATE scans SET attempts=attempts+1 WHERE id=?", (i,))
            return render_template("receive.html",job=job,groups=groups(i,job["pages"]),error="PIN falsch. Nach fünf Fehlversuchen bitte am Tresen melden."),403
        plan = groups(i, job["pages"])
        choice = request.form.get("part","all")
        if choice != "all" and choice not in {str(k+1) for k in range(len(plan))}:
            abort(400)
        if len(plan)>1:
            reader = PdfReader(document(i))
            name = f"Printly-Scan-{i}"
            if choice != "all":
                data = part(reader,plan[int(choice)-1])
                return send_file(io.BytesIO(data),mimetype="application/pdf",as_attachment=True,
                                 download_name=f"{name}-{choice}.pdf",conditional=False)
            out = io.BytesIO()
            with zipfile.ZipFile(out,"w") as archive:
                for n,pages in enumerate(plan,1):
                    archive.writestr(f"{name}-{n}.pdf",part(reader,pages))
                    if out.tell()>100*1024**2:
                        abort(413, "Archiv zu groß. Bitte PDFs einzeln laden.")
            out.seek(0)
            return send_file(out,mimetype="application/zip",as_attachment=True,
                             download_name=name+".zip",conditional=False)
        return send_file(document(i), mimetype="application/pdf", as_attachment=True,
                         download_name=f"Printly-Scan-{i}.pdf",conditional=False)


if __name__ == "__main__":
    with admin.app_context():
        cleanup()
        db().execute("UPDATE jobs SET state='unknown' WHERE state='sending'")
        db().commit()
        sync()
