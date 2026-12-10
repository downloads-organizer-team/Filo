"""Tests for WAL journal recovery, torn-line tolerance, and identify_files fast paths."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import eligibility, engine
from organizer.desktop_service import Desktop
from organizer.files import storage


class PerfAndWalTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Inbox"
        self.root.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))
        self.app = Desktop()

    def test_wal_replay_tolerates_truncated_trailing_line_and_compacts(self):
        history_dir = storage.HOME / "History"
        history_dir.mkdir(parents=True, exist_ok=True)
        src = self.root / "sample.txt"
        dst = self.root / "Folder" / "sample.txt"
        dst.parent.mkdir()
        dst.write_bytes(b"hello-wal")
        sha = eligibility.checksum(dst)
        log = history_dir / "20261205-010000-000000-abcdef.json"
        storage.save(
            log,
            [
                dict(
                    src=str(src),
                    dst=str(dst),
                    uid="1:1:0",
                    size=9,
                    mtime_ns=0,
                    destination_mode="new",
                    status="planned",
                    sha=sha,
                    transaction="finished",
                )
            ],
        )
        wal = storage.wal_path(log)
        # Valid WAL update followed by a torn partial JSON line.
        wal.write_text(
            json.dumps({"i": 0, "u": {"status": "moved", "reason": ""}}, ensure_ascii=False)
            + "\n"
            + '{"i":0,"u":{"status":"un',
            encoding="utf-8",
        )
        rows = storage.read_history(log)
        self.assertEqual(rows[0]["status"], "moved")
        storage.recover_interrupted()
        self.assertFalse(wal.exists())
        compacted = json.loads(log.read_text(encoding="utf-8"))
        self.assertEqual(compacted[0]["status"], "moved")

    def test_wal_removed_after_normal_move_and_undo(self):
        for i in range(4):
            (self.root / f"별빛_보고서_{i}.txt").write_bytes(f"body-{i}".encode())
        self.app.scan(dict(deep=False, covers=False, folderMode="new"))
        self.app.execute(self.app.preview(dict(kind="organize")))
        self.assertEqual(list((storage.HOME / "History").glob("*.wal")), [])
        self.app.execute(self.app.preview(dict(kind="undo")))
        self.assertEqual(list((storage.HOME / "History").glob("*.wal")), [])

    def test_identify_files_prefilters_large_same_size_different_content(self):
        size = 320 * 1024  # > 256 KiB quick_fingerprint threshold
        p1 = self.root / "alpha.bin"
        p2 = self.root / "beta.bin"
        p3 = self.root / "alpha (1).bin"
        p1.write_bytes(b"A" * size)
        p2.write_bytes(b"B" * size)
        p3.write_bytes(b"A" * size)

        full_hashed = []
        orig_checksum = eligibility.checksum

        def spy_checksum(path, on_chunk=None):
            full_hashed.append(Path(path).name)
            return orig_checksum(path, on_chunk)

        # Call identify_files directly with default checksum reference synced to spy
        with patch.object(eligibility, "checksum", side_effect=spy_checksum), \
             patch.object(eligibility, "_DEFAULT_CHECKSUM", new=eligibility.checksum):
            study = engine.analyze(
                self.root, False, False, roots=[self.root], dedupe=True, dedupe_method="trash"
            )
        # beta.bin has different head/tail -> eliminated before full SHA-256!
        self.assertNotIn("beta.bin", full_hashed)
        self.assertIn("alpha.bin", full_hashed)
        self.assertIn("alpha (1).bin", full_hashed)
        dup_groups = [g for g in study.groups if g.title_kind == "duplicate"]
        self.assertEqual(len(dup_groups), 1)
        self.assertEqual([f.name for f in dup_groups[0].members], ["alpha (1).bin"])

    def test_preview_move_and_undo_skip_full_hashing(self):
        for i in range(4):
            (self.root / f"별빛_보고서_{i}.txt").write_bytes(f"unique-body-{i}-{i*17}".encode())
        self.app.scan(dict(deep=False, covers=False, folderMode="new"))

        hashed = []
        orig_checksum = storage.checksum

        def spy_checksum(path, on_chunk=None):
            hashed.append(Path(path).name)
            return orig_checksum(path, on_chunk)

        with patch.object(storage, "checksum", side_effect=spy_checksum):
            move_preview = self.app.preview(dict(kind="organize"))
            self.assertEqual(hashed, [], "preview(organize) should not read/hash file bytes")
            self.assertEqual(len([r for r in move_preview["rows"] if not r["skip"]]), 4)

            self.app.execute(move_preview)
            self.assertEqual(len(hashed), 4, "execute(organize) should hash each moved file once")
            hashed.clear()

            undo_preview = self.app.preview(dict(kind="undo"))
            self.assertEqual(hashed, [], "preview(undo) should not read/hash file bytes")
            self.assertEqual(len([r for r in undo_preview["rows"] if not r["skip"]]), 4)

            self.app.execute(undo_preview)
            self.assertEqual(len(hashed), 4, "execute(undo) should verify each restored file once")

        self.assertEqual(len(list(self.root.glob("별빛_보고서_*.txt"))), 4)


if __name__ == "__main__":
    unittest.main()
