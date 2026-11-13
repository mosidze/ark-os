import json
import pathlib
import unittest
from unittest import mock

import helpers
from helpers import C


class JoinCodeTest(unittest.TestCase):
    def test_roundtrip(self):
        servers = ["https://ark-abc123.local:6443", "https://192.168.10.1:6443"]
        code = C.encode_join_code(servers, "tok123")
        self.assertTrue(code.startswith("ARK1."))
        self.assertEqual(C.decode_join_code(code), (servers, "tok123"))

    def test_rejects_garbage(self):
        for bad in ("", "xyz", "ARK1.", "ARK1.!!!", "ARK2.abc"):
            with self.assertRaises(ValueError, msg=bad):
                C.decode_join_code(bad)

    def test_rejects_missing_fields(self):
        import base64
        raw = base64.urlsafe_b64encode(json.dumps({"servers": [], "token": "t"}).encode()).decode()
        with self.assertRaises(ValueError):
            C.decode_join_code("ARK1." + raw)


class K3sTest(unittest.TestCase):
    def setUp(self):
        self.tmp, self.rdir, self.state = helpers.sandbox()
        self.k3s = helpers.load_script("ark-k3s")

    def prov(self, **over):
        p = {"cluster": "new", "roles": ["net", "ai"], "labels": {"ark.io/gpu": "none"}}
        p.update(over)
        return p

    def test_new_cluster_command(self):
        with mock.patch("socket.gethostname", return_value="ark-aaaaaa"):
            cmd = self.k3s.build_command(self.prov())
        self.assertEqual(cmd[:3], ["k3s", "server", "--cluster-init"])
        self.assertIn("ark.io/role-ai=true", cmd)
        self.assertIn("ark.io/gpu=none", cmd)
        token = cmd[cmd.index("--token") + 1]
        self.assertEqual(len(token), 48)
        self.assertEqual((self.state / "k3s-cluster-token").read_text().strip(), token)
        self.assertEqual((self.state / "k3s-cluster-token").stat().st_mode & 0o777, 0o600)
        # token is stable across restarts
        with mock.patch("socket.gethostname", return_value="ark-aaaaaa"):
            again = self.k3s.build_command(self.prov())
        self.assertEqual(again[again.index("--token") + 1], token)

    def test_join_agent_and_server(self):
        code = C.encode_join_code(["https://10.0.0.5:6443", "https://10.0.0.6:6443"], "tokX")
        with mock.patch.object(self.k3s, "reachable", side_effect=lambda u: u.endswith("0.6:6443")):
            agent = self.k3s.build_command(self.prov(cluster="join", join_code=code))
            server = self.k3s.build_command(self.prov(cluster="join", join_code=code, join_as="server"))
        self.assertEqual(agent[:2], ["k3s", "agent"])
        self.assertEqual(agent[agent.index("--server") + 1], "https://10.0.0.6:6443")
        self.assertEqual(server[:2], ["k3s", "server"])
        self.assertNotIn("--cluster-init", server)

    def test_join_unreachable_fails(self):
        code = C.encode_join_code(["https://10.0.0.5:6443"], "t")
        with mock.patch.object(self.k3s, "reachable", return_value=False):
            with self.assertRaises(SystemExit):
                self.k3s.build_command(self.prov(cluster="join", join_code=code))

    def test_airgap_images_staged_once(self):
        src = self.tmp / "airgap"
        src.mkdir()
        (src / "images.tar.zst").write_text("x")
        self.k3s.AIRGAP_DIR = src
        self.k3s.stage_airgap_images()
        dest = self.k3s.DATA_DIR / "agent/images/images.tar.zst"
        self.assertTrue(dest.exists())
        dest.write_text("changed")
        self.k3s.stage_airgap_images()
        self.assertEqual(dest.read_text(), "changed")  # not overwritten


class NetTest(unittest.TestCase):
    def setUp(self):
        helpers.sandbox()
        self.net = helpers.load_script("ark-net")

    def run_main(self, prov, leases=(), carriers=()):
        with mock.patch.object(self.net.C, "load_provision", return_value=prov), \
             mock.patch.object(self.net, "wait_for_lease", return_value=set(leases)), \
             mock.patch.object(self.net, "ethernet_links_with_carrier", return_value=list(carriers)), \
             mock.patch.object(self.net, "serve") as serve:
            rc = self.net.main()
        return rc, serve

    def test_client_when_dhcp_lease_exists(self):
        rc, serve = self.run_main({}, leases=["enp1s0"], carriers=["enp1s0"])
        self.assertEqual(rc, 0)
        serve.assert_not_called()

    def test_server_only_when_no_lease(self):
        rc, serve = self.run_main({}, leases=[], carriers=["enp2s0", "enp3s0"])
        serve.assert_called_once_with("enp2s0")

    def test_no_carrier_means_no_server(self):
        rc, serve = self.run_main({}, leases=[], carriers=[])
        self.assertEqual(rc, 0)
        serve.assert_not_called()

    def test_forced_client_mode_never_serves(self):
        rc, serve = self.run_main({"net": {"mode": "client"}}, leases=[], carriers=["enp2s0"])
        self.assertEqual(rc, 0)
        serve.assert_not_called()

    def test_forced_server_interface(self):
        rc, serve = self.run_main({"net": {"mode": "server", "interface": "enp9s0"}}, leases=["x"])
        serve.assert_called_once_with("enp9s0")

    def test_dnsmasq_config(self):
        self.net.CONF = pathlib.Path(C.RUN_DIR) / "dnsmasq.conf"
        self.net.write_dnsmasq("enp2s0")
        conf = self.net.CONF.read_text()
        self.assertIn("interface=enp2s0", conf)
        self.assertIn("bind-interfaces", conf)
        self.assertIn("dhcp-range=192.168.10.100,192.168.10.250,12h", conf)
        self.assertIn("address=/setup.lan/192.168.10.1", conf)


