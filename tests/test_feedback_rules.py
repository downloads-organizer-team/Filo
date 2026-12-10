"""Saved classification rules listing, selective deletion, and reset tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.desktop_service import Desktop
from organizer.files import feedback, storage
from organizer.models import DownloadContext


class FeedbackRulesManagerTests(unittest.TestCase):
    def _create_sample_files(self, root: Path):
        for name in (
            "alpha_01.txt", "alpha_02.txt", "alpha_03.txt",
            "beta_report_01.txt", "beta_report_02.txt", "beta_report_03.txt",
            "misc_memo.txt",
        ):
            (root / name).write_text(f"sample content for {name}", encoding="utf-8")

    def test_list_delete_and_clear_rules_across_desktop_lifecycle(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            self._create_sample_files(root)
            state_dir = Path(directory) / "state"

            with patch.object(storage, "HOME", state_dir):
                app = Desktop()
                # Works even before any scan has run.
                empty = app.run("listRules", {})
                self.assertEqual(empty["total"], 0)

                scan1 = app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})
                by_name = {f["name"]: f for f in scan1["files"]}

                # Record download metadata to verify clearRules preserves downloads.
                target_file = app.study.files[by_name["misc_memo.txt"]["id"]]
                feedback.record_download(target_file.uid, DownloadContext(
                    url="https://example.edu/files/misc_memo.txt",
                    domain="example.edu",
                    page_title="Course Files",
                ))

                # Create a manual group, pin one file to hold, and add a cannot-link relation.
                app.run("edit", {
                    "generation": scan1["generation"],
                    "kind": "create",
                    "files": [
                        by_name["beta_report_01.txt"]["id"],
                        by_name["beta_report_02.txt"]["id"],
                        by_name["beta_report_03.txt"]["id"],
                    ],
                    "title": "수동 묶음",
                })
                scan2 = app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})
                by_name2 = {f["name"]: f for f in scan2["files"]}
                app.run("edit", {
                    "generation": scan2["generation"],
                    "kind": "assign",
                    "files": [by_name2["misc_memo.txt"]["id"]],
                    "target": "",
                })
                scan3 = app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})
                by_name3 = {f["name"]: f for f in scan3["files"]}
                app.run("edit", {
                    "generation": scan3["generation"],
                    "kind": "cannot",
                    "files": [by_name3["alpha_01.txt"]["id"], by_name3["alpha_02.txt"]["id"]],
                })
                app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})

                # Inspect rules while scan is loaded.
                listed = app.run("listRules", {})
                self.assertEqual(len(listed["placements"]), 4)
                self.assertEqual(len(listed["relations"]), 1)
                self.assertIn("수동 묶음", {g["title"] for g in listed["groupNames"]})
                self.assertEqual(listed["relations"][0]["kind"], "cannot")
                self.assertTrue(listed["relations"][0]["active"])
                placement_names = {row["name"]: row for row in listed["placements"]}
                self.assertEqual(placement_names["beta_report_01.txt"]["groupTitle"], "수동 묶음")
                self.assertIsNone(placement_names["misc_memo.txt"]["gid"])
                self.assertTrue(placement_names["beta_report_01.txt"]["active"])

                # A fresh Desktop with no active scan still shows human-readable labels.
                cold_app = Desktop()
                cold_listed = cold_app.run("listRules", {})
                self.assertEqual(
                    {row["name"] for row in cold_listed["placements"]},
                    {"beta_report_01.txt", "beta_report_02.txt", "beta_report_03.txt", "misc_memo.txt"},
                )
                self.assertTrue(all(not row["active"] for row in cold_listed["placements"]))

                # Selective deletion: relation (works even when a/b are reversed), invalidates pending plan.
                app.plan = ("dummy-token", "organize", [], "")
                rel = listed["relations"][0]
                del_rel = app.run("deleteRule", {"kind": "relation", "a": rel["b"], "b": rel["a"]})
                self.assertTrue(del_rel["deleted"])
                self.assertIsNone(app.plan)
                self.assertEqual(del_rel["rules"]["relations"], [])

                # Deleting same relation again is a safe no-op.
                rev_before = feedback.load([]).revision
                del_again = app.run("deleteRule", {"kind": "relation", "a": rel["a"], "b": rel["b"]})
                self.assertFalse(del_again["deleted"])
                self.assertEqual(feedback.load([]).revision, rev_before)

                # Deleting a manual group removes both the group name and its member placements.
                manual_group = next(g for g in del_rel["rules"]["groupNames"] if g["title"] == "수동 묶음")
                self.assertEqual(manual_group["memberCount"], 3)
                del_group = app.run("deleteRule", {"kind": "group", "gid": manual_group["gid"]})
                self.assertTrue(del_group["deleted"])
                self.assertEqual({r["name"] for r in del_group["rules"]["placements"]}, {"misc_memo.txt"})

                # Clear remaining rules and verify downloads metadata is preserved.
                cleared = app.run("clearRules", {})
                self.assertGreaterEqual(cleared["cleared"], 1)
                self.assertEqual(cleared["rules"]["total"], 0)

                # Rescan works cleanly and download metadata survived clearRules.
                scan4 = app.run("scan", {"roots": [str(root)], "deep": False, "covers": False, "groupBy": "related"})
                restored_file = next(f for f in app.study.files if f.name == "misc_memo.txt")
                self.assertEqual(restored_file.download.domain, "example.edu")
                self.assertEqual(restored_file.download.page_title, "Course Files")
                self.assertEqual(len(scan4["files"]), 7)

    def test_legacy_rules_without_file_labels_render_fallback_and_can_be_deleted(self):
        with TemporaryDirectory() as directory:
            state_dir = Path(directory) / "state"
            with patch.object(storage, "HOME", state_dir):
                with feedback.connection() as db:
                    db.execute("INSERT INTO groups VALUES('g-legacy', '예전 묶음')")
                    db.execute("INSERT INTO placements VALUES('legacy-uid-1234567890abcdef', 'g-legacy')")
                    db.execute("INSERT INTO course_titles VALUES('lms:course-1', '자료구조')")

                rules = feedback.list_rules()
                self.assertEqual(len(rules["placements"]), 1)
                self.assertIn("파일 식별자", rules["placements"][0]["name"])
                self.assertEqual(rules["placements"][0]["groupTitle"], "예전 묶음")
                self.assertEqual(rules["courseTitles"], [{"scope": "lms:course-1", "title": "자료구조"}])

                self.assertTrue(feedback.delete_rule("courseTitle", scope="lms:course-1"))
                self.assertTrue(feedback.delete_rule("placement", uid="legacy-uid-1234567890abcdef"))
                after = feedback.list_rules()
                self.assertEqual(after["placements"], [])
                self.assertEqual(after["courseTitles"], [])
                self.assertEqual(len(after["groupNames"]), 1)

                with self.assertRaises(ValueError):
                    feedback.delete_rule("unknown")
