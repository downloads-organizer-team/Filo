"""Tests for cancelable move/undo preview & execute, automatic rollback, ETA progress, and structured results."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis.scan_progress import TaskProgress, item_work
from organizer.desktop_service import Desktop
from organizer.files import storage


class CancelAndResultTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Inbox"
        self.root.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))
        self.events = []
        self.app = Desktop(status=self.events.append)

    def write(self, name: str, data: bytes) -> Path:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def make_two_projects(self):
        a = [
            self.write("은하수_견적.xlsx", b"a1-budget"),
            self.write("은하수_시안.png", b"a2-design"),
            self.write("은하수_일정.pdf", b"a3-sched"),
        ]
        b = [
            self.write("달빛정원_기획.docx", b"b1-plan"),
            self.write("달빛정원_도면.png", b"b2-draw"),
            self.write("달빛정원_예산.xlsx", b"b3-cost"),
        ]
        return a, b

    def test_preview_cancel_stops_without_disk_changes(self):
        a, b = self.make_two_projects()
        self.app.scan(dict(deep=False, covers=False, folderMode="new"))
        self.events.clear()

        def cancel_on_check(event):
            self.events.append(event)
            if isinstance(event, dict) and event.get("phase") == "check":
                self.app.cancel.set()

        self.app.status = cancel_on_check
        with self.assertRaises(InterruptedError):
            self.app.preview(dict(kind="organize"))
        self.assertIsNone(self.app.plan)
        self.assertTrue(all(p.is_file() for p in a + b))
        check_events = [e for e in self.events if isinstance(e, dict) and e.get("phase") == "check"]
        self.assertTrue(check_events)
        self.assertTrue(all(e["cancelable"] is True for e in check_events))
        self.assertIsNotNone(check_events[0]["etaSeconds"])

        # Undo preview is also cancelable with check-phase progress.
        self.app.cancel.clear()
        self.app.status = self.events.append
        plan = self.app.preview(dict(kind="organize"))
        self.app.execute(plan)
        self.events.clear()
        self.app.status = cancel_on_check
        with self.assertRaises(InterruptedError):
            self.app.preview(dict(kind="undo"))
        self.assertIsNone(self.app.plan)
        self.assertTrue(any(e.get("label") == "되돌릴 파일과 경로 확인 중" for e in self.events if isinstance(e, dict)))

    def test_move_cancel_mid_execution_auto_rolls_back_and_cleans_empty_dirs(self):
        a, b = self.make_two_projects()
        originals = {p: p.read_bytes() for p in a + b}
        self.app.scan(dict(deep=False, covers=False, folderMode="new"))
        plan = self.app.preview(dict(kind="organize"))
        self.events.clear()

        real_relocate = storage.relocate
        moved_calls = 0

        def cancel_after_two(src, dst):
            nonlocal moved_calls
            real_relocate(src, dst)
            moved_calls += 1
            if moved_calls == 2:
                self.app.cancel.set()

        with patch.object(storage, "relocate", side_effect=cancel_after_two):
            result = self.app.execute(dict(token=plan["token"], detailed=True))

        self.assertTrue(result["cancelled"])
        self.assertEqual(result["summary"]["moved"], 0)
        self.assertEqual(result["summary"]["rolledBack"], 2)
        self.assertEqual(result["summary"]["rollbackFailed"], 0)
        self.assertEqual(result["summary"]["notAttempted"], 4)
        self.assertEqual(result["issues"], [])
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        self.assertFalse((self.root / "은하수").exists())
        self.assertFalse((self.root / "달빛정원").exists())

        rollback_events = [e for e in self.events if isinstance(e, dict) and e.get("phase") == "rollback"]
        self.assertTrue(rollback_events)
        self.assertTrue(all(e["cancelable"] is False for e in rollback_events))
        self.assertIn("원위치 복구 중", rollback_events[0]["label"])

    def test_move_cancel_before_duplicate_cleanup_preserves_duplicates(self):
        a, _ = self.make_two_projects()
        dup = self.write("은하수_견적 (1).xlsx", b"a1-budget")
        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="delete"))
        plan = self.app.preview(dict(kind="organize"))

        real_relocate = storage.relocate
        moved_calls = 0

        def cancel_after_one(src, dst):
            nonlocal moved_calls
            real_relocate(src, dst)
            moved_calls += 1
            if moved_calls == 1:
                self.app.cancel.set()

        with patch.object(storage, "relocate", side_effect=cancel_after_one):
            result = self.app.execute(dict(token=plan["token"], detailed=True))

        self.assertTrue(result["cancelled"])
        self.assertTrue(dup.is_file())
        self.assertEqual(result["summary"]["deleted"], 0)
        self.assertEqual(result["summary"]["rolledBack"], 1)
        self.assertTrue(all(p.is_file() for p in a))

    def test_undo_cancel_mid_execution_rolls_back_and_keeps_batch_restorable(self):
        a, b = self.make_two_projects()
        originals = {p: p.read_bytes() for p in a + b}
        self.app.scan(dict(deep=False, covers=False, folderMode="new"))
        plan = self.app.preview(dict(kind="organize"))
        self.app.execute(plan)

        undo_plan = self.app.preview(dict(kind="undo"))
        self.events.clear()
        real_relocate = storage.relocate
        restored_calls = 0

        def cancel_after_two(src, dst):
            nonlocal restored_calls
            real_relocate(src, dst)
            restored_calls += 1
            if restored_calls == 2:
                self.app.cancel.set()

        with patch.object(storage, "relocate", side_effect=cancel_after_two):
            result = self.app.execute(dict(token=undo_plan["token"], detailed=True))

        self.assertTrue(result["cancelled"])
        self.assertEqual(result["kind"], "undo")
        self.assertEqual(result["summary"]["moved"], 0)
        self.assertEqual(result["summary"]["rolledBack"], 2)
        self.assertEqual(result["summary"]["rollbackFailed"], 0)
        self.assertEqual(result["summary"]["notAttempted"], 4)
        self.assertTrue(all(not p.exists() for p in a + b))
        self.assertTrue(any(
            isinstance(e, dict) and e.get("phase") == "rollback" and "되돌리기 취소됨" in e.get("label", "")
            for e in self.events
        ))

        # Subsequent full undo MUST still succeed cleanly.
        self.app.cancel.clear()
        retry_plan = self.app.preview(dict(kind="undo"))
        self.assertEqual(len([r for r in retry_plan["rows"] if not r["skip"]]), 6)
        retry_res = self.app.execute(dict(token=retry_plan["token"], detailed=True))
        self.assertFalse(retry_res["cancelled"])
        self.assertEqual(retry_res["summary"]["moved"], 6)
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})

    def test_detailed_execution_result_groups_by_folder_and_separates_issues(self):
        a, b = self.make_two_projects()
        dup = self.write("은하수_견적 (1).xlsx", b"a1-budget")
        self.app.scan(dict(deep=False, covers=False, folderMode="new", dedupe=True, dedupeMethod="delete"))
        plan = self.app.preview(dict(kind="organize"))
        # Tamper with one file in project B so project B is skipped while project A + dup succeed.
        b[0].write_bytes(b"changed-after-preview")

        result = self.app.execute(dict(token=plan["token"], detailed=True))
        self.assertFalse(result["cancelled"])
        self.assertEqual(result["summary"]["moved"], 3)
        self.assertEqual(result["summary"]["folders"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertEqual(result["summary"]["skipped"], 3)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["name"], "은하수")
        self.assertEqual(len(result["groups"][0]["files"]), 3)
        self.assertEqual(len(result["deletedFiles"]), 1)
        self.assertEqual(result["deletedFiles"][0]["name"], dup.name)
        self.assertEqual(len(result["issues"]), 3)
        self.assertTrue(result["lines"])

    def test_task_progress_eta_recalibrates_on_slowdown(self):
        emitted = []
        clock = [100.0]
        with patch("organizer.analysis.scan_progress.monotonic", side_effect=lambda: clock[0]):
            prog = TaskProgress(emitted.append, phase="execute", cancelable=True)
            total = item_work(100 * 1024 * 1024, hash_reads=1, io_ops=10)
            prog.start("파일 이동 중", total, 10)
            clock[0] = 101.0  # Fast: 20% in 1s -> ~4s remaining
            prog.update(total // 5, total, 2, 10, force=True)
            fast_eta = emitted[-1]["etaSeconds"]
            clock[0] = 110.0  # Slowdown: only 30% in 10s -> ETA should increase
            prog.update((total * 3) // 10, total, 3, 10, force=True)
            slow_eta = emitted[-1]["etaSeconds"]
            clock[0] = 120.0
            prog.update(total, total, 10, 10, force=True)
            done_eta = emitted[-1]["etaSeconds"]

        self.assertGreater(fast_eta, 0)
        self.assertGreater(slow_eta, fast_eta)
        self.assertEqual(done_eta, 0)


if __name__ == "__main__":
    unittest.main()
