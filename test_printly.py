import io
import re
import subprocess
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

os.environ.update(ADMIN_PIN="0372",PRINTER="Test")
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
        self.post("/login",pin="0372")
        self.a.get("/")
        self.post("/new")
        (app.link/"status").write_text("shared")
        self.assertIn(b"/qr/1", self.a.get("/orders/1").data)
        self.assertNotIn(b'name="token"',self.g.get(self.url).data)
        with app.admin.app_context():
            code = app.active()["token"]
        self.assertEqual(self.g.post(self.url+"join",data={"code":code}).status_code,303)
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
        response = self.g.post(self.url,data=dict(token=self.token,file=(f,"photo.png")))
        if response.status_code!=303:
            return response
        return self.confirm(self.url)

    def confirm(self,url):
        revision = re.search(rb'name="revision" value="([^"]+)"',self.g.get(url).data)[1].decode()
        return self.g.post(url,data=dict(token=self.token,action="confirm",revision=revision,ack="v1"))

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
        self.assertTrue(app.document(1).exists())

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
        self.assertEqual(self.g.get("http://captive.apple.com/hotspot-detect.html").location,"http://printly.local/")

    def setup_scan(self,confirm=True):
        self.post("/delete/1")
        for customer in ["A12", "B22"]:
            self.post("/scans",customer=customer)
        self.post("/scans/2/select")
        with app.admin.app_context():
            (app.link/"status").write_text("shared")
        self.assertIn(b"A12", self.a.get("/").data)
        with app.admin.app_context():
            self.scan = app.active()
        self.assertEqual(self.g.post(self.url+"join",data={"code":self.scan["token"]}).status_code,303)
        if confirm:
            self.assertEqual(self.g.post(self.url+"confirm-scan",data=dict(generation=self.scan["token"],ack="v1")).status_code,303)
        self.fields = dict(generation=self.scan["token"],pages=0)
        self.download = self.url+"download/2"

    def add_page(self):
        f = io.BytesIO()
        Image.new("RGB",(300,400)).save(f,"PNG")
        with patch("app.subprocess.run") as scanimage:
            scanimage.return_value.stdout = f.getvalue()
            result = self.post("/scans/2/append",source="device",**self.fields)
            self.assertEqual(result.status_code,302)
            scanimage.assert_called_once()
        self.fields["pages"] += 1

    def test_scan_download(self):
        self.setup_scan()
        self.assertEqual(self.post("/scans/3/select").status_code,409)
        self.assertEqual(self.post("/scans/2/release",approve="yes",**self.fields).status_code,409)
        self.add_page()
        self.add_page()
        pin = dict(pin=self.scan["pin"])
        self.assertEqual(self.g.post(self.download,data=pin).status_code,403)
        self.assertNotIn(self.scan["pin"].encode(),self.g.get(self.url).data)
        self.assertEqual(self.post("/scans/2/release",approve="yes",**self.fields).status_code,302)
        self.assertIn(b"PIN vom Tresen",self.g.get(self.url).data)
        self.assertEqual(self.g.post(self.download,data={"pin":"x"}).status_code,403)
        with self.g.post(self.download,data=pin) as response:
            self.assertEqual(app.normalize(response.data)[1],2)
        self.post("/scans/2/revoke",**self.fields)
        self.assertEqual(self.g.post(self.download,data=pin).status_code,403)

    def test_switch(self):
        self.setup_scan()
        self.add_page()
        self.post("/scans/2/release",approve="yes",**self.fields)
        self.post("/scans/2/pause",**self.fields)
        self.post("/scans/3/select")
        with app.admin.app_context():
            (app.link/"status").write_text("shared")
        self.assertEqual(self.g.post(self.download,data=dict(pin=self.scan["pin"])).status_code,403)
        self.assertEqual(self.post("/scans/2/append",source="device",**self.fields).status_code,409)
        self.assertEqual(self.g.post(self.url,data=dict(token=self.scan["token"])).status_code,403)
        with app.admin.app_context():
            self.assertEqual(app.active()["customer"],"B22")
            self.assertEqual(app.active()["pages"],0)

    def test_lockout_and_expiry(self):
        self.setup_scan()
        self.add_page()
        self.post("/scans/2/release",approve="yes",**self.fields)
        for _ in range(5):
            self.g.post(self.download,data=dict(pin="x"))
        self.assertEqual(self.g.post(self.download,data=dict(pin=self.scan["pin"])).status_code,403)
        with patch("app.now",return_value=app.now()+901):
            self.assertEqual(self.a.get("/qr/2").status_code,404)
            self.assertEqual(self.g.post(self.download,data=dict(pin=self.scan["pin"])).status_code,403)
            self.post("/scans/2/select")
            self.assertEqual(self.post("/scans/2/release",approve="yes",**self.fields).status_code,409)

    def test_photo_import_and_delete(self):
        self.setup_scan()
        file = io.BytesIO()
        Image.new("RGB",(200,300)).save(file,"JPEG")
        file.seek(0)
        self.assertEqual(self.post("/scans/2/append",file=(file,"camera.jpg"),**self.fields).status_code,302)
        with self.a.get("/file/2") as response:
            self.assertEqual(app.normalize(response.data)[1],1)
        self.assertEqual(self.post("/print/2",copies=1,approve="yes").status_code,409)
        self.post("/delete/2")
        self.assertFalse(app.document(2).exists())
        with app.admin.app_context():
            self.assertIsNone(app.db().execute("SELECT id FROM scans WHERE id=2").fetchone())

    def test_prices_and_files(self):
        rates = dict(print_first="0,50",print_next="0.20",scan_first="0,25",scan_next="0")
        self.post("/prices", **rates)
        self.post("/prices", **dict(rates,print_first="-1"))
        url = "http://printly.local/"
        self.g.post(url+"join",data={"code":self.token})
        self.assertIn(b"Dateien",self.g.get(url).data)
        f = io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        files = [(io.BytesIO(f.getvalue()),name) for name in ("Test.png","Blatt.png")]
        self.assertEqual(self.g.post(url,data=dict(token=self.token,file=files)).status_code,303)
        self.assertEqual(self.confirm(url).status_code,200)
        page = self.a.get("/").data
        for expected in [b"Test.png",b"Blatt.png",b"0,70"]:
            self.assertIn(expected,page)
        self.assertEqual(self.post("/print/1",orientation="bad",copies=2,approve="yes").status_code,400)
        with patch("app.subprocess.run") as lp:
            lp.return_value.stdout = "CUPS"
            self.post("/print/1",orientation="landscape",copies=2,approve="yes")
            self.assertIn("orientation-requested=4",lp.call_args.args[0])
        self.post("/prices", **dict(rates,print_first="9"))
        self.assertIn(b"1,10",self.a.get("/").data)

    def test_scan_rates(self):
        self.setup_scan()
        self.add_page()
        self.add_page()
        self.assertIn(b"0,25",self.a.get("/").data)
        self.post("/prices",print_first="0,50",print_next="",scan_first="0,40",scan_next="0,12")
        self.post("/scans/2/release",approve="yes",**self.fields)
        self.assertIn(b"0,52",self.a.get("/").data)

    def test_device_settings(self):
        import hardware
        uri = "usb://Brother/DCP-7030?serial=42"
        with patch("hardware.probe",side_effect=["printer Office is idle",f'direct {uri} "Brother"', "device `brother3:bus1;dev2' is a Brother scanner"]),patch("hardware.drivers",return_value={"dcp7030":"/tmp/test.ppd"}):
            result = self.a.get("/devices")
            self.assertIn(b"USB",result.data)
            self.assertIn(b"Office",result.data)
            self.assertIn(b"brother3:bus1",result.data)
        with patch("hardware.discover",return_value=({"cups:Office":"Office"},{"sane:1":"Scanner"},[])):
            self.post("/devices",action="save",destination="usb://fake",scanner="sane:1")
            with app.admin.app_context():
                self.assertEqual(app.equipment()[0],"cups:Test")
            self.post("/devices",action="save",destination="cups:Office",scanner="sane:1")
        self.upload()
        with patch("app.subprocess.run") as run:
            self.post("/print/1",copies=1,approve="yes",target="cups:Test")
            run.assert_not_called()
            run.return_value.stdout="ok"
            self.post("/print/1",copies=1,approve="yes",target="cups:Office")
            self.assertEqual(run.call_args.args[0][2],"Office")
        with app.admin.app_context(),patch("app.subprocess.run") as scan:
            f=io.BytesIO()
            Image.new("RGB",(20,20)).save(f,"PNG")
            scan.return_value.stdout=f.getvalue()
            app.read_scanner()
            self.assertEqual(scan.call_args.args[0][-2:],["--device-name","sane:1"])
        self.post("/devices",action="reset")
        with app.admin.app_context():
            self.assertEqual(app.equipment()[0],"cups:Test")

    def test_direct_usb(self):
        import hardware
        uri = "usb://Brother/DCP-7030?serial=42"
        with patch("hardware.discover",return_value=({uri:"Brother"},{},[])):
            self.post("/devices",action="save",destination=uri,scanner="")
        self.upload()
        with patch("hardware.usb_devices",return_value={}):
            self.post("/print/1",copies=2,approve="yes")
        self.assertTrue(app.document(1).exists())
        self.post("/reset/1")
        def fake(command,**kwargs):
            if command[0]=="/usr/sbin/cupsfilter":
                kwargs["stdout"].write(b"printer data")
            else:
                self.assertEqual(command[0],hardware.USB)
                self.assertEqual(command[4],"2")
                self.assertEqual(kwargs["env"]["DEVICE_URI"],uri)
                self.assertEqual(Path(command[-1]).read_bytes(),b"printer data")
        with patch("hardware.usb_devices",return_value={uri:("Brother","test.ppd")}),patch("hardware.subprocess.run",side_effect=fake) as run:
            self.post("/print/1",copies=2,approve="yes")
            self.assertEqual(run.call_count,2)
        self.assertTrue(app.document(1).exists())

    def test_following_pages_and_stale_price(self):
        self.upload()
        for extra,total in (("0,25",100),("0.20",90),("0,10",70),("0",50)):
            self.post("/prices",print_first="0,50",print_next=extra,scan_first="0,25",scan_next="0")
            rates=self.a.get("/prices/current").get_json()
            self.assertEqual(app.price(rates,"print",3),total)
            self.assertEqual(app.price(rates,"print",1),50)
        with patch("app.subprocess.run") as lp:
            self.post("/print/1",copies=3,approve="yes",tariff="50:25")
            lp.assert_not_called()
            lp.return_value.stdout="ok"
            self.post("/print/1",copies=3,approve="yes",tariff="50:0")
            lp.assert_called_once()

    def test_order_pages(self):
        self.upload()
        self.post("/scans",customer="A12")
        overview = self.a.get("/").data
        self.assertIn(b'href="/orders/1"',overview)
        self.assertNotIn(b'<details class="order"',overview)
        self.assertNotIn(b'action="/print/1"',overview)
        self.assertIn(b'action="/print/1"',self.a.get("/orders/1").data)
        self.assertNotIn(b"photo.png",self.a.get("/orders/2").data)
        self.assertEqual(self.a.get("/orders/999").status_code,404)
        self.assertEqual(app.admin.test_client().get("/orders/1").status_code,302)
        self.post("/prices",print_first="0,50",print_next="0,20",scan_first="0,25",scan_next="0")
        with patch("app.subprocess.run") as lp:
            lp.return_value.stdout="ok"
            res=self.post("/print/1",copies=3,approve="yes",tariff="50:20")
            self.assertEqual(res.location,"/orders/1")
        self.post("/prices",print_first="1",print_next="1",scan_first="1",scan_next="1")
        page=self.a.get("/orders/1").data
        for num in (b"0,50",b"0,20",b"0,40",b"0,90"):
            self.assertIn(num,page)

    def test_scan_detail(self):
        self.setup_scan()
        self.add_page()
        self.assertNotIn(b"/qr/2",self.a.get("/orders/3").data)
        page=self.a.get("/orders/2").data
        self.assertIn(b"/qr/2",page)
        self.assertIn(b"0,25",page)
        self.assertIn(b"/scans/2/release",page)
        self.assertEqual(self.post("/scans/2/release",approve="yes",scan_rate="10:5",**self.fields).location,"/orders/2")
        with app.admin.app_context():
            self.assertEqual(app.active()["state"],"scan")


    def test_shared_wifi(self):
        wifi = self.a.get("/wifi.png").data
        self.assertTrue(wifi.startswith(b"\x89PNG"))
        self.setup_scan()
        self.assertEqual(self.a.get("/wifi.png").data,wifi)
        self.assertEqual(self.g.post(self.url+"join",data={"code":self.token}).status_code,403)
        self.g.get(self.url+"leave")
        self.assertNotIn(b"Scan #2",self.g.get(self.url).data)
        with self.g.get(self.url+"static/join.js") as response:
            self.assertEqual(response.status_code,200)

    def test_split(self):
        import zipfile
        self.setup_scan()
        for _ in range(3):
            self.add_page()
        self.assertEqual(self.post("/scans/2/release",approve="yes",bundle=["1","2"],**self.fields).status_code,400)
        self.assertEqual(self.post("/scans/2/release",approve="yes",bundle=["1","2","1"],**self.fields).status_code,302)
        pin = dict(pin=self.scan["pin"])
        self.assertIn(b"ZIP",self.g.get(self.url).data)
        with zipfile.ZipFile(io.BytesIO(self.g.post(self.download,data=pin).data)) as archive:
            self.assertEqual([app.normalize(archive.read(k))[1] for k in archive.namelist()],[2,1])
        self.assertEqual(app.normalize(self.g.post(self.download,data=dict(pin,part="2")).data)[1],1)
        self.assertEqual(self.g.post(self.download,data=dict(pin,part="3")).status_code,400)
        self.g.get(self.url+"leave")
        self.assertEqual(self.g.post(self.download,data=pin).status_code,403)
        self.post("/scans/2/revoke",**self.fields)
        self.assertEqual(self.a.get("/orders/2").status_code,200)

    def test_direct_admin_print(self):
        self.assertEqual(app.admin.test_client().get("/direct").status_code,302)
        self.assertEqual(self.a.post("/direct").status_code,403)
        self.assertNotEqual(self.g.post(self.url+"direct").status_code,200)
        self.assertIn(b"Direktdruck",self.a.get("/").data)
        f=io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        with patch("app.subprocess.run") as lp:
            result=self.post("/direct",ack="v1",file=[(io.BytesIO(f.getvalue()),name) for name in ("A.png","B.png")])
            self.assertEqual(result.location,"/orders/2")
            self.assertEqual(app.normalize(app.document(2).read_bytes())[1],2)
            self.assertIn(b"B.png",self.a.get(result.location).data)
            lp.assert_not_called()
            lp.return_value.stdout="OK"
            self.post("/print/2",copies=1,approve="yes")
            lp.assert_called_once()
        with app.admin.app_context():
            self.assertEqual(app.active()["id"],1)
        self.assertEqual(self.upload().status_code,200)

    def test_direct_scan_copy(self):
        self.setup_scan()
        self.add_page()
        self.add_page()
        self.assertEqual(self.post("/scans/2/print-copy",pages=2).location,"/orders/4")
        self.assertEqual(app.document(2).read_bytes(),app.document(4).read_bytes())
        self.post("/scans/2/release",approve="yes",bundle=["1","2"],**self.fields)
        self.assertIn(b"PDF 2",self.a.get("/orders/2").data)
        self.assertEqual(self.post("/scans/2/print-copy",pages=2,part="2",plan="[[1], [2]]").location,"/orders/5")
        self.assertEqual(app.normalize(app.document(5).read_bytes())[1],1)
        self.post("/delete/5")
        with app.admin.app_context():
            self.assertEqual(app.active()["state"],"released")
        self.assertTrue(app.document(2).exists())

    def test_admin_pin(self):
        self.a.get("/")
        self.post("/logout")
        page=self.a.get("/login")
        self.assertIn(b'inputmode="numeric"',page.data)
        self.assertNotIn(b'name="password"',page.data)
        self.assertEqual(self.post("/login",password="0372").status_code,401)
        for pin in ["372","03722","abcd","0000"]:
            self.assertEqual(self.post("/login",pin=pin).status_code,401)
        self.a=app.admin.test_client()
        self.a.get("/login")
        response=self.post("/login",pin="0372")
        self.assertEqual(response.status_code,429)
        self.assertGreater(int(response.headers["Retry-After"]),0)
        with patch("app.now",return_value=app.now()+901):
            self.assertEqual(self.post("/login",pin="0372").location,"/")
            self.assertEqual(self.a.get("/").status_code,200)

    def test_customer_access_code(self):
        self.g.get(self.url+"leave")
        with app.admin.app_context():
            code=app.active()["key"]
        self.assertRegex(code,r"^[0-9]{4}$")
        self.assertNotEqual(code,app.admin_pin)
        self.assertIn(code.encode(),self.a.get("/orders/1").data)
        self.assertEqual(self.g.post(self.url+"join",data={"code":self.token[:16]}).status_code,403)
        self.assertEqual(self.g.post(self.url+"join",data={"code":code}).status_code,303)
        self.assertIn(self.token.encode(),self.g.get(self.url).data)
        self.post("/orders/1/renew-code",generation=self.token)
        self.assertNotIn(self.token.encode(),self.g.get(self.url).data)
        self.assertEqual(self.g.post(self.url+"join",data={"code":code}).status_code,403)

    def test_customer_scan_code_lock(self):
        self.setup_scan()
        self.g.get(self.url+"leave")
        for _ in range(5):
            self.assertEqual(self.g.post(self.url+"join",data={"code":app.admin_pin}).status_code,403)
        self.assertEqual(self.g.post(self.url+"join",data={"code":self.scan["key"]}).status_code,429)
        self.assertIn(b"Code gesperrt",self.a.get("/orders/2").data)
        with patch("app.secrets.randbelow",return_value=1 if self.scan["key"]!="0001" else 2):
            self.post("/orders/2/renew-code",generation=self.scan["token"])
        with app.admin.app_context():
            code=app.active()["key"]
        self.assertTrue(code.startswith("000"))
        self.assertEqual(self.g.post(self.url+"join",data={"code":code}).status_code,303)
        self.assertIn(b"Scan #2",self.g.get(self.url).data)

    def stage(self,name):
        f=io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        f.seek(0)
        return self.g.post(self.url,data=dict(token=self.token,file=(f,name)))

    def test_batch_and_reprint(self):
        for name in ("One.png","Two.png","Three.png"):
            self.assertEqual(self.stage(name).status_code,303)
        with app.admin.app_context():
            self.assertEqual(app.active()["state"],"open")
            self.assertEqual(len(app.draft_rows(1)),3)
        self.assertFalse(app.document(1).exists())
        self.assertEqual(self.post("/print/1",copies=1,approve="yes").status_code,409)
        self.g.post(self.url,data=dict(token=self.token,action="remove",id=2))
        self.assertEqual(self.g.post(self.url,data=dict(token=self.token,action="confirm",revision="1,2,3")).status_code,409)
        self.assertEqual(self.confirm(self.url).status_code,200)
        with app.admin.app_context():
            self.assertFalse(app.draft_rows(1))
        with patch("app.subprocess.run") as lp:
            lp.return_value.stdout="ok"
            self.post("/print/1",copies=1,approve="yes")
            self.assertIn(b"Erneut drucken",self.a.get("/orders/1").data)
            self.assertEqual(self.post("/orders/1/reprint",entry="1").location,"/orders/2")
            self.assertEqual(self.post("/orders/1/reprint",entry=["0","1"]).location,"/orders/3")
            lp.assert_called_once()
        self.assertEqual(app.normalize(app.document(2).read_bytes())[1],1)
        self.assertIn(b"Three.png",self.a.get("/orders/2").data)
        self.assertEqual(app.normalize(app.document(3).read_bytes())[1],2)
        self.post("/delete/1")
        self.assertFalse(app.document(1).exists())
        self.assertEqual(self.post("/orders/1/reprint",entry="0").status_code,404)

    def test_discard_draft(self):
        self.stage("secret.png")
        self.post("/orders/1/renew-code",generation=self.token)
        with app.admin.app_context():
            self.assertFalse(app.draft_rows(1))
        self.assertEqual(self.stage("late.png").status_code,403)

    def test_completed_reprint(self):
        self.upload()
        with patch("app.subprocess.run") as lp:
            lp.return_value.stdout="Print-1"
            self.post("/print/1",copies=2,approve="yes")
            self.assertEqual(self.post("/orders/1/complete",state="sent",pages=1).location,"/")
            self.assertIn(b"Abgeschlossen",self.a.get("/orders/1").data)
            self.assertEqual(self.post("/orders/1/reprint",entry="0").location,"/orders/2")
            lp.assert_called_once()
        self.assertEqual(app.document(1).read_bytes(),app.document(2).read_bytes())
        with app.admin.app_context():
            self.assertEqual(app.db().execute("SELECT copies FROM totals WHERE job=1").fetchone()[0],2)
        with patch("app.now",return_value=app.now()+86401):
            self.assertEqual(self.a.get("/orders/1").status_code,404)
            self.assertFalse(app.document(1).exists())

    def test_closed_scan(self):
        self.setup_scan()
        self.add_page()
        self.add_page()
        self.post("/scans/2/release",approve="yes",bundle=["1","2"],**self.fields)
        self.assertIn(b"Auftrag abschlie",self.a.get("/orders/2").data)
        self.post("/orders/2/complete",state="released",**self.fields)
        with app.admin.app_context():
            self.assertIsNone(app.active())
        self.assertEqual(self.g.post(self.download,data=dict(pin=self.scan["pin"])).status_code,403)
        self.assertEqual(self.post("/orders/2/reprint",entry="0").status_code,404)
        self.assertEqual(self.post("/scans/2/print-copy",pages=2,part="1",plan="[[1], [2]]").location,"/orders/4")
        self.assertTrue(app.document(2).exists())
        self.post("/delete/2")
        self.assertFalse(app.document(2).exists())

    def test_notice_required_print(self):
        self.stage("print.png")
        page=self.g.get(self.url).data
        self.assertIn(b"Haftungsausschluss",page)
        self.assertIn(b"24 Stunden",page)
        revision=re.search(rb'name="revision" value="([^"]+)"',page)[1].decode()
        self.assertEqual(self.g.post(self.url,data=dict(token=self.token,action="confirm",revision=revision)).status_code,400)
        with app.admin.app_context():
            self.assertFalse(app.acknowledged(1))
            self.assertEqual(app.active()["state"],"open")
        self.assertEqual(self.confirm(self.url).status_code,200)
        with app.admin.app_context():
            self.assertTrue(app.acknowledged(1))
        self.post("/delete/1")
        with app.admin.app_context():
            self.assertFalse(app.acknowledged(1))
        self.assertEqual(self.post("/direct").status_code,400)

    def test_notice_required_scan(self):
        self.setup_scan(confirm=False)
        page=self.g.get(self.url).data
        self.assertIn(b"Scanauftrag best",page)
        self.assertIn(b"24 Stunden",page)
        self.assertEqual(self.g.post(self.url+"confirm-scan",data=self.fields).status_code,400)
        with patch("app.read_scanner") as device:
            self.assertEqual(self.post("/scans/2/append",source="device",**self.fields).status_code,403)
            device.assert_not_called()
        self.assertEqual(self.post("/confirm-scan",ack="v1",**self.fields).status_code,303)
        self.add_page()
        with app.admin.app_context():
            self.assertEqual(app.db().execute("SELECT channel FROM acknowledgements WHERE job=2").fetchone()[0],"counter")

    def test_quick_scan_respects_active_job(self):
        self.post("/scans",customer="",start="now")
        with app.admin.app_context():
            self.assertEqual(app.active()["id"],1)
            self.assertEqual(app.db().execute("SELECT state FROM jobs WHERE id=2").fetchone()[0],"waiting")
        self.post("/delete/1")
        self.post("/scans",customer="",start="now")
        with app.admin.app_context():
            self.assertEqual(app.active()["id"],3)
            self.assertEqual(app.db().execute("SELECT customer FROM scans WHERE id=3").fetchone()[0],"Kunde 3")

    def test_direct_scan_is_private(self):
        self.assertEqual(self.post("/scans",mode="direct").status_code,400)
        self.post("/scans",mode="direct",ack="v1")
        with app.admin.app_context():
            self.assertEqual(app.active()["id"],1)
            token=app.db().execute("SELECT token FROM jobs WHERE id=2").fetchone()[0]
        self.assertNotIn(b"Kundencode",self.a.get("/orders/2").data)
        f=io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        f.seek(0)
        self.post("/scans/2/append",generation=token,pages=0,file=(f,"seite.png"))
        with self.a.get("/file/2") as response:
            self.assertEqual(response.status_code,200)
        self.assertEqual(self.post("/scans/2/release",generation=token,pages=1,approve="yes").status_code,409)
        self.assertEqual(self.g.post(self.url+"download/2").status_code,403)
        self.post("/orders/2/complete",state="scan",pages=1,generation=token)
        with app.admin.app_context():
            self.assertEqual(app.active()["id"],1)
            self.assertEqual(app.db().execute("SELECT state FROM jobs WHERE id=2").fetchone()[0],"completed")

    def test_combo_one_session(self):
        self.post("/delete/1")
        self.post("/scans",mode="combo",start="now")
        with app.admin.app_context():
            self.token=app.active()["token"]
        self.g.post(self.url+"join",data={"code":self.token})
        self.g.post(self.url+"confirm-scan",data=dict(generation=self.token,ack="v1"))
        self.assertIn(b"Druckdateien hochladen",self.g.get(self.url).data)
        self.fields=dict(generation=self.token,pages=0)
        self.add_page()
        f=io.BytesIO()
        Image.new("RGB",(200,300)).save(f,"PNG")
        f.seek(0)
        self.g.post(self.url,data=dict(token=self.token,file=(f,"druck.png")))
        self.a.get("/orders/2")
        self.assertEqual(self.confirm(self.url+"?print=1").status_code,303)
        self.assertIn(b"Druck #3",self.a.get("/orders/2").data)
        self.assertIn(b"druck.png",self.a.get("/orders/3").data)
        self.assertEqual(self.g.post(self.url,data=dict(token=self.token)).status_code,403)
        self.assertEqual(self.g.post(self.url+"download/2").status_code,403)
        with app.admin.app_context():
            self.assertEqual(app.active()["token"],self.token)

    def test_combo_print_scanned_pages(self):
        self.post("/delete/1")
        self.post("/prices",print_first="0,50",print_next="0,25",scan_first="0,25",scan_next="0,25")
        self.post("/scans",mode="combo",start="now")
        with app.admin.app_context():
            self.fields=dict(generation=app.active()["token"],pages=0)
        self.post("/confirm-scan",ack="v1",**self.fields)
        self.add_page()
        self.post("/scans/2/print-copy",pages=1)
        page=self.a.get("/orders/2").data
        self.assertIn(b"Druck #3",page)
        self.assertIn(b"0,75",page)
