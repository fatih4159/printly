import unittest
from unittest.mock import patch
from lan import resolve


class AddressTests(unittest.TestCase):
    @patch("lan.address", return_value="192.168.188.41")
    def test_auto(self, read):
        self.assertEqual(resolve("auto", "eth0", "wlan0"), "192.168.188.41")
        read.assert_called_once_with("eth0")

    def test_no_unsafe_fallback(self):
        for addr in [None, "10.77.0.1", "8.8.8.8", "127.0.0.1"]:
            with patch("lan.address", return_value=addr), self.assertRaises(RuntimeError):
                resolve("auto", "eth0", "wlan0")
        with self.assertRaises(ValueError):
            resolve("auto", "wlan0", "wlan0")
        for addr in ["0.0.0.0", "10.77.0.1"]:
            with self.assertRaises(ValueError):
                resolve(addr, "eth0", "wlan0")

    def test_fixed(self):
        self.assertEqual(resolve("127.0.0.1","eth0","wlan0"),"127.0.0.1")
        with patch("lan.address", return_value="192.168.188.41"), self.assertRaisesRegex(RuntimeError, "192.168.188.41"):
            resolve("192.0.2.99","eth0","wlan0")

class PortalTests(unittest.TestCase):
    def test_redirect(self):
        import http.client
        import threading
        from http.server import HTTPServer
        from lan_portal import Landing,Redirect
        self.assertFalse(Landing.verify_request(None,None,("10.77.0.4",1234)))
        self.assertTrue(Landing.verify_request(None,None,("192.168.188.45",1234)))
        with HTTPServer(("127.0.0.1",0),Redirect) as server:
            for host,status in [("printly.local",302),("other.local",404)]:
                thread=threading.Thread(target=server.handle_request,daemon=True)
                thread.start()
                client=http.client.HTTPConnection(*server.server_address,timeout=3)
                client.request("GET","/",headers={"Host":host})
                result=client.getresponse()
                self.assertEqual(result.status,status)
                if status==302:
                    self.assertEqual(result.getheader("Location"),"http://printly.local:8787/login")
                result.read()
                client.close()
                thread.join(3)
