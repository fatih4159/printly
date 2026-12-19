import os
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
from pypdf import PdfReader

admin = Flask(__name__)
guest = Flask("guest", root_path=admin.root_path)
admin.secret_key = secrets.token_bytes(32)
admin.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                    PERMANENT_SESSION_LIFETIME=28800, MAX_CONTENT_LENGTH=8192)
guest.config["MAX_CONTENT_LENGTH"] = 21 * 1024**2
root = Path(os.getenv("DATA", "/data"))
link = Path(os.getenv("LINK", "/link"))
password = os.environ["ADMIN_PASSWORD"]
if len(password) < 12:
    raise ValueError("Mindestens 12 Zeichen für ADMIN_PASSWORD")
printer = os.environ["PRINTER"]
Image.MAX_IMAGE_PIXELS = 24000000


def db():
    if "db" not in g:
        g.db = sqlite3.connect(root / "jobs.db", timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, created INTEGER, state TEXT,
            key TEXT, token TEXT, pages INTEGER, size INTEGER, receipt TEXT)""")
        g.db.execute("CREATE TABLE IF NOT EXISTS failures(ts INTEGER)")
    return g.db


@admin.teardown_appcontext
@guest.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()


def now():
    return int(time.time())


def active():
    return db().execute("SELECT * FROM jobs WHERE state='open' AND created>? ORDER BY id DESC LIMIT 1",
                        (now()-600,)).fetchone()


def sync():
    job = active()
    payload = dict(id=job["id"], key=job["key"], until=job["created"]+600) if job else {}
    tmp = link / "next"
    tmp.write_text(json.dumps(payload))
    tmp.replace(link / "desired")


def cleanup():
    for path in root.glob("*.pdf"):
        if path.stem.isdigit() and not db().execute("SELECT 1 FROM jobs WHERE id=? AND (created>? OR state='sending')", (int(path.stem), now()-86400)).fetchone():
            path.unlink(missing_ok=True)
    with db() as c:
        c.execute("UPDATE jobs SET state='expired', key=NULL, token=NULL WHERE state='open' AND created<=?", (now()-600,))
        c.execute("DELETE FROM jobs WHERE created<=? AND state!='sending'", (now()-86400,))
        c.execute("DELETE FROM failures WHERE ts<=?", (now()-60,))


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
            if c.execute("SELECT COUNT(*) FROM failures").fetchone()[0] >= 8:
                return render_template("login.html", error="Bitte eine Minute warten."), 429
            if secrets.compare_digest(request.form.get("password","").encode(), password.encode()):
                session.clear()
                session.permanent = True
                session["ok"] = True
                return redirect("/")
            c.execute("INSERT INTO failures VALUES(?)", (now(),))
        return render_template("login.html", error="Passwort stimmt nicht."), 401
    return render_template("login.html")


@admin.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@admin.get("/")
def home():
    job = active()
    status = (link / "status").read_text() if (link / "status").exists() else ""
    ready = job and status == str(job["id"]) and time.time()-(link/"status").stat().st_mtime < 6
    jobs = db().execute("SELECT * FROM jobs WHERE state NOT IN ('open','expired') ORDER BY id DESC").fetchall()
    return render_template("home.html", jobs=jobs, job=job, ready=ready, printer=printer,
                           left=job and job["created"]+600-now(), status=status)


@admin.post("/new")
def new():
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not active():
            c.execute("INSERT INTO jobs(created,state,key,token) VALUES(?,'open',?,?)",
                      (now(), secrets.token_hex(10), secrets.token_hex(24)))
    sync()
    return redirect("/")


@admin.get("/qr/<int:i>")
def qr(i):
    job = active()
    if not job or job["id"] != i:
        abort(404)
    buf = io.BytesIO()
    qrcode.make(f"WIFI:T:WPA;S:Printly-{i};P:{job['key']};;").save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


def document(i):
    return root / f"{i}.pdf"


@admin.get("/file/<int:i>")
def preview(i):
    if not db().execute("SELECT 1 FROM jobs WHERE id=? AND state IN ('review','unknown')", (i,)).fetchone():
        abort(404)
    return send_file(document(i), as_attachment=True, download_name=f"Printly-{i}.pdf")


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
    copies = request.form.get("copies", type=int)
    if not copies or not 1 <= copies <= 20 or request.form.get("approve") != "yes":
        abort(400)
    with db() as c:
        if not c.execute("UPDATE jobs SET state='sending' WHERE id=? AND state='review'", (i,)).rowcount:
            abort(409)
    try:
        p = subprocess.run(["lp", "-d", printer, "-n", str(copies), "-o", "media=A4",
                            "-t", f"Printly-{i}", str(document(i))],
                           capture_output=True, timeout=30, check=True, text=True)
        result = ("sent", p.stdout.strip()[:160], i)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        result = ("unknown", "CUPS prüfen, bevor du erneut freigibst.", i)
    with db() as c:
        c.execute("UPDATE jobs SET state=?,receipt=? WHERE id=?", result)
    if result[0] == "sent":
        document(i).unlink(missing_ok=True)
    return redirect("/")


@admin.post("/reset/<int:i>")
def reset(i):
    with db() as c:
        c.execute("UPDATE jobs SET state='review',receipt=NULL WHERE id=? AND state='unknown'", (i,))
    return redirect("/")


@guest.before_request
def network():
    job = active()
    g.portal_job = job
    if job and (not (link/"status").exists() or (link/"status").read_text() != str(job["id"]) or time.time()-(link/"status").stat().st_mtime > 6):
        abort(503)
    if ip_address(request.remote_addr) not in ip_network("10.77.0.0/24"):
        abort(403)
    if request.host != "10.77.0.1":
        if request.method != "GET":
            abort(403)
        return redirect("http://10.77.0.1/")


@guest.get("/")
@guest.get("/<path:path>")
def portal(path=""):
    if path:
        return redirect("http://10.77.0.1/")
    return render_template("upload.html", job=g.portal_job)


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
    return render_template("upload.html", job=active(), error="Die Datei ist größer als 20 MB."), 413


@guest.post("/")
def upload():
    job = g.portal_job
    if not job or request.form.get("token") != job["token"]:
        abort(403)
    file = request.files.get("file")
    if not file:
        abort(400)
    data = file.read()
    if len(data) > 20*1024**2:
        abort(413)
    try:
        pdf, pages = normalize(data)
    except Exception:
        return render_template("upload.html", job=job, error="Bitte wähle ein gültiges JPG, PNG oder ungeschütztes PDF mit bis zu 100 Seiten."), 400
    with db() as c:
        if not c.execute("""UPDATE jobs SET state='review',pages=?,size=?,key=NULL,token=NULL
            WHERE id=? AND state='open' AND created>?""", (pages,len(pdf),job["id"],now()-600)).rowcount:
            abort(409)
        document(job["id"]).write_bytes(pdf)
    sync()
    return render_template("upload.html", done=True, job=job)


if __name__ == "__main__":
    with admin.app_context():
        cleanup()
        db().execute("UPDATE jobs SET state='unknown' WHERE state='sending'")
        db().commit()
        sync()
