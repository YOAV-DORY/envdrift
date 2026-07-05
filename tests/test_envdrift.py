import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import envdrift

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "webapp"


def run_cli(*argv):
    """Run envdrift.main, capturing stdout/stderr and exit code."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = envdrift.main(list(argv) + ["--no-color"])
    return code, out.getvalue(), err.getvalue()


class ParseEnvFileTests(unittest.TestCase):
    def test_parses_keys_quotes_export_and_warns_on_malformed(self):
        keys, warnings = envdrift.parse_env_file(FIXTURE / ".env")
        self.assertEqual(keys["DATABASE_URL"], "postgres://localhost:5432/app")
        self.assertEqual(keys["STRIPE_KEY"], "sk_test_123")  # export + quotes stripped
        self.assertEqual(keys["LOG_LEVEL"], "debug")  # inline comment stripped
        self.assertIn("SECRET_TOKEN", keys)
        self.assertEqual(len(warnings), 1)
        self.assertIn("malformed", warnings[0])


class ScanCodeTests(unittest.TestCase):
    def setUp(self):
        self.usages = envdrift.scan_code(FIXTURE)

    def test_finds_vars_across_all_languages(self):
        expected = {"STRIPE_KEY", "DATABASE_URL", "VITE_API_BASE",
                    "REDIS_URL", "LOG_LEVEL", "SENTRY_DSN", "NODE_ENV"}
        self.assertTrue(expected.issubset(set(self.usages)))

    def test_stripe_key_found_in_both_js_and_ruby(self):
        files = {loc.split(":")[0] for loc in self.usages["STRIPE_KEY"]}
        self.assertEqual(files, {"app.js", "billing.rb"})

    def test_log_level_found_in_python_and_php(self):
        files = {loc.split(":")[0] for loc in self.usages["LOG_LEVEL"]}
        self.assertEqual(files, {"worker.py", "legacy.php"})

    def test_skips_node_modules(self):
        self.assertNotIn("SHOULD_NOT_APPEAR", self.usages)


class ScanCommandTests(unittest.TestCase):
    def test_scan_reports_seeded_drift_and_exits_zero(self):
        code, out, _ = run_cli("scan", str(FIXTURE))
        self.assertEqual(code, 0)
        for var in ("VITE_API_BASE", "SENTRY_DSN", "SECRET_TOKEN", "OLD_FEATURE_FLAG"):
            self.assertIn(var, out)
        self.assertNotIn("NODE_ENV", out)  # default-ignored

    def test_scan_json_output(self):
        code, out, _ = run_cli("scan", str(FIXTURE), "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        issues = payload["issues"]
        self.assertEqual(issues["code_not_in_example"],
                         ["LOG_LEVEL", "SENTRY_DSN", "VITE_API_BASE"])
        self.assertEqual(issues["env_not_in_example"], ["SECRET_TOKEN"])
        self.assertEqual(issues["code_not_in_env"], ["SENTRY_DSN", "VITE_API_BASE"])
        self.assertEqual(issues["dead_in_example"], ["OLD_FEATURE_FLAG"])
        self.assertEqual(issues["env_unused_in_code"], ["SECRET_TOKEN"])


class CheckCommandTests(unittest.TestCase):
    def test_check_fails_on_drift(self):
        code, out, _ = run_cli("check", str(FIXTURE))
        self.assertEqual(code, 1)
        self.assertIn("VITE_API_BASE", out)
        self.assertIn("SECRET_TOKEN", out)
        self.assertIn("OLD_FEATURE_FLAG", out)

    def test_allow_dead_and_ignore_narrow_failures(self):
        code, out, _ = run_cli(
            "check", str(FIXTURE), "--allow-dead",
            "--ignore", "VITE_API_BASE", "--ignore", "SENTRY_DSN",
            "--ignore", "SECRET_TOKEN", "--ignore", "LOG_LEVEL",
        )
        self.assertEqual(code, 0)
        self.assertNotIn("OLD_FEATURE_FLAG", out)

    def test_missing_root_is_usage_error(self):
        code, _, err = run_cli("check", "/nonexistent/place")
        self.assertEqual(code, 2)
        self.assertIn("not a directory", err)


class ExampleCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = Path(self.tmp) / "webapp"
        shutil.copytree(FIXTURE, self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_dry_run_does_not_write(self):
        before = (self.root / ".env.example").read_text()
        code, out, _ = run_cli("example", str(self.root), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("VITE_API_BASE=", out)
        self.assertEqual((self.root / ".env.example").read_text(), before)

    def test_example_fixes_drift_without_leaking_secrets(self):
        code, out, _ = run_cli("example", str(self.root))
        self.assertEqual(code, 0)
        content = (self.root / ".env.example").read_text()
        for key in ("LOG_LEVEL=", "SECRET_TOKEN=", "SENTRY_DSN=", "VITE_API_BASE="):
            self.assertIn(key, content)
        self.assertNotIn("abc123", content)  # SECRET_TOKEN value must not leak
        self.assertNotIn("sk_test_123", content)

        # existing lines preserved
        self.assertIn("# Copy to .env and fill in values", content)

        # after fixing, check passes once the dead entry is removed
        cleaned = "\n".join(l for l in content.splitlines()
                            if not l.startswith("OLD_FEATURE_FLAG"))
        (self.root / ".env.example").write_text(cleaned + "\n")
        code, _, _ = run_cli("check", str(self.root))
        self.assertEqual(code, 0)

    def test_example_created_when_absent(self):
        (self.root / ".env.example").unlink()
        code, out, _ = run_cli("example", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("created", out)
        content = (self.root / ".env.example").read_text()
        self.assertIn("DATABASE_URL=", content)
        self.assertIn("VITE_API_BASE=", content)

    def test_idempotent_when_no_drift(self):
        run_cli("example", str(self.root))
        before = (self.root / ".env.example").read_text()
        code, out, _ = run_cli("example", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("already documents", out)
        self.assertEqual((self.root / ".env.example").read_text(), before)


if __name__ == "__main__":
    unittest.main()
