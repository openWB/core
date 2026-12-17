import io
import tarfile
from pathlib import Path

import pytest

from helpermodules.data_migration.data_migration import MigrateData

LOG_DIR = "var/www/html/openWB/web/logging/data/ladelog"


def _tarinfo(name: str, member_type: bytes, linkname: str = "") -> tarfile.TarInfo:
    tarinfo = tarfile.TarInfo(name)
    tarinfo.type = member_type
    tarinfo.mode = 0o755 if member_type == tarfile.DIRTYPE else 0o644
    tarinfo.linkname = linkname
    return tarinfo


@pytest.mark.parametrize("name, member_type, expected", [
    pytest.param(f"{LOG_DIR}/202001.csv", tarfile.REGTYPE, True, id="regular file"),
    pytest.param(LOG_DIR, tarfile.DIRTYPE, True, id="directory"),
    pytest.param(f"{LOG_DIR}/..hidden", tarfile.REGTYPE, True, id="dots in file name"),
    pytest.param(f"{LOG_DIR}/link", tarfile.SYMTYPE, False, id="symlink"),
    pytest.param(f"{LOG_DIR}/link", tarfile.LNKTYPE, False, id="hardlink"),
    pytest.param(f"{LOG_DIR}/fifo", tarfile.FIFOTYPE, False, id="fifo"),
    pytest.param(f"{LOG_DIR}/char", tarfile.CHRTYPE, False, id="character device"),
    pytest.param(f"{LOG_DIR}/block", tarfile.BLKTYPE, False, id="block device"),
    pytest.param("../evil", tarfile.REGTYPE, False, id="path traversal"),
    pytest.param(f"{LOG_DIR}/../../evil", tarfile.REGTYPE, False, id="path traversal inside"),
    pytest.param(f"{LOG_DIR}/..", tarfile.DIRTYPE, False, id="parent directory"),
    pytest.param("/etc/evil", tarfile.REGTYPE, False, id="absolute path"),
])
def test_is_safe_tar_path(name, member_type, expected):
    assert MigrateData._is_safe_tar_path(_tarinfo(name, member_type, "target")) is expected


def test_extract_files_only_extracts_regular_files_and_directories(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    archive_dir = tmp_path / "data" / "data_migration"
    archive_dir.mkdir(parents=True)
    with tarfile.open(archive_dir / "data_migration.tar.gz", "w:gz") as tar:
        tar.addfile(_tarinfo(LOG_DIR, tarfile.DIRTYPE))
        good = _tarinfo(f"{LOG_DIR}/202001.csv", tarfile.REGTYPE)
        good.size = 4
        tar.addfile(good, io.BytesIO(b"data"))
        tar.addfile(_tarinfo(f"{LOG_DIR}/symlink", tarfile.SYMTYPE, "/etc/passwd"))
        tar.addfile(_tarinfo(f"{LOG_DIR}/hardlink", tarfile.LNKTYPE, f"{LOG_DIR}/202001.csv"))
        tar.addfile(_tarinfo(f"{LOG_DIR}/fifo", tarfile.FIFOTYPE))
        tar.addfile(_tarinfo(f"{LOG_DIR}/device", tarfile.CHRTYPE))

    MigrateData({})._extract_files("ladelog")

    extracted = tmp_path / "data" / "data_migration" / LOG_DIR
    assert sorted(path.name for path in extracted.iterdir()) == ["202001.csv"]
    assert (extracted / "202001.csv").read_bytes() == b"data"
