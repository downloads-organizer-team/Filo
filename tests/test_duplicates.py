"""Synthetic tests for hash-based duplicate cleanup, safety checks, trash/delete, and history."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import engine
from organizer.desktop_service import Desktop
from organizer.files import storage


class DuplicateCleanupTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Inbox"
        self.root.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))
        self.app = Desktop()

    def write(self, name: str, data: bytes, mtime: float | None = None) -> Path:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def test_options_defaults_persistence_and_validation(self):
        opts = Desktop().options()
        self.assertTrue(opts["dedupe"])
        self.assertEqual(opts["dedupeMethod"], "trash")

        self.write("alpha.pdf", b"hello")
        self.app.scan(dict(deep=False, covers=False, dedupe=False, dedupeMethod="delete"))
        persisted = Desktop().options()
        self.assertFalse(persisted["dedupe"])
        self.assertEqual(persisted["dedupeMethod"], "delete")

        with self.assertRaises(ValueError):
            self.app.scan(dict(deep=False, covers=False, dedupeMethod="shred"))

    def test_same_hash_grouped_same_size_different_hash_excluded(self):
        orig = self.write("a.pdf", b"12345678")
        copy = self.write("a (1).pdf", b"12345678")
        diff = self.write("b.pdf", b"87654321")

        study = engine.analyze(
            self.root, False, False, roots=[self.root], dedupe=True, dedupe_method="delete"
        )
        dup_groups = [g for g in study.groups if g.title_kind == "duplicate"]
        self.assertEqual(len(dup_groups), 1)
        self.assertEqual([f.name for f in dup_groups[0].members], ["a (1).pdf"])
        self.assertEqual(dup_groups[0].members[0].duplicate_of.path, orig)
        self.assertIsNone(next(f for f in study.files if f.path == diff).duplicate_of)

        # Dedupe off -> no duplicate group, legacy hold behavior preserved.
        off = engine.analyze(
            self.root, False, False, roots=[self.root], dedupe=False, dedupe_method="delete"
        )
        self.assertEqual(off.groups, [])
        copy_file = next(f for f in off.files if f.path == copy)
        self.assertTrue(copy_file.hold_reason.startswith("동일 내용"))

    def test_representative_prefers_non_copy_then_older_then_shorter(self):
        newer = self.write("long_name.txt", b"same-content", mtime=2000.0)
        older = self.write("short.txt", b"same-content", mtime=1000.0)
        copy_older = self.write("short - 복사본.txt", b"same-content", mtime=500.0)

        study = engine.analyze(self.root, False, False, roots=[self.root], dedupe=True, dedupe_method="trash")
        dup_group = next(g for g in study.groups if g.title_kind == "duplicate")
        self.assertEqual({f.path for f in dup_group.members}, {newer, copy_older})
        for f in dup_group.members:
            self.assertEqual(f.duplicate_of.path, older)

    def test_delete_mode_removes_duplicate_and_moves_representative_together(self):
        p1 = self.write("은하수_견적.xlsx", b"budget-data")
        p2 = self.write("은하수_시안.png", b"design-data")
        p3 = self.write("은하수_일정.pdf", b"sched-data")
        dup = self.write("은하수_견적 (1).xlsx", b"budget-data")

        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="delete"))
        preview = self.app.preview(dict(kind="organize"))
        actions = {r["name"]: r["action"] for r in preview["rows"]}
        self.assertEqual(actions["은하수_견적 (1).xlsx"], "delete")
        self.assertEqual(actions["은하수_견적.xlsx"], "move")

        report = self.app.execute(preview)
        self.assertFalse(dup.exists())
        self.assertFalse(p1.exists())
        self.assertTrue((self.root / "은하수" / "은하수_견적.xlsx").is_file())
        self.assertTrue(any("영구 삭제" in line for line in report))
        self.assertTrue(any("이동 완료" in line for line in report))

        # Undo restores moved files and reports deleted file as non-restorable without crashing.
        undo_preview = self.app.preview(dict(kind="undo"))
        self.assertTrue(any("영구 삭제" in r["skip"] for r in undo_preview["rows"]))
        undo_report = self.app.execute(undo_preview)
        self.assertTrue(p1.is_file())
        self.assertTrue(p2.is_file())
        self.assertTrue(p3.is_file())
        self.assertTrue(any("영구 삭제되어 복원할 수 없습니다" in line for line in undo_report))

    def test_content_changed_after_preview_skips_deletion(self):
        orig = self.write("doc.pdf", b"same-bytes")
        copy = self.write("doc (1).pdf", b"same-bytes")

        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="delete"))
        preview = self.app.preview(dict(kind="organize"))
        copy.write_bytes(b"DIFF-BYTES")

        report = self.app.execute(preview)
        self.assertTrue(orig.is_file())
        self.assertTrue(copy.is_file())
        self.assertTrue(any("건너뜀" in line for line in report))

    def test_representative_deleted_before_execute_skips_deletion(self):
        orig = self.write("doc.pdf", b"same-bytes")
        copy = self.write("doc (1).pdf", b"same-bytes")

        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="delete"))
        preview = self.app.preview(dict(kind="organize"))
        orig.unlink()

        report = self.app.execute(preview)
        self.assertTrue(copy.is_file())
        self.assertTrue(any("대표 파일" in line for line in report))

    def test_trash_path_uses_shfileoperationw_and_records_history(self):
        orig = self.write("doc.pdf", b"same-bytes")
        copy = self.write("doc (1).pdf", b"same-bytes")
        called = []

        def fake_shfileop(op_ptr):
            op = op_ptr._obj
            self.assertEqual(op.wFunc, storage.FO_DELETE)
            self.assertTrue(op.fFlags & storage.FOF_ALLOWUNDO)
            self.assertTrue(op.fFlags & storage.FOF_NOCONFIRMATION)
            self.assertTrue(op.fFlags & storage.FOF_SILENT)
            self.assertTrue(op.fFlags & storage.FOF_NOERRORUI)
            called.append(True)
            copy.unlink()
            return 0

        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="trash"))
        with patch.object(storage, "is_fixed_drive", return_value=True), \
             patch.object(storage.ctypes.windll.shell32, "SHFileOperationW", side_effect=fake_shfileop):
            preview = self.app.preview(dict(kind="organize"))
            self.assertEqual(preview["rows"][0]["action"], "trash")
            report = self.app.execute(preview)

        self.assertEqual(len(called), 1)
        self.assertTrue(orig.is_file())
        self.assertFalse(copy.exists())
        self.assertTrue(any("휴지통 이동" in line for line in report))

        history = storage.recent_history()
        self.assertEqual(history[0]["trashed"], 1)
        self.assertEqual(history[0]["deleted"], 0)
        batch_id = history[0]["id"]
        undo_preview = self.app.preview(dict(kind="undo", batch=batch_id))
        self.assertEqual(undo_preview["rows"][0]["skip"], "휴지통에서 직접 복원하세요.")
        undo_report = self.app.execute(undo_preview)
        self.assertTrue(any("휴지통에서 직접 복원하세요" in line for line in undo_report))

    def test_non_fixed_drive_skips_trash_safely(self):
        orig = self.write("doc.pdf", b"same-bytes")
        copy = self.write("doc (1).pdf", b"same-bytes")

        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="trash"))
        with patch.object(storage, "is_fixed_drive", return_value=False):
            preview = self.app.preview(dict(kind="organize"))
            self.assertIn("휴지통을 쓸 수 없는 드라이브", preview["rows"][0]["skip"])
            self.app.execute(preview)
        self.assertTrue(orig.is_file())
        self.assertTrue(copy.is_file())

    def test_extension_mode_includes_duplicate_group_when_enabled(self):
        self.write("a.pdf", b"p1")
        self.write("b.pdf", b"p2")
        self.write("c.pdf", b"p3")
        self.write("x.exe", b"identical")
        self.write("x (1).exe", b"identical")

        res = self.app.scan(dict(groupBy="extension", folderMode="new", dedupe=True, dedupeMethod="trash"))
        kinds = {g["kind"] for g in res["groups"]}
        self.assertIn("duplicate", kinds)
        self.assertIn("extension", kinds)


if __name__ == "__main__":
    unittest.main()
