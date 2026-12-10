"""Read-only ZIP central-directory entry reader and inspector preview tests."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import struct
import unittest
from unittest.mock import patch
import zipfile

from organizer.analysis import engine, readers
from organizer.desktop_service import Desktop
from organizer.files import storage


def make_zip(path: Path, members: dict[str, bytes]):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def make_cp949_zip(path: Path, entry_name: str, payload: bytes = b"ok"):
    """Build a minimal valid ZIP whose filename bytes are CP949 with UTF-8 flag cleared."""
    raw_name = entry_name.encode("cp949")
    crc = zipfile.zlib.crc32(payload) & 0xFFFFFFFF
    size = len(payload)
    local_header = struct.pack(
        "<4sHHHHHIIIHH",
        b"PK\x03\x04", 20, 0, 0, 0, 0, crc, size, size, len(raw_name), 0,
    )
    local_part = local_header + raw_name + payload
    central_header = struct.pack(
        "<4sHHHHHHIIIHHHHHII",
        b"PK\x01\x02", 20, 20, 0, 0, 0, 0, crc, size, size, len(raw_name), 0, 0, 0, 0, 0, 0,
    )
    central_part = central_header + raw_name
    eocd = struct.pack(
        "<4sHHHHIIH",
        b"PK\x05\x06", 0, 0, 1, 1, len(central_part), len(local_part), 0,
    )
    path.write_bytes(local_part + central_part + eocd)


class ZipReaderTests(unittest.TestCase):
    def test_reads_utf8_and_cp949_names_without_decompressing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            utf8_zip = root / "utf8.zip"
            make_zip(utf8_zip, {
                "패킷분석/": b"",
                "패킷분석/01_wireshark_실습.pdf": b"dummy",
                "__MACOSX/._01_wireshark_실습.pdf": b"junk",
                ".DS_Store": b"junk",
                "Thumbs.db": b"junk",
                "../escape.txt": b"evil",
                "패킷분석/02_캡처_정리.docx": b"dummy",
            })
            cp949_zip = root / "cp949.zip"
            make_cp949_zip(cp949_zip, "네트워크_과제/패킷분석_보고서.pdf")

            with patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("must not decompress")), \
                    patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("must not decompress")):
                entries, total, truncated = readers.zip_entries(utf8_zip)
                text = readers.zip_archive(utf8_zip)
                cp_entries, cp_total, _ = readers.zip_entries(cp949_zip)

            self.assertEqual(entries, ["패킷분석/01_wireshark_실습.pdf", "패킷분석/02_캡처_정리.docx"])
            self.assertEqual(total, 2)
            self.assertFalse(truncated)
            self.assertIn("패킷분석", text)
            self.assertIn("01_wireshark_실습", text)
            self.assertNotIn("__MACOSX", text)
            self.assertNotIn("escape", text)
            self.assertEqual(cp_entries, ["네트워크_과제/패킷분석_보고서.pdf"])
            self.assertEqual(cp_total, 1)

    def test_handles_corrupt_empty_offline_and_oversized_zips(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            corrupt = root / "broken.zip"
            corrupt.write_bytes(b"not a zip archive")
            junk_only = root / "junk.zip"
            make_zip(junk_only, {"__MACOSX/._a.pdf": b"x", "empty_dir/": b"", ".DS_Store": b"x"})

            f_corrupt = SimpleNamespace(path=corrupt, ext="zip", offline=False, size=corrupt.stat().st_size)
            text, status = readers.read(f_corrupt)
            self.assertEqual(text, "")
            self.assertIn("읽기 실패", status)
            self.assertEqual(readers.read_zip_preview(f_corrupt), ([], 0, False))

            f_junk = SimpleNamespace(path=junk_only, ext="zip", offline=False, size=junk_only.stat().st_size)
            self.assertEqual(readers.read(f_junk), ("", "판독 가능한 텍스트 없음"))

            f_offline = SimpleNamespace(path=junk_only, ext="zip", offline=True, size=100)
            self.assertEqual(readers.read(f_offline), ("", "오프라인 파일"))
            self.assertEqual(readers.read_zip_preview(f_offline), ([], 0, False))

            f_huge = SimpleNamespace(path=junk_only, ext="zip", offline=False, size=readers.ZIP_MAX_BYTES + 1)
            self.assertEqual(readers.read(f_huge), ("", "256MiB 크기 한도 초과"))
            self.assertEqual(readers.read_zip_preview(f_huge), ([], 0, False))

    def test_ambiguous_zip_rescued_by_entry_names_while_unrelated_stays_unclassified(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            base = datetime(2026, 5, 10, 14, 0, 0).timestamp()
            for idx, name in enumerate(("01_네트워크개요.pdf", "02_TCP_IP.pdf", "DNS_실습.pptx", "패킷분석_강의.pdf")):
                p = root / name
                p.write_bytes(name.encode())
                os.utime(p, (base + idx * 60, base + idx * 60))

            related_zip = root / "첨부파일.zip"
            make_zip(related_zip, {
                "네트워크_패킷/wireshark_패킷분석_실습.pdf": b"a",
                "네트워크_패킷/TCP_IP_캡처.txt": b"b",
            })
            os.utime(related_zip, (base + 600, base + 600))
            before_bytes = related_zip.read_bytes()

            noise_zip = root / "99999.zip"
            make_zip(noise_zip, {"1.png": b"x", "2.png": b"y"})
            os.utime(noise_zip, (base + 660, base + 660))

            with patch.object(storage, "HOME", Path(directory) / "state"):
                study = engine.analyze(root, deep=True, universal=False)

            by_name = {f.name: f for f in study.files}
            self.assertIsNotNone(by_name["첨부파일.zip"].group)
            self.assertIs(by_name["첨부파일.zip"].group, by_name["01_네트워크개요.pdf"].group)
            self.assertEqual(by_name["첨부파일.zip"].excerpt_status, "압축 목록 판독")
            self.assertIsNone(by_name["99999.zip"].group)
            self.assertEqual(related_zip.read_bytes(), before_bytes)
            self.assertEqual(sorted(p.name for p in root.iterdir()),
                             sorted(["01_네트워크개요.pdf", "02_TCP_IP.pdf", "DNS_실습.pptx", "패킷분석_강의.pdf", "첨부파일.zip", "99999.zip"]))

    def test_desktop_detail_returns_bounded_zip_preview_without_extracting(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            bundle = root / "bundle.zip"
            make_zip(bundle, {f"folder/item_{i:02d}.txt": b"data" for i in range(15)})
            note = root / "note.txt"
            note.write_text("hello", encoding="utf-8")

            with patch.object(storage, "HOME", Path(directory) / "state"):
                app = Desktop()
                scan_result = app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})
                rows = {row["name"]: row for row in scan_result["files"]}
                zip_detail = app.run("detail", {"generation": scan_result["generation"], "id": rows["bundle.zip"]["id"]})
                txt_detail = app.run("detail", {"generation": scan_result["generation"], "id": rows["note.txt"]["id"]})

            self.assertEqual(len(zip_detail["archiveEntries"]), readers.ZIP_PREVIEW_LIMIT)
            self.assertEqual(zip_detail["archiveTotal"], 15)
            self.assertFalse(zip_detail["archiveTruncated"])
            self.assertEqual(txt_detail["archiveEntries"], [])
            self.assertEqual(txt_detail["archiveTotal"], 0)

    def test_zip_entries_respects_scan_cap(self):
        with TemporaryDirectory() as directory:
            archive_path = Path(directory) / "many.zip"
            make_zip(archive_path, {f"file_{i}.txt": b"x" for i in range(10)})
            with patch.object(readers, "ZIP_MAX_SCAN", 5):
                entries, total, truncated = readers.zip_entries(archive_path, limit=10)
            self.assertEqual(len(entries), 5)
            self.assertEqual(total, 5)
            self.assertTrue(truncated)
