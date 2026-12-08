"""Tests for settings v2 migration, universal URL structure, time sessions, companion absorption, and profiles."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import engine
from organizer.analysis.url_origin import UrlIndex, parse_url_origin
from organizer.files import feedback, storage
from organizer.models import DownloadContext, File


class SessionAndUrlStructureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.root = Path(self.tmp.name) / "downloads_test"
        self.root.mkdir()
        self.p1 = patch.object(storage, "HOME", self.home)
        self.p1.start()

    def tearDown(self):
        self.p1.stop()
        self.tmp.cleanup()

    def _touch(self, name: str, ts: float, content: bytes | None = None) -> Path:
        p = self.root / name
        p.write_bytes(content if content is not None else (name + str(ts)).encode())
        os.utime(p, (ts, ts))
        return p

    def test_v1_settings_migrates_universal_to_off_and_v2_persists(self):
        (self.home / "download-settings.json").write_text(
            json.dumps({"roots": [str(self.root)], "folderMode": "reuse", "universal": True}),
            encoding="utf-8",
        )
        # Legacy v1 file without settingsVersion must not stay stuck ON.
        self.assertFalse(storage.universal_option())
        # Explicit user opt-in writes settingsVersion=2 and persists.
        storage.remember_options(False, True, False, [str(self.root)], 0.7, "reuse", "related", True, "trash", True)
        saved = json.loads((self.home / "download-settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["settingsVersion"], storage.SETTINGS_VERSION)
        self.assertTrue(storage.universal_option())

    def test_extension_only_mode_runs_without_task_or_tier4(self):
        for name in ("01_alpha.pdf", "02_beta.pdf", "03_gamma.pdf", "note1.txt", "note2.txt", "note3.txt"):
            (self.root / name).write_bytes(name.encode())
        s = engine.analyze(self.root, deep=False, group_by="extension", universal=True)
        self.assertEqual({g.title for g in s.groups}, {"PDF", "TXT"})
        self.assertTrue(all(g.title_kind == "extension" for g in s.groups))

    def test_bare_numbered_series_splits_time_sessions_avoiding_old_slot_collision(self):
        base = 1761900000.0
        # Old files from 46 days and 13 days earlier with colliding 03_ / 04_ slots
        self._touch("03_old_topic.pdf", base - 46 * 86400)
        self._touch("04_old_topic.pdf", base - 13 * 86400)
        # Current 2h45m study session: 01_..06_
        session_files = [
            ("01_software_dev(1).pdf", base + 0),
            ("02_data_usage(1).pdf", base + 40),
            ("03_system_arch(1).pdf", base + 150),
            ("04_security_basics(1).pdf", base + 4500),
            ("05_business_ethics(1).pdf", base + 7300),
            ("06_tech_comm(1).pdf", base + 9800),
        ]
        for name, ts in session_files:
            self._touch(name, ts)
        # All share the exact same bulk cloud backup URL
        s0 = engine.analyze(self.root, deep=False, min_confidence=0.7)
        backup_url = "https://cloud.example.org/my?id=/personal/user/Documents/backup_2026&viewid=abc123"
        for f in s0.files:
            feedback.record_download(f.uid, DownloadContext(backup_url, "cloud.example.org", source_page=backup_url))
        s = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s.files}
        grp = by_name["01_software_dev(1).pdf"].group
        self.assertIsNotNone(grp)
        members = {f.name for f in grp.members}
        self.assertEqual(members, {name for name, _ in session_files})
        self.assertIsNone(by_name["03_old_topic.pdf"].group)
        self.assertIsNone(by_name["04_old_topic.pdf"].group)

    def test_series_absorbs_mid_burst_companions_into_one_folder(self):
        base = 1762600000.0
        # Background older files so folder spans > 1 hour
        self._touch("random_old_invoice.pdf", base - 7 * 86400)
        self._touch("random_old_notes.txt", base - 3 * 86400)
        series_names = [
            "W01_intro_unity.pdf", "W01_intro_unity.zip",
            "W02_spatial_ui.pdf", "W02_spatial_ui.zip",
            "W03_input_raycast.pdf", "W03_input_raycast.zip",
            "W04_physics_interaction.pdf", "W04_physics_interaction.zip",
        ]
        for idx, name in enumerate(series_names):
            self._touch(name, base + idx * 10)
        companions = [
            ("XR_case_study.pdf", base + 25),
            ("Fonts.unitypackage", base + 55),
            ("resources.zip", base + 65),
        ]
        for name, ts in companions:
            self._touch(name, ts)
        self._touch("KakaoTalk_20261111_200956114.jpg", base + 30)
        s = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s.files}
        grp = by_name["W01_intro_unity.pdf"].group
        self.assertIsNotNone(grp)
        members = {f.name for f in grp.members}
        for name in series_names + [c[0] for c in companions]:
            self.assertIn(name, members)
        self.assertIsNone(by_name["KakaoTalk_20261111_200956114.jpg"].group)
        self.assertNotIn("random_old_invoice.pdf", members)

    def test_cross_site_web_surfing_burst_does_not_group(self):
        base = 1762700000.0
        self._touch("old_anchor.txt", base - 5 * 86400)
        names = ["alpha_recipe.pdf", "beta_manual.zip", "gamma_chart.png"]
        hosts = ["cooking.example.org", "hardware.example.net", "finance.example.com"]
        for idx, name in enumerate(names):
            self._touch(name, base + idx * 20)
        s0 = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s0.files}
        for name, host in zip(names, hosts):
            url = f"https://{host}/downloads/{name}"
            feedback.record_download(by_name[name].uid, DownloadContext(url, host, source_page=f"https://{host}/page/1"))
        s = engine.analyze(self.root, deep=False, min_confidence=0.7)
        for name in names:
            f = next(x for x in s.files if x.name == name)
            self.assertIsNone(f.group)

    def test_url_hierarchy_and_bulk_df_dampening(self):
        # Project A subpaths share deep prefix vs Project B on same host
        f1 = File(path=self.root / "a.pdf", rel="a.pdf", size=10, created=1, modified=1, mtime_ns=1, uid="1", offline=False, index=0,
                  download=DownloadContext(domain="code.example.org", source_page="https://code.example.org/org/projA/releases/v1"))
        f2 = File(path=self.root / "b.pdf", rel="b.pdf", size=10, created=1, modified=1, mtime_ns=1, uid="2", offline=False, index=1,
                  download=DownloadContext(domain="code.example.org", source_page="https://code.example.org/org/projA/releases/v2"))
        f3 = File(path=self.root / "c.pdf", rel="c.pdf", size=10, created=1, modified=1, mtime_ns=1, uid="3", offline=False, index=2,
                  download=DownloadContext(domain="code.example.org", source_page="https://code.example.org/org/projB/docs/intro"))
        idx = UrlIndex([f1, f2, f3])
        sim_ab, hc_ab, pc_ab = idx.relation(0, 1)
        sim_ac, hc_ac, pc_ac = idx.relation(0, 2)
        self.assertGreater(sim_ab, 0.45)
        self.assertFalse(hc_ab or pc_ab)
        self.assertLess(sim_ac, sim_ab)

        # Noise query params (viewid, utm_source) ignored; path query param promoted
        o1 = parse_url_origin("https://drive.example.org/my?id=/team/alpha/docs&viewid=111&utm_source=mail")
        o2 = parse_url_origin("https://drive.example.org/my?id=/team/alpha/docs&viewid=999")
        self.assertEqual(o1.exact_key, o2.exact_key)
        self.assertIn("alpha", o1.path_segments)

    def test_profile_monotonicity_and_min_three_fixed(self):
        base = 1762800000.0
        self._touch("old_file.txt", base - 10 * 86400)
        # 2-file pair should NEVER form a new folder even in broad (0.5)
        self._touch("solopair_draft.docx", base + 1000)
        self._touch("solopair_final.pdf", base + 1010)
        # 3-file same-host focused session (different filenames)
        session = ["spec_overview.pdf", "budget_table.xlsx", "mockup_layout.png"]
        for i, name in enumerate(session):
            self._touch(name, base + 5000 + i * 30)
        s0 = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s0.files}
        for name in session:
            feedback.record_download(
                by_name[name].uid,
                DownloadContext(f"https://portal.example.org/proj/42/{name}", "portal.example.org",
                                source_page="https://portal.example.org/proj/42"),
            )
        counts = []
        for mc in (0.9, 0.7, 0.5):
            s = engine.analyze(self.root, deep=False, min_confidence=mc)
            placed = sum(1 for f in s.files if f.group is not None)
            counts.append(placed)
            # Never create a 2-file folder
            for g in s.groups:
                self.assertGreaterEqual(len(g.members), 3)
        self.assertLessEqual(counts[0], counts[1])
        self.assertLessEqual(counts[1], counts[2])
        self.assertGreaterEqual(counts[1], 3)

    def test_sibling_project_clusters_merge_into_one_folder(self):
        base = 1762900000.0
        # Background unrelated files so NovaCore is a rare project token (<= 5% DF, as in a real Downloads folder)
        for idx in range(210):
            self._touch(f"misc_item_{idx}_unrelated.txt", base - (idx + 5) * 86400)
        # Spread across different days so timestamp sessions do not fire; purely filename-driven.
        files = [
            "team1_NovaCore_proposal_script.txt",
            "team1_NovaCore_proposal_deck.pdf",
            "team1_NovaCore_proposal_deck.pptx",
            "team1_NovaCore_final_deck.pptx",
            "NovaCore_midterm.pdf",
            "NovaCore.pdf",
            "NovaCore_Architecture.pptx",
            "NovaCore_Architecture (1).pptx",
            "NovaCore_project_plan.docx",
            "NovaCore_project_plan.txt",
            "team1_NovaCore_demo_video.mp4",
        ]
        for idx, name in enumerate(files):
            self._touch(name, base + idx * 86400)
        s = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s.files}
        grp = by_name["NovaCore.pdf"].group
        self.assertIsNotNone(grp)
        members = {f.name for f in grp.members}
        # All key facets (proposal, final, architecture, project_plan) merge into ONE unified folder
        for key in ("team1_NovaCore_proposal_deck.pdf", "NovaCore_Architecture.pptx",
                    "NovaCore_project_plan.docx", "team1_NovaCore_final_deck.pptx"):
            self.assertIn(key, members)
        novacore_groups = [g for g in s.groups if any("NovaCore" in m.name for m in g.members)]
        self.assertEqual(len(novacore_groups), 1)

    def test_task_conflict_not_triggered_when_prefix_shared_and_ghost_two_file_no_veto(self):
        base = 1763000000.0
        for idx in range(70):
            self._touch(f"other_doc_{idx}_noise.txt", base - (idx + 5) * 86400)
        files = [
            "RDS_ToolMatrix_clean.xlsx",
            "RDS_ToolMatrix_revised.xlsx",
            "RDS_ToolMatrix_survey.xlsx",
            "ToolMatrix (1).xlsx",
            "ToolMatrix (2).xlsx",
            "ToolMatrix final.xlsx",
            "ToolMatrix.xlsx",
            "ToolMatrix_AWS_layer.xlsx",
            "ToolMatrix_criteria.xlsx",
        ]
        for idx, name in enumerate(files):
            self._touch(name, base + idx * 86400)
        s = engine.analyze(self.root, deep=False, min_confidence=0.7)
        by_name = {f.name: f for f in s.files}
        grp = by_name["ToolMatrix.xlsx"].group
        self.assertIsNotNone(grp)
        self.assertEqual({f.name for f in grp.members}, set(files))

    def test_cover_page_repeated_header_groups_multitopic_chapters(self):
        base = 1763100000.0
        lang_docs = [
            "chap.1 intro_syntax.pdf",
            "chap.2 control_flow.pdf",
            "chap.3 loops_exceptions.pdf",
            "chap.4 classes_objects.pdf",
        ]
        kernel_docs = [
            "chap.1 kernel_boot.pdf",
            "chap.3 process_mgmt.pdf",
            "chap.5 cpu_scheduling.pdf",
        ]
        for idx, name in enumerate(lang_docs + kernel_docs):
            self._touch(name, base + idx * 86400)

        def fake_pdf(path, *, cover_only=False):
            if path.name in lang_docs:
                return f"LangGuide\nChapter {path.name}\nAuthor"
            return f"KernelGuide\nChapter {path.name}\nAuthor"

        # With deep=False, cover header reader is NOT invoked.
        with patch("organizer.analysis.readers.pdf", side_effect=fake_pdf) as m_pdf:
            s_off = engine.analyze(self.root, deep=False, min_confidence=0.7)
            m_pdf.assert_not_called()
            self.assertEqual(len(s_off.groups), 0)

        # With deep=True, unclassified numbered docs cleanly split by Page-1 repeated header.
        with patch("organizer.analysis.readers.pdf", side_effect=fake_pdf):
            s_on = engine.analyze(self.root, deep=True, min_confidence=0.7)
        by_title = {g.title: {f.name for f in g.members} for g in s_on.groups}
        self.assertEqual(by_title.get("LangGuide"), set(lang_docs))
        self.assertEqual(by_title.get("KernelGuide"), set(kernel_docs))


if __name__ == "__main__":
    unittest.main()
