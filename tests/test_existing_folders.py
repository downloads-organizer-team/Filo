"""Synthetic tests for existing-folder reuse recognition improvements."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import engine
from organizer.files import storage


class ExistingFolderRecognitionTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Inbox"
        self.root.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))

    def create(self, *names):
        for name in names:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(name, encoding="utf-8")

    def analyze_reuse(self):
        return engine.analyze(self.root, False, False, roots=[self.root], min_confidence=0.7, folder_mode="reuse")

    def test_single_word_specific_folder_matches_filename_token(self):
        self.create(
            "이력서/기존.pdf",
            "이력서_홍길동_2026.pdf",
            "기타_메모_가나다.txt",
            "주간_일정표_초안.xlsx",
            "가을_풍경_사진.jpg",
        )
        study = self.analyze_reuse()
        matched = [f for f in study.files if f.name == "이력서_홍길동_2026.pdf"][0]
        self.assertIsNotNone(matched.group)
        self.assertEqual(matched.group.destination, self.root / "이력서")

    def test_dated_folder_accepts_undated_file_with_sample_or_label(self):
        self.create(
            "2026 캡스톤/캡스톤_회의록.pdf",
            "캡스톤_기획안.pdf",
            "알파_도면.png",
            "베타_일정.txt",
            "감마_예산.xlsx",
        )
        study = self.analyze_reuse()
        matched = [f for f in study.files if f.name == "캡스톤_기획안.pdf"][0]
        self.assertIsNotNone(matched.group)
        self.assertEqual(matched.group.destination, self.root / "2026 캡스톤")

    def test_group_routes_to_existing_folder_with_two_thirds_majority(self):
        self.create(
            "별빛정원/이전.txt",
            "별빛정원_견적.xlsx",
            "별빛정원_시안.png",
            "별빛정원_일정.pdf",
            "산책_메모.txt",
            "도자기_목록.csv",
            "자전거_정비.pdf",
            "오븐_레시피.docx",
        )
        # Replace one group member's match with a non-voting member by using a 3-file project
        # where 2 files carry the folder name and the 3rd shares the project's unique tag.
        (self.root / "별빛정원_일정.pdf").unlink()
        self.create(
            "별빛정원/별빛정원_이전.pdf",
            "별빛정원_견적_RQ90123.xlsx",
            "별빛정원_시안_RQ90123.png",
            "첨부_RQ90123.pdf",
        )
        # Clean up earlier non-RQ files so the 3 RQ90123 files form one 3-member group.
        (self.root / "별빛정원_견적.xlsx").unlink()
        (self.root / "별빛정원_시안.png").unlink()
        study = self.analyze_reuse()
        rq_files = {f.name: f for f in study.files if "RQ90123" in f.name}
        groups = {f.group for f in rq_files.values()}
        self.assertEqual(len(groups), 1)
        group = next(iter(groups))
        self.assertIsNotNone(group)
        self.assertEqual(group.destination, self.root / "별빛정원")

    def test_generic_folder_name_does_not_capture_files(self):
        self.create(
            "자료/기존.pdf",
            "자료_정리.pdf",
            "알파_메모.txt",
            "베타_일정.xlsx",
            "감마_도면.png",
        )
        study = self.analyze_reuse()
        target = [f for f in study.files if f.name == "자료_정리.pdf"][0]
        self.assertIsNone(target.group)

    def test_two_equally_matching_folders_do_not_assign(self):
        self.create(
            "이력서/a.txt",
            "이력서 보관/b.txt",
            "이력서_김철수.pdf",
            "알파_메모.txt",
            "베타_일정.xlsx",
            "감마_도면.png",
        )
        # Make two equally named folders across two roots so both have identical score.
        extra = self.root.parent / "Extra"
        extra.mkdir()
        (extra / "이력서").mkdir()
        (extra / "이력서" / "c.txt").write_text("c", encoding="utf-8")
        (self.root / "이력서 보관" / "b.txt").unlink()
        (self.root / "이력서 보관").rmdir()
        study = engine.analyze(
            self.root, False, False, roots=[self.root, extra], min_confidence=0.7, folder_mode="reuse"
        )
        target = [f for f in study.files if f.name == "이력서_김철수.pdf"][0]
        self.assertIsNone(target.group)

    def test_conflicting_year_stays_rejected(self):
        self.create(
            "2025 캡스톤/캡스톤_회의록.pdf",
            "2026 캡스톤_기획안.pdf",
            "알파_메모.txt",
            "베타_일정.xlsx",
            "감마_도면.png",
        )
        study = self.analyze_reuse()
        target = [f for f in study.files if f.name == "2026 캡스톤_기획안.pdf"][0]
        self.assertIsNone(target.group)

    def test_generic_english_folder_does_not_capture_unrelated_topic(self):
        self.create(
            "presentation/old.pptx",
            "robotics_kickoff_presentation.pptx",
            "robotics_kickoff_presentation.html",
            "robotics_notes.md",
            "알파_메모.txt",
            "베타_일정.xlsx",
            "감마_도면.png",
        )
        study = self.analyze_reuse()
        for f in study.files:
            if f.name.startswith("robotics_"):
                self.assertNotEqual(f.group.destination if f.group else None, self.root / "presentation")

    def test_subscoped_folder_does_not_capture_general_group(self):
        self.create(
            "아틀라스 민수/아틀라스_초안_민수.pdf",
            "아틀라스 민수/아틀라스_계획_민수.pdf",
            "아틀라스_예산.xlsx",
            "아틀라스_도면.png",
            "아틀라스_일정.pdf",
            "기타_메모.txt",
            "기타_기록.md",
        )
        study = self.analyze_reuse()
        atlas = [f for f in study.files if f.name.startswith("아틀라스_")]
        for f in atlas:
            self.assertNotEqual(f.group.destination if f.group else None, self.root / "아틀라스 민수")

    def test_unrelated_multi_topic_folder_does_not_capture_single_sample_match(self):
        self.create(
            "__pycache__/helper_cli.pyc",
            "__pycache__/alpha_mod.pyc",
            "__pycache__/beta_mod.pyc",
            "__pycache__/gamma_mod.pyc",
            "__pycache__/delta_mod.pyc",
            "__pycache__/epsilon_mod.pyc",
            "helper_cli.py",
        )
        study = self.analyze_reuse()
        py_file = next(f for f in study.files if f.name == "helper_cli.py")
        self.assertIsNone(py_file.group)


if __name__ == "__main__":
    unittest.main()
