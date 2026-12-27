import json

import pytest

from control.chargelog import process_chargelog
from control.chargelog.process_chargelog import get_log_data

NO_FILTER = {"chargepoint": {"id": []}, "vehicle": {"id": [], "tag": [], "chargemode": []}}


def _entry(end: str, vehicle_id: int = 1) -> dict:
    return {
        "chargepoint": {"id": 3},
        "vehicle": {"id": vehicle_id, "chargemode": "pv_charging", "prio": False, "rfid": None},
        "time": {"begin": end, "end": end, "time_charged": "13:30"},
        "data": {"range_charged": 10, "imported_since_mode_switch": 1000, "power": 11000, "costs": 0.5}
    }


@pytest.fixture(autouse=True)
def charge_log_files(tmp_path, monkeypatch):
    path = tmp_path / "data" / "charge_log"
    path.mkdir(parents=True)
    # Für 12/2025 gibt es keine Datei.
    for month, entries in {
        "202511": [_entry("11/14/2025, 23:59:59"), _entry("11/15/2025, 00:00:00")],
        "202601": [_entry("01/20/2026, 12:00:00", vehicle_id=2), {}],
        "202602": [_entry("02/03/2026, 23:59:59"), _entry("02/04/2026, 00:00:00")],
    }.items():
        (path / f"{month}.json").write_text(json.dumps(entries))
    monkeypatch.setattr(process_chargelog, "_get_parent_file", lambda: tmp_path)


def test_date_range_across_years():
    log_data = get_log_data({"start_date": "2025-11-15", "end_date": "2026-02-03", "filter": NO_FILTER})

    assert [entry["time"]["end"] for entry in log_data["entries"]] == [
        "11/15/2025, 00:00:00", "01/20/2026, 12:00:00", "02/03/2026, 23:59:59"]
    assert log_data["totals"]["imported_since_mode_switch"] == 3000
    assert log_data["totals"]["costs"] == 1.5
    assert log_data["totals"]["time_charged"] == "40:30"


def test_date_range_with_vehicle_filter():
    request_filter = {**NO_FILTER, "vehicle": {**NO_FILTER["vehicle"], "id": [2]}}

    log_data = get_log_data({"start_date": "2025-11-01", "end_date": "2026-02-28", "filter": request_filter})

    assert [entry["vehicle"]["id"] for entry in log_data["entries"]] == [2]
    assert log_data["totals"]["costs"] == 0.5


@pytest.mark.parametrize("month, expected", [("11", 2), ("12", 0)])
def test_single_month(month, expected):
    log_data = get_log_data({"year": "2025", "month": month, "filter": NO_FILTER})

    assert len(log_data["entries"]) == expected
