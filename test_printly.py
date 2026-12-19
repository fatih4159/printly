import io
import re
import subprocess
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

os.environ.update(ADMIN_PASSWORD="test-only-secret",PRINTER="Test")
import app


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app.root = app.link = Path(tmp.name)
        self.a = app.admin.test_client()
        self.g = app.guest.test_client()
        self.g.environ_base["REMOTE_ADDR"] = "10.77.0.10"
        self.url = "http://10.77.0.1/"
        self.assertEqual(self.a.get("/").status_code,302)
        self.a.get("/login")
        self.post("/login",password="test-only-secret")
        self.a.get("/")
        self.post("/new")
        (app.link/"status").write_text("1")
        self.assertIn(b"/qr/1", self.a.get("/").data)
        page = self.g.get(self.url)
        self.token = re.search(rb'name="token" value="(.*?)"',page.data)[1].decode()

    def post(self,url,**data):
        with self.a.session_transaction() as s:
            data["csrf"] = s["csrf"]
        return self.a.post(url,data=data)

    def upload(self):
        f = io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        f.seek(0)
        return self.g.post(self.url,data=dict(token=self.token,file=(f,"photo.png")))

    def test_flow(self):
        self.assertTrue(self.a.get("/qr/1").data.startswith(b"\x89PNG"))
        self.assertEqual(self.upload().status_code,200)
        self.assertEqual(self.upload().status_code,403)
        self.assertIn(b"Zur Freigabe",self.a.get("/").data)
        with self.a.get("/file/1") as response:
            self.assertEqual(app.normalize(response.data)[1],1)
        self.assertEqual(self.post("/print/1",copies="2").status_code,400)
        with patch("app.subprocess.run") as lp:
            lp.return_value.stdout = "Test-1"
            self.assertEqual(self.post("/print/1",copies="2",approve="yes").status_code,302)
            self.assertEqual(self.post("/print/1",copies="2",approve="yes").status_code,409)
            lp.assert_called_once()
            self.assertEqual(lp.call_args.args[0][:5],["lp","-d","Test","-n","2"])
        self.assertFalse(app.document(1).exists())

    def test_error(self):
        self.upload()
        with patch("app.subprocess.run",side_effect=subprocess.TimeoutExpired("lp",30)):
            self.post("/print/1",copies=1,approve="yes")
        self.assertIn(b"unklar",self.a.get("/").data)
        self.assertTrue(app.document(1).exists())

    def test_expiry(self):
        with patch("app.now",return_value=app.now()+601):
            self.assertEqual(self.upload().status_code,403)
            self.assertEqual(self.a.get("/qr/1").status_code,404)

    def test_access(self):
        self.assertEqual(self.a.post("/new").status_code,403)
        self.assertEqual(self.g.get(self.url,environ_overrides={"REMOTE_ADDR":"192.168.1.2"}).status_code,403)
        self.assertEqual(self.g.post(self.url,data=dict(token=self.token,file=(io.BytesIO(b"bad"),"x.pdf"))).status_code,400)
        self.assertEqual(self.g.get("http://captive.apple.com/hotspot-detect.html").location,self.url)
