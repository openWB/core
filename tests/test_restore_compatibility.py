"""Check restore staging with local backup archives and no live services."""
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time
import unittest

RUNS = Path(__file__).resolve().parents[1] / "runs"
BROKER = "/usr/sbin/mosquitto"
PUBLISHER = "/usr/bin/mosquitto_pub"
SUBSCRIBER = "/usr/bin/mosquitto_sub"
HAS_MOSQUITTO = all(os.access(path, os.X_OK) for path in (BROKER, PUBLISHER, SUBSCRIBER))


class RestoreCompatibilityTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        for directory in ("runs", "bin", "web", "data/log", "data/restore", "conf.d"):
            (self.base / directory).mkdir(parents=True)
        replacements = {
            "/home/openwb/openwb_restore": "staging",
            "/etc/os-release": "os-release",
            "/usr/lib/os-release": "os-release-fallback",
            "/tmp/openwb-restore-mqtt.": "probe.",
            "/etc/systemd/system/openwb2.service.d/10-version-reset.conf": "pending.conf",
            "/etc/mosquitto/conf.d": "conf.d",
            "/var/lib/mosquitto/dynamic-security.json": "dynamic-security.json",
            "/home/openwb/.config/mosquitto_ctrl": "mosquitto_ctrl",
        }
        for name in ("prepare_restore.sh", "update_version_helpers.sh"):
            script = (RUNS / name).read_text()
            for path, replacement in replacements.items():
                script = script.replace(path, str(self.base / replacement))
            (self.base / "runs" / name).write_text(script)
        sudo = self.base / "bin/sudo"
        sudo.write_text('''#!/bin/bash
case "$1" in
    tar|sha256sum) exec "$@" ;;
    chown) exit 0 ;;
    -n)
        [[ "$#" -eq 4 && "$2" == cat && "$3" == -- &&
            "$4" == "$TEST_ROOT/staging/mosquitto_local/mosquitto.db" ]] || exit 99
        exec "${@:2}" ;;
    rm)
        for path in "${@:2}"; do
            case "$path" in "$TEST_ROOT"/*|-v|-f|-R) ;; *) exit 99 ;; esac
        done
        exec "$@" ;;
    *) exit 99 ;;
esac
''')
        sudo.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{sudo.parent}:{os.environ['PATH']}", "TEST_ROOT": str(self.base)}
        self.run_command("git", "init", "-q", "-b", "master")
        self.run_command("git", "config", "user.name", "Restore Fixture")
        self.run_command("git", "config", "user.email", "restore@example.invalid")
        self.run_command("git", "remote", "add", "origin", str(self.base))
        self.mqtt_files = [self.base / name for name in ("conf.d/openwb-test.conf", "dynamic-security.json",
                                                         "mosquitto_ctrl")]
        for path in self.mqtt_files:
            path.write_text("existing MQTT configuration")

    def run_command(self, *args, check=True):
        return subprocess.run(args, cwd=self.base, env=self.env, text=True, capture_output=True,
                              check=check, timeout=15)

    def create_mqtt_database(self, os_version):
        broker_dir = self.base / "fixture"
        broker_dir.mkdir()
        socket = broker_dir / "mqtt.sock"
        config = broker_dir / "mosquitto.conf"
        config.write_text(f"listener 0 {socket}\nallow_anonymous true\n"
                          f"persistence true\npersistence_location {broker_dir}/\n")
        with (broker_dir / "broker.log").open("w") as log:
            broker = subprocess.Popen([BROKER, "-c", str(config)], stdout=log, stderr=log)
            try:
                for _ in range(100):
                    if socket.exists() or broker.poll() is not None:
                        break
                    time.sleep(0.02)
                self.assertTrue(socket.exists(), (broker_dir / "broker.log").read_text())
                self.run_command(PUBLISHER, "--unix", str(socket), "-t", "openWB/system/os_version",
                                 "-r", "-q", "1", "-m", os_version)
            finally:
                broker.terminate()
                try:
                    broker.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    broker.kill()
                    broker.wait()
        return (broker_dir / "mosquitto.db").read_bytes()

    def prepare_restore(self, version, target_os="trixie", fallback_os=None,
                        mqtt_database=b"not a Mosquitto database"):
        if target_os is not None:
            (self.base / "os-release").write_text(f"VERSION_CODENAME={target_os}\n")
        if fallback_os is not None:
            (self.base / "os-release-fallback").write_text(f"VERSION_CODENAME={fallback_os}\n")
        (self.base / "web/version").write_text(f"{version}\n")
        self.run_command("git", "add", "web/version")
        self.run_command("git", "commit", "-qm", version)
        backup_hash = self.run_command("git", "rev-parse", "HEAD").stdout.strip()
        # The installed version differs from the one recorded in the archive.
        (self.base / "web/version").write_text("2.5.9\n")
        self.run_command("git", "commit", "-qam", "Installed version")
        archive = self.base / "archive"
        files = {"GIT_BRANCH": "", "GIT_HASH": backup_hash,
                 "mosquitto/mosquitto.db": "public", "mosquitto_local/mosquitto.db": mqtt_database,
                 "openWB/data/log/uuid": "test"}
        checksums = []
        for name, value in files.items():
            path = archive / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = value.encode() if isinstance(value, str) else value
            path.write_bytes(data)
            checksums.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
        (archive / "SHA256SUM").write_text("".join(checksums))
        with tarfile.open(self.base / "data/restore/restore.tar.gz", "w:gz") as tar:
            for entry in archive.iterdir():
                tar.add(entry, arcname=entry.name)
        result = self.run_command("bash", "runs/prepare_restore.sh", check=False)
        self.assertFalse(list(self.base.glob("probe.*")), "MQTT probe directory not cleaned up")
        return result

    def assert_restore_rejected(self, result, message):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stdout)
        self.assertFalse((self.base / "data/restore/run_on_boot").exists())
        for path in self.mqtt_files:
            self.assertEqual(path.read_text(), "existing MQTT configuration")

    def test_trixie_accepts_compatible_backup_without_os_metadata(self):
        result = self.prepare_restore("2.5.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.base / "data/restore/run_on_boot").exists())

    def test_second_request_preserves_pending_restore(self):
        first = self.prepare_restore("2.5.0")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        staged_hash = self.base / "staging/GIT_HASH"
        first_hash = staged_hash.read_text()

        second = self.prepare_restore("2.4.0")
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
        self.assertIn("Eine Wiederherstellung ist bereits vorbereitet.", second.stdout)
        self.assertTrue((self.base / "data/restore/run_on_boot").is_file())
        self.assertEqual(staged_hash.read_text(), first_hash)

    def test_trixie_uses_version_from_saved_commit(self):
        self.assert_restore_rejected(self.prepare_restore("2.4.0"), "mit openWB 2.5.0 oder neuer")

    def test_trixie_rejects_2_5_0_prerelease(self):
        self.assert_restore_rejected(self.prepare_restore("2.5.0-alpha.1"), "mit openWB 2.5.0 oder neuer")

    @unittest.skipUnless(HAS_MOSQUITTO, "Mosquitto and its clients are required")
    def test_trixie_accepts_alpha_backup_with_trixie_mqtt_metadata(self):
        database = self.create_mqtt_database("13 (trixie)")
        result = self.prepare_restore("2.5.0-alpha.1", mqtt_database=database)
        self.assertEqual(result.returncode, 0, (self.base / "data/log/restore.log").read_text())
        self.assertTrue((self.base / "data/restore/run_on_boot").exists())
        self.assertEqual((self.base / "staging/mosquitto_local/mosquitto.db").read_bytes(), database)

    @unittest.skipUnless(HAS_MOSQUITTO, "Mosquitto and its clients are required")
    def test_trixie_rejects_backup_with_bullseye_mqtt_metadata(self):
        database = self.create_mqtt_database("11 (bullseye)")
        self.assert_restore_rejected(self.prepare_restore("2.5.0", mqtt_database=database),
                                     "mit deiner openWB nicht kompatibel")

    @unittest.skipUnless(HAS_MOSQUITTO, "Mosquitto and its clients are required")
    def test_trixie_uses_version_for_unrecognized_mqtt_metadata(self):
        database = self.create_mqtt_database("13")
        self.assert_restore_rejected(self.prepare_restore("2.5.0-alpha.1", mqtt_database=database),
                                     "mit openWB 2.5.0 oder neuer")

    def test_trixie_accepts_newer_minor_version(self):
        result = self.prepare_restore("2.10.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.base / "data/restore/run_on_boot").exists())

    @unittest.skipUnless(HAS_MOSQUITTO, "Mosquitto and its clients are required")
    def test_trixie_uses_fallback_os_release(self):
        database = self.create_mqtt_database("13 (trixie)")
        result = self.prepare_restore("2.5.0-alpha.1", target_os=None, fallback_os="trixie",
                                      mqtt_database=database)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.base / "data/restore/run_on_boot").is_file())

    def test_restore_accepts_compatible_version_for_unknown_target_os(self):
        result = self.prepare_restore("2.5.0", target_os=None)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.base / "data/restore/run_on_boot").exists())

    def test_restore_rejects_older_version_for_unknown_target_os(self):
        result = self.prepare_restore("2.5.0-alpha.1", target_os=None)
        self.assert_restore_rejected(result, "mit openWB 2.5.0 oder neuer")

    def test_bullseye_still_accepts_legacy_archives(self):
        result = self.prepare_restore("2.4.0", target_os="bullseye", fallback_os="trixie")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.base / "data/restore/run_on_boot").exists())