class DataTest(unittest.TestCase):
    TREE = [
        {"name": "sda", "path": "/dev/sda", "type": "disk", "label": None, "mountpoints": [None],
         "children": [{"name": "sda1", "path": "/dev/sda1", "type": "part", "label": "ARK-ESP", "mountpoints": [None]}]},
        {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "label": None, "mountpoints": [None],
         "children": [{"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part", "label": None, "mountpoints": ["/mnt/x"]}]},
        {"name": "sdb", "path": "/dev/sdb", "type": "disk", "label": None, "mountpoints": [None], "children": []},
    ]

    def setUp(self):
        helpers.sandbox()
        self.data = helpers.load_script("ark-data")

    def check(self, device):
        with mock.patch.object(self.data, "lsblk_tree", return_value=self.TREE):
            return self.data.check_target(device)

    def test_refuses_boot_media(self):
        with self.assertRaises(SystemExit) as cm:
            self.check("/dev/sda")
        self.assertIn("boot media", str(cm.exception))

    def test_refuses_mounted_disk(self):
        with self.assertRaises(SystemExit) as cm:
            self.check("/dev/nvme0n1")
        self.assertIn("mounted", str(cm.exception))

    def test_accepts_free_disk(self):
        self.assertEqual(self.check("/dev/sdb")["name"], "sdb")

    def test_refuses_unknown_disk(self):
        with self.assertRaises(SystemExit):
            self.check("/dev/sdz")

    def test_init_requires_yes(self):
        with mock.patch.object(self.data.C, "sh") as sh:
            with self.assertRaises(SystemExit):
                self.data.cmd_init(mock.Mock(device="/dev/sdb", encrypt=False, yes=False))
            sh.assert_not_called()

    def test_encrypt_requires_passphrase_file(self):
        with mock.patch.object(self.data, "lsblk_tree", return_value=self.TREE), \
             mock.patch.object(self.data.C, "sh") as sh:
            with self.assertRaises(SystemExit):
                self.data.cmd_init(mock.Mock(device="/dev/sdb", encrypt=True, yes=True))
            sh.assert_not_called()


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp, self.rdir, self.state = helpers.sandbox()
        self.apply = helpers.load_script("ark-apply")

    def test_format_flow_persists_and_wipes_passphrase(self):
        prov = {"cluster": "new", "roles": ["net"], "passphrase": "leak",
                "data": {"mode": "format", "device": "/dev/sdb", "encrypt": True}}
        C.write_json_atomic(C.STAGING, prov)
        C.PASSFILE.write_text("secret-pass")
        calls = []
        with mock.patch.object(self.apply.C, "sh", side_effect=lambda cmd, **kw: calls.append(cmd)), \
             mock.patch.object(self.apply.C, "is_mountpoint", return_value=True):
            self.assertEqual(self.apply.main(), 0)
        self.assertEqual(calls[0], ["ark-data", "init", "/dev/sdb", "--yes", "--encrypt"])
        self.assertEqual(calls[1], ["ark-data", "mount"])
        self.assertEqual(calls[2][:3], ["systemctl", "start", "--no-block"])
        self.assertFalse(C.PASSFILE.exists())
        saved = json.loads(C.PERSISTENT.read_text())
        self.assertNotIn("passphrase", saved)
        self.assertEqual(C.PERSISTENT.stat().st_mode & 0o777, 0o600)

    def test_no_format_for_existing_or_none(self):
        for mode in ("existing", "none"):
            C.write_json_atomic(C.STAGING, {"cluster": "new", "data": {"mode": mode}})
            calls = []
            with mock.patch.object(self.apply.C, "sh", side_effect=lambda cmd, **kw: calls.append(cmd)), \
                 mock.patch.object(self.apply.C, "is_mountpoint", return_value=True):
                self.apply.main()
            self.assertNotIn("init", [c[1] for c in calls if c[0] == "ark-data"], mode)


if __name__ == "__main__":
    unittest.main()
