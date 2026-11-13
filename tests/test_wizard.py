"""End-to-end test of ark-wizard: real process, real HTTP, fixture hardware."""
import http.cookiejar
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

import helpers

HW = {
    "ram_gb": 32.0,
    "cpu": {"threads": 8, "avx2": True},
    "gpu": "none", "gpus": [],
    "usb": {"sdr": [], "gps": [], "serial": []},
    "tty": [],
    "disks": [
        {"name": "sda", "size_gb": 32.0, "boot_media": True, "has_ark_data": False, "model": "USB"},
        {"name": "sdb", "size_gb": 1000.0, "boot_media": False, "has_ark_data": False, "model": "SSD"},
    ],
    "max_data_disk_gb": 1000.0,
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class WizardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ark-wiz-"))
        cls.rdir, cls.state = cls.tmp / "run", cls.tmp / "state"
        cls.rdir.mkdir()
        cls.state.mkdir()
        (cls.rdir / "hw.json").write_text(json.dumps(HW))
        (cls.rdir / "labels.json").write_text(json.dumps({"ark.io/gpu": "none"}))
        cls.port = free_port()
        env = dict(os.environ, ARK_RUN_DIR=str(cls.rdir), ARK_STATE_DIR=str(cls.state),
                   ARK_WIZARD_PORT=str(cls.port), ARK_ROLES_PATH=str(helpers.ROLES),
                   ARK_LIB_DIR=str(helpers.LIB), ARK_PACKS_DIR=str(cls.tmp / "packs"))
        cls.proc = subprocess.Popen([sys.executable, str(helpers.BIN / "ark-wizard")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        cls.token = (cls.rdir / "wizard.token").read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)

    def opener(self, login=True):
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        if login:
            op.open(self.url("/login"), urllib.parse.urlencode({"token": self.token}).encode())
        return op

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def post(self, op, path, data):
        try:
            r = op.open(self.url(path), urllib.parse.urlencode(data, doseq=True).encode())
            return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_a_login_required(self):
        op = self.opener(login=False)
        self.assertIn("ARK: вход", op.open(self.url("/")).read().decode())
        self.assertEqual(self.post(op, "/provision", {"cluster": "new"})[0], 403)

    def test_b_wizard_lists_roles_and_disk(self):
        html = self.opener().open(self.url("/")).read().decode()
        self.assertEqual(html.count("name='role'"), 18)
        self.assertIn("name='data_device'", html)
        self.assertNotIn(">sda:", html)  # boot media is never offered

    def test_c_validation(self):
        op = self.opener()
        base = {"cluster": "new", "role": ["net"], "data_mode": "format", "data_device": "sdb"}
        self.assertEqual(self.post(op, "/provision", {**base, "format_confirm": "nope"})[0], 400)
        self.assertEqual(self.post(op, "/provision", {**base, "data_device": "sda", "format_confirm": "sda"})[0], 400)
        enc = {**base, "format_confirm": "sdb", "encrypt": "1"}
        self.assertEqual(self.post(op, "/provision", {**enc, "pass1": "longenough", "pass2": "different1"})[0], 400)
        self.assertEqual(self.post(op, "/provision", {**enc, "pass1": "short", "pass2": "short"})[0], 400)
        self.assertEqual(self.post(op, "/provision", {"cluster": "join", "join_code": "garbage"})[0], 400)
        self.assertFalse((self.rdir / "provision.json").exists())

    def test_d_provision_writes_staging_and_passfile(self):
        op = self.opener()
        status, _ = self.post(op, "/provision", {
            "cluster": "new", "role": ["net", "knowledge", "cellular"],
            "data_mode": "format", "data_device": "sdb", "format_confirm": "sdb",
            "encrypt": "1", "pass1": "correct horse", "pass2": "correct horse"})
        self.assertEqual(status, 200)
        prov = json.loads((self.rdir / "provision.json").read_text())
        self.assertEqual(prov["roles"], ["net", "knowledge"])  # cellular blocked: no SDR
        self.assertEqual(prov["data"], {"mode": "format", "device": "/dev/sdb", "encrypt": True})
        self.assertNotIn("correct horse", json.dumps(prov))
        passfile = self.rdir / "data.pass"
        self.assertEqual(passfile.read_text(), "correct horse")
        self.assertEqual(passfile.stat().st_mode & 0o777, 0o600)
        # once provisioned: no second provisioning, GET shows status
        self.assertEqual(self.post(op, "/provision", {"cluster": "new"})[0], 400)
        self.assertIn("Кластер", op.open(self.url("/")).read().decode())


if __name__ == "__main__":
    unittest.main()
