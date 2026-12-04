"""Synthetic tests for hybrid source_page grouping, bare numbered series, and general year handling."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import engine, similarity
from organizer.files import storage


class HybridSourceAndSeriesTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Downloads"
        self.root.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))

    def write(self, name: str, mtime: float | None = None) -> Path:
        p = self.root / name
        p.write_bytes(name.encode("utf-8"))
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def test_source_page_key_accepts_specific_containers_and_rejects_generic_roots(self):
        self.assertIsNotNone(similarity.source_page_key("https://cloud.example/my?id=folder123"))
        self.assertIsNotNone(similarity.source_page_key("https://notion.example/workspace/page-abc"))
        self.assertIsNone(similarity.source_page_key("https://mail.google.com/"))
        self.assertIsNone(similarity.source_page_key("https://mail.google.com/mail/u/0"))
        self.assertIsNone(similarity.source_page_key("https://chatgpt.com/"))
        self.assertIsNone(similarity.source_page_key("https://drive.google.com/drive/my-drive"))

    def test_hybrid_source_page_boosts_related_topics_without_merging_unrelated_topics(self):
        topic_a = [
            "보안설계_사용자인증.pdf",
            "보안설계_접근통제.pdf",
            "보안설계_키관리.pdf",
        ]
        topic_b = [
            "미로탐색_동부경로.pdf",
            "미로탐색_서부경로.pdf",
            "미로탐색_남부경로.pdf",
        ]
        for name in topic_a + topic_b:
            self.write(name)
        shared_folder_url = "https://cloud.example/my?id=%2Fshared%2Fteam_drive"
        with patch(
            "organizer.analysis.features.zone_transfer",
            return_value={"HostUrl": "https://cloud.example/dl", "ReferrerUrl": shared_folder_url},
        ):
            study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=False)
        grouped = {frozenset(f.name for f in g.members) for g in study.groups}
        self.assertEqual(grouped, {frozenset(topic_a), frozenset(topic_b)})

    def test_nameless_attachments_from_same_specific_page_group_together(self):
        names = ["첨부 (1).pdf", "첨부 (2).pdf", "첨부 (3).pdf"]
        for n in names:
            self.write(n)
        page = "https://board.example/posts/9876"
        with patch(
            "organizer.analysis.features.zone_transfer",
            return_value={"HostUrl": "https://board.example/file", "ReferrerUrl": page},
        ):
            study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=False)
        self.assertEqual(len(study.groups), 1)
        self.assertEqual({f.name for f in study.groups[0].members}, set(names))

    def test_bare_numbered_series_groups_with_source_page(self):
        names = [
            "01_소프트웨어_개요.pdf",
            "02_데이터_구조.pdf",
            "03_시스템_설계.pdf",
            "04_보안_정책.pdf",
        ]
        for n in names:
            self.write(n)
        page = "https://docs.example/folder/guide-series"
        with patch(
            "organizer.analysis.features.zone_transfer",
            return_value={"HostUrl": "https://docs.example/dl", "ReferrerUrl": page},
        ):
            study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=False)
        self.assertEqual(len(study.groups), 1)
        self.assertEqual({f.name for f in study.groups[0].members}, set(names))

    def test_korean_chapter_and_role_number_and_particle_normalization(self):
        names = [
            "아키텍처_챕터1_과제1.pdf",
            "아키텍처_챕터2_과제2.pdf",
            "아키텍처의_챕터3_과제3.pdf",
        ]
        for n in names:
            self.write(n)
        study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=False)
        self.assertEqual(len(study.groups), 1)
        self.assertEqual({f.name for f in study.groups[0].members}, set(names))


if __name__ == "__main__":
    unittest.main()
