"""Exercise the version checks with a temporary Git repository and no live services."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

RUNS = Path(__file__).resolve().parents[1] / "runs"


class VersionOrderTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        for directory in ("runs", "data/log", "data/restore", "bin"):
            (self.base / directory).mkdir(parents=True)
        for name in ("update_version_helpers.sh", "update_self.sh", "prepare_downgrade.sh"):
            shutil.copyfile(RUNS / name, self.base / "runs" / name)
        for name in ("update_self.sh", "update_version_helpers.sh"):
            script = self.base / "runs" / name
            script.write_text(script.read_text().replace("DRY_RUN=0", "DRY_RUN=1").replace(
                "/etc/systemd/system/openwb2.service.d/10-version-reset.conf", str(self.base / "pending.conf")))
        # Never reach the VM broker or privileged reboot commands, even on test failure.
        for name in ("sudo", "mosquitto_pub"):
            stub = self.base / "bin" / name
            stub.write_text("#!/bin/bash\nexit 99\n")
            stub.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{self.base / 'bin'}:{os.environ['PATH']}"}
        self.git("init", "-q", "-b", "master")
        self.git("config", "user.name", "Version Fixture")
        self.git("config", "user.email", "version@example.invalid")
        self.git("remote", "add", "origin", str(self.base))

    def run_command(self, *args, check=True, env=None):
        return subprocess.run(args, cwd=self.base, env=env or self.env, text=True,
                              capture_output=True, check=check, timeout=15)

    def git(self, *args):
        return self.run_command("git", *args).stdout.strip()

    def commit(self, day, tag=None):
        date = f"2026-01-{day:02d}T00:00:00Z"
        self.run_command("git", "commit", "-qm", tag or date, "--allow-empty",
                         env={**self.env, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
        if tag:
            self.git("tag", "-a", tag, "-m", tag)
        return self.git("rev-parse", "HEAD")

    def script(self, name, *args, check=True):
        return self.run_command("bash", str(self.base / "runs" / name), *args, check=check)

    def helpers(self, command, *args):
        return self.run_command("bash", "-c", 'set -eo pipefail; source runs/update_version_helpers.sh; ' + command,
                                "bash", *args).stdout.strip()

    def test_numeric_tag_order_and_train_selection(self):
        for tag in ("2.2.4", "2.3.0-alpha.1", "2.3.0-Beta.2", "2.3.0-Beta.10", "2.3.0-RC.1",
                    "2.3.0", "2.3.0-Patch.1", "2.4.0-alpha.2"):
            self.commit(1, tag)
        body = 'OPENWB_BASE_DIR=$PWD; selectLatestTrainTag "$1"'
        self.assertEqual(self.helpers(body, "Beta"), "2.3.0-Patch.1")
        self.assertEqual(self.helpers(body, "Release"), "2.3.0-Patch.1")
        self.git("tag", "-d", "2.3.0", "2.3.0-Patch.1", "2.3.0-RC.1")
        self.assertEqual(self.helpers(body, "Beta"), "2.3.0-Beta.10")
        self.assertEqual(self.helpers(body, "Release"), "2.2.4")
        self.commit(1, "2.3.1")
        self.assertEqual(self.helpers(body, "Release"), "2.3.1")

    def test_backport_is_rejected_as_update_despite_newer_committer_date(self):
        older_version = self.commit(6, "2.2.4")
        installed = self.commit(3, "2.3.0-alpha.1")
        result = self.script("update_self.sh", "Release", "*HEAD*", "--check")
        self.assertEqual(json.loads(result.stdout), {"commit": older_version, "tag": "2.2.4", "reset_required": True})
        result = self.script("update_self.sh", "Release", "2.2.4", "--apply", older_version, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Update rejected", (self.base / "data/log/update.log").read_text())
        self.assertEqual(self.git("rev-parse", "HEAD"), installed)

    def test_untagged_commit_falls_back_to_date_and_identical_commit_needs_no_reset(self):
        target = self.commit(2, "2.3.0-Beta.1")
        self.assertFalse(json.loads(self.script("update_self.sh", "Beta", "*HEAD*", "--check").stdout)["reset_required"])
        self.commit(4)
        plan = json.loads(self.script("update_self.sh", "Beta", "*HEAD*", "--check").stdout)
        self.assertEqual(plan, {"commit": target, "tag": "2.3.0-Beta.1", "reset_required": True})

    def test_pinned_tag_move_is_rejected_in_apply(self):
        installed = self.commit(6, "2.2.4")
        target = self.commit(3, "2.3.0-Beta.1")
        moved = self.commit(4, "2.3.0-Beta.2")
        self.git("checkout", "--detach", installed)
        plan = json.loads(self.script("update_self.sh", "Beta", "2.3.0-Beta.1", "--check").stdout)
        self.assertEqual(plan, {"commit": target, "tag": "2.3.0-Beta.1", "reset_required": False})
        self.script("update_self.sh", "Beta", plan["tag"], "--apply", plan["commit"])
        self.git("tag", "-f", plan["tag"], moved)
        result = self.script("update_self.sh", "Beta", plan["tag"], "--apply", plan["commit"], check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Checked update tag no longer points", (self.base / "data/log/update.log").read_text())

    def test_downgrade_preparation_uses_tag_order_before_any_privileged_step(self):
        older_version = self.commit(6, "2.2.4")
        installed = self.commit(3, "2.3.0-Beta.1")
        future = self.commit(2, "2.3.0-Beta.2")
        self.git("checkout", "--detach", installed)
        forward = self.script("prepare_downgrade.sh", "Beta", "2.3.0-Beta.2", future, check=False)
        self.assertEqual(forward.returncode, 1)
        backward = self.script("prepare_downgrade.sh", "Release", "2.2.4", older_version, check=False)
        # 99 is the sudo stub: the valid downgrade reaches staging but cannot write anything.
        self.assertEqual(backward.returncode, 99)
        self.assertFalse((self.base / "pending.conf").exists())
        self.assertEqual(self.git("rev-parse", "HEAD"), installed)

    def test_metadata_uses_same_order_and_identifies_comparison_base(self):
        backport = self.commit(6, "2.2.4")
        installed = self.commit(3, "2.3.0-Beta.2")
        target = self.commit(2, "2.3.0-Beta.10")
        self.git("checkout", "--detach", installed)
        data = json.loads(self.helpers('key=$(exactVersionTagKey . "$1"); '
                                      'buildVersionMetadata . refs/tags/2.3.0-Beta.10 "$2" "$1" "$key"', installed,
                                      json.dumps({tag: tag for tag in ("2.2.4", "2.3.0-Beta.2", "2.3.0-Beta.10")})))
        self.assertEqual(data["base_commit"], installed)
        self.assertEqual(data["commit"], target)
        self.assertEqual(data["tag"], "2.3.0-Beta.10")
        self.assertEqual(data["ordered_tags"], ["2.3.0-Beta.10", "2.3.0-Beta.2", "2.2.4"])
        self.assertIs(data["reset_required"], False)
        self.assertEqual(data["tags"]["2.2.4"]["commit"], backport)
        self.assertIs(data["tags"]["2.2.4"]["reset_required"], True)
