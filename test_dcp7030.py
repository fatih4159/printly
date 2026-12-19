import io
import unittest
from unittest.mock import patch
import hardware


class BrotherTest(unittest.TestCase):
    @patch("hardware.subprocess.run")
    @patch("hardware.brother_scanners", return_value={"dcp7030:001:002": "/dev/bus/usb/001/002"})
    def test_scan(self, devices, run):
        row = b"@" + (2448).to_bytes(2, "little") + bytes(range(204))*12
        run.return_value.stdout = row * 3508
        with hardware.brother_image("dcp7030:001:002") as img:
            self.assertEqual(img.size, (2448, 3508))
            self.assertEqual(img.getpixel((2447, 3507)), 203)
            pdf = io.BytesIO()
            img.save(pdf, format="PDF", resolution=300)
            self.assertTrue(pdf.getvalue().startswith(b"%PDF"))
        for bad in (row, row*3508 + b"x", row*3507 + b"!" + row[1:]):
            run.return_value.stdout = bad
            with self.assertRaises(OSError):
                hardware.brother_image("dcp7030:001:002")

    @patch("hardware.subprocess.run")
    @patch("hardware.brother_scanners", return_value={})
    def test_removed(self, devices, run):
        with self.assertRaises(OSError):
            hardware.brother_image("dcp7030:001:002")
        run.assert_not_called()

    @patch("hardware.subprocess.run")
    @patch("hardware.brother_scanners", return_value={"test": "/dev/null"})
    def test_diagnostics(self, devices, run):
        import subprocess
        for err, hint in [(13, "SCANNER_GID"), (16, "belegt")]:
            run.side_effect = subprocess.CalledProcessError(
                1, ["helper"], output=b"private", stderr=f"USB (errno {err}: error)".encode())
            with self.assertRaisesRegex(hardware.ScanError, hint) as caught:
                hardware.brother_image("test")
            self.assertNotIn("private", str(caught.exception))
