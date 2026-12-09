#!/usr/bin/env python3
"""UI entry for the existing OS updater; never performs a migration itself."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import uuid

ROOT = Path("/var/lib/openwb-os-update-entry")
STARTER_URL = "https://openwb.de/uploads/openwb-os-update.py"
UNIT = "openwb-os-update-entry.service"
UPDATER_UNIT = "openwb-os-migrate-auto.service"
TOPIC = "openWB/system/os_update"


def legacy_os():
    release = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator:
            release[key] = value.strip("'\"")
    return release.get("VERSION_ID") == "11" and release.get("ID") in ("debian", "raspbian")


def active(unit):
    result = subprocess.run(
        ["systemctl", "show", unit, "--property=ActiveState", "--value"],
        capture_output=True, text=True, timeout=10, check=True)
    return result.stdout.strip() in ("active", "activating", "deactivating", "reloading")


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def atomic(path, content):
    if path.is_symlink():
        raise RuntimeError("Unsafe update entry file")
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as output:
        temporary = Path(output.name)
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(state):
    atomic(ROOT / "state.json", (json.dumps(state) + "\n").encode())


def load():
    path = ROOT / "state.json"
    if path.is_symlink():
        raise RuntimeError("Unsafe update entry state")
    return json.loads(path.read_text()) if path.exists() else {}


def publish(state):
    result = {
        "available": legacy_os(),
        "state": state.get("state", "ready"),
        "dismissed": state.get("dismissed_boot_id") == boot_id(),
    }
    if result["available"]:
        try:
            info = os.statvfs("/")
            result["storage_free_bytes"] = info.f_bavail * info.f_frsize
        except OSError:
            pass  # The updater still performs the authoritative storage check.
    subprocess.run(["mosquitto_pub", "-p", "1886", "-t", TOPIC, "-r", "-q", "1",
                    "-m", json.dumps(result)], check=True, timeout=10)
    print(json.dumps(result), flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("OS updater redirect refused")


def worker(run):
    if len(run) != 32 or uuid.UUID(hex=run).hex != run:
        raise ValueError("Invalid update entry run")
    state = load()
    if state.get("run") != run or type(state.get("feedback")) is not bool:
        raise RuntimeError("Update entry request changed")
    work = ROOT / run
    try:
        # Fixed HTTPS endpoint and system CA validation, no user-controlled URL.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(STARTER_URL, timeout=60) as response:
            if response.status != 200:
                raise RuntimeError("OS updater download failed")
            content = response.read(1024 * 1024 + 1)
        if not content or len(content) > 1024 * 1024:
            raise RuntimeError("Invalid OS updater size")
        starter = work / "starter.py"
        with starter.open("xb") as output:
            output.write(content)
        starter.chmod(0o600)
        # The existing starter retains the choice and verifies its pinned client,
        # signed image manifest, checksums and all target/OS/data contracts.
        state["state"] = "running"
        save(state)
        publish(state)
        subprocess.run(["/usr/bin/python3", str(starter), "--feedback",
                        "yes" if state["feedback"] else "no"],
                       stdin=subprocess.DEVNULL, check=True)
    except Exception:
        state["state"] = "failed"
        save(state)
        publish(state)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "later", "start", "worker"))
    parser.add_argument("--feedback", choices=("yes", "no"))
    parser.add_argument("--run")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise RuntimeError("Root privileges required")
    os.umask(0o077)
    if not legacy_os():
        if args.action == "status":
            publish({})
            return
        raise RuntimeError("OS updater entry is only for the legacy OS")
    if any(path.is_symlink() for path in (ROOT, *ROOT.parents)):
        raise RuntimeError("Unsafe update entry directory")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.stat().st_uid != 0 or ROOT.stat().st_mode & 0o077:
        raise RuntimeError("Update entry directory must be root-private")
    if args.action == "worker":
        worker(args.run)
        return
    fd = os.open(ROOT / "request.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = load()
        running = active(UNIT) or active(UPDATER_UNIT)
        if args.action == "status":
            if running:
                state["state"] = "running"
            elif state.get("state") in ("queued", "running"):
                state["state"] = "failed"
            publish(state)
            return
        if running:
            state["state"] = "running"
            publish(state)
            return
        if args.action == "later":
            state.update(state="ready", dismissed_boot_id=boot_id())
            save(state)
            publish(state)
            return
        if args.feedback is None:
            raise RuntimeError("Feedback choice must be saved before starting")
        run = uuid.uuid4().hex
        work = ROOT / run
        work.mkdir(mode=0o700)
        snapshot = work / "entry.py"
        shutil.copyfile(Path(__file__), snapshot)
        snapshot.chmod(0o400)
        state = {"state": "queued", "run": run, "feedback": args.feedback == "yes"}
        save(state)
        try:
            subprocess.run(
                ["systemd-run", "--no-block", "--unit=" + UNIT, "--collect",
                 "--description=openWB OS update requested from settings",
                 "--property=Type=exec", "--property=UMask=0077",
                 "--property=StandardOutput=append:" + str(work / "run.log"),
                 "--property=StandardError=inherit",
                 "/usr/bin/python3", str(snapshot), "worker", "--run", run],
                check=True, capture_output=True, text=True, timeout=15)
        except Exception:
            state["state"] = "failed"
            save(state)
            publish(state)
            raise
        publish(load())
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
