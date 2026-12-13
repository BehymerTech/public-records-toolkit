import os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import render_systemd_unit as r

class UnitTests(unittest.TestCase):
    def render(self, **kw):
        a = dict(user="svc", repo=str(ROOT), case="/srv/case", python="/usr/bin/python3"); a.update(kw)
        return r.render_unit(**a)

    def test_placeholders_filled_and_key_settings_present(self):
        u = self.render()
        self.assertNotIn("@", u)
        for want in ("User=svc", f"WorkingDirectory={ROOT}", "ReadWritePaths=/srv/case ", "ExecStart=/usr/bin/python3 -m ui.server",
                     "WantedBy=multi-user.target", "EnvironmentFile=-/etc/default/public-records-toolkit-ui", "NoNewPrivileges=true", "ProtectSystem=strict"):
            self.assertIn(want, u)

    def test_rejects_values_that_could_inject_directives(self):
        for bad in ("a\nExecStartPre=/bin/evil", "has space", "x@y", ""):
            with self.assertRaises(ValueError):
                self.render(case=bad)

    def test_env_file(self):
        e = r.render_env("/srv/case", "::", "8770")
        self.assertIn("PRT_CASE=/srv/case", e); self.assertIn("PRT_PORT=8770", e); self.assertIn("PRT_HOST=::", e)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze not available")
    def test_systemd_analyze_accepts_the_unit(self):
        d = Path(tempfile.mkdtemp())
        try:
            u = d / "public-records-toolkit-ui.service"
            u.write_text(self.render(user=os.environ.get("USER", "root"), case=str(d)))
            p = subprocess.run(["systemd-analyze", "verify", str(u)], capture_output=True, text=True)
            problems = [l for l in p.stderr.splitlines() if "public-records-toolkit-ui.service" in l]
            self.assertEqual(problems, [], p.stderr)
        finally:
            shutil.rmtree(d)

    def test_install_script_is_valid_bash_and_executable(self):
        s = ROOT / "packaging" / "systemd" / "install.sh"
        self.assertTrue(os.access(s, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", str(s)]).returncode, 0)

if __name__ == "__main__":
    unittest.main()

class UserScope(unittest.TestCase):
    def test_user_unit_has_no_user_or_root_only_settings(self):
        u = r.render_unit("", str(ROOT), "/srv/case", "/usr/bin/python3", scope="user")
        self.assertNotIn("@", u)
        self.assertNotIn("User=", u)
        self.assertNotIn("ProtectSystem", u)
        self.assertIn("WantedBy=default.target", u)
        self.assertIn("EnvironmentFile=-%h/.config/public-records-toolkit/ui.env", u)
        self.assertIn(f"WorkingDirectory={ROOT}", u)

    def test_bad_scope_rejected(self):
        with self.assertRaises(ValueError):
            r.render_unit("u", str(ROOT), "/c", "/usr/bin/python3", scope="both")

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze not available")
    def test_systemd_analyze_accepts_the_user_unit(self):
        d = Path(tempfile.mkdtemp())
        try:
            u = d / "public-records-toolkit-ui.service"
            u.write_text(r.render_unit("", str(ROOT), str(d), sys.executable, scope="user"))
            p = subprocess.run(["systemd-analyze", "--user", "verify", str(u)], capture_output=True, text=True)
            problems = [l for l in p.stderr.splitlines() if "public-records-toolkit-ui.service" in l]
            self.assertEqual(problems, [], p.stderr)
        finally:
            shutil.rmtree(d)
