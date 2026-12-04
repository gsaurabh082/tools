from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_DATA = tempfile.TemporaryDirectory()
os.environ["SCANWEB_DATA_DIR"] = _DATA.name

from fastapi.testclient import TestClient  # noqa: E402

from scanweb import core  # noqa: E402
from scanweb.main import app  # noqa: E402

LONG_VRS = {"OB", "OW", "SQ", "UN", "UT"}


def element(group: int, elem: int, vr: str, value: str) -> bytes:
    raw = value.encode("ascii")
    if len(raw) % 2:
        raw += b"\x00" if vr == "UI" else b" "
    head = struct.pack("<HH", group, elem) + vr.encode("ascii")
    if vr in LONG_VRS:
        return head + b"\x00\x00" + struct.pack("<I", len(raw)) + raw
    return head + struct.pack("<H", len(raw)) + raw


def dicom_file(*, study: str, series: str, modality="CT", maker="GE MEDICAL SYSTEMS", model="Revolution",
               acq: str | None = "20240101120000", exposure: str | None = None) -> bytes:
    meta = element(0x0002, 0x0010, "UI", "1.2.840.10008.1.2.1")
    meta = element(0x0002, 0x0000, "UL", "") [:0] + meta  # group length omitted on purpose; parser stops at group != 2
    body = (
        element(0x0008, 0x0060, "CS", modality)
        + element(0x0008, 0x0070, "LO", maker)
        + element(0x0008, 0x1090, "LO", model)
        + element(0x0020, 0x000D, "UI", study)
        + element(0x0020, 0x000E, "UI", series)
    )
    if acq:
        body += element(0x0008, 0x002A, "DT", acq)
    if exposure:
        body += element(0x0018, 0x1150, "IS", exposure)
    return b"\x00" * 128 + b"DICM" + meta + body


def wait(job_id: str, client: TestClient, limit: float = 20.0) -> dict:
    deadline = time.time() + limit
    while time.time() < deadline:
        data = client.get(f"/api/scans/{job_id}").json()
        if data["status"] in ("done", "failed", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError("scan did not finish")


class ScanWebTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "study1").mkdir()
        (self.root / "study2" / "nested").mkdir(parents=True)
        for i in range(3):
            (self.root / "study1" / f"{i}.dcm").write_bytes(dicom_file(
                study="1.2.3.4", series="1.2.3.4.1", acq=f"2024010112000{i}", exposure="500"))
        (self.root / "study2" / "nested" / "a.dcm").write_bytes(dicom_file(
            study="9.8.7", series="9.8.7.1", modality="PT", maker="SIEMENS", model="Biograph", acq=None))
        (self.root / "notdicom.txt").write_text("hello")
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_scan_reports_per_study_and_per_category(self) -> None:
        started = self.client.post("/api/scans", json={"root": str(self.root)})
        self.assertEqual(started.status_code, 202)
        done = wait(started.json()["id"], self.client)
        self.assertEqual(done["status"], "done", done)
        self.assertEqual((done["studies"], done["series"], done["categories"]), (2, 2, 2))

        data = self.client.get(f"/api/scans/{done['id']}/results").json()
        ct = next(s for st in data["studyReports"] for s in st["series"] if s["Modality"] == "CT")
        self.assertEqual(ct["NumInstances"], 3)
        self.assertIn("AcquisitionDateTime", ct["AcquisitionTimestampSource_asUsedByCapture"])
        self.assertEqual(ct["TagAvailability_usedByAcquisitionDurationFeature"]["ExposureTime"], "3/3 instances")
        pet = next(s for st in data["studyReports"] for s in st["series"] if s["Modality"] == "PT")
        self.assertTrue(pet["AcquisitionTimestampSource_asUsedByCapture"].startswith("NONE"))
        makers = {c["manufacturer"] for c in data["categoryReports"]}
        self.assertEqual(makers, {"GE MEDICAL SYSTEMS", "SIEMENS"})
        self.assertIn("Acquisition-duration tags by scanner category", data["categoryMarkdown"])

    def test_scan_writes_no_files_unless_asked(self) -> None:
        job = self.client.post("/api/scans", json={"root": str(self.root)}).json()
        wait(job["id"], self.client)
        self.assertFalse(list(self.root.rglob("*report*.json")))
        job = self.client.post("/api/scans", json={"root": str(self.root), "writeReports": True}).json()
        done = wait(job["id"], self.client)
        self.assertTrue((self.root / "study1" / "acquisition_duration_availability_report.txt").is_file())
        self.assertTrue(done["written"])

    def test_exports(self) -> None:
        job = self.client.post("/api/scans", json={"root": str(self.root)}).json()
        wait(job["id"], self.client)
        csv_text = self.client.get(f"/api/scans/{job['id']}/export", params={"kind": "studies-csv"}).text
        self.assertIn("SeriesInstanceUID", csv_text.splitlines()[0])
        self.assertEqual(len(csv_text.strip().splitlines()), 3)
        self.assertEqual(self.client.get(f"/api/scans/{job['id']}/export", params={"kind": "nope"}).status_code, 422)
        self.assertIn("GE MEDICAL SYSTEMS", self.client.get(f"/api/scans/{job['id']}/export", params={"kind": "category-csv"}).text)

    def test_find_study_folder(self) -> None:
        job = self.client.post("/api/find", json={"root": str(self.root), "studyUid": "9.8.7"}).json()
        done = wait(job["id"], self.client)
        data = self.client.get(f"/api/scans/{done['id']}/results").json()
        self.assertEqual([Path(m["folder"]).name for m in data["matchList"]], ["nested"])
        self.assertEqual(self.client.post("/api/find", json={"root": str(self.root), "studyUid": "abc; rm"}).status_code, 400)

    def test_bad_input_is_a_clear_error(self) -> None:
        for root in ("", str(self.root / "missing"), str(self.root / "notdicom.txt")):
            response = self.client.post("/api/scans", json={"root": root or " "})
            self.assertIn(response.status_code, (400, 422))
        self.assertEqual(self.client.get("/api/scans/doesnotexist").status_code, 404)

    def test_empty_folder_completes_with_zero_studies(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        done = wait(self.client.post("/api/scans", json={"root": str(empty)}).json()["id"], self.client)
        self.assertEqual((done["status"], done["studies"]), ("done", 0))

    def test_browse_lists_only_directories(self) -> None:
        data = self.client.get("/api/browse", params={"path": str(self.root)}).json()
        self.assertEqual(sorted(e["name"] for e in data["entries"]), ["study1", "study2"])
        self.assertEqual(self.client.get("/api/browse", params={"path": str(self.root / "notdicom.txt")}).status_code, 400)

    def test_finished_scan_survives_restart(self) -> None:
        job = self.client.post("/api/scans", json={"root": str(self.root)}).json()
        wait(job["id"], self.client)
        core._JOBS.clear()
        self.assertEqual(self.client.get(f"/api/scans/{job['id']}/results").json()["status"], "done")
        self.assertTrue(any(s["id"] == job["id"] for s in self.client.get("/api/scans").json()))


if __name__ == "__main__":
    unittest.main()
