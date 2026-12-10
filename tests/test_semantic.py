"""On-device meaning similarity: topic extraction, pair threshold and engine use."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from organizer.analysis import semantic
from organizer.desktop_service import Desktop
from organizer.files import storage

try:
    import numpy as np
except ImportError:  # The feature is optional.
    np = None


def topic(name):
    return semantic.topic_text(SimpleNamespace(path=Path(name)))


def analyze(names, use_ai, titles=False):
    with TemporaryDirectory(prefix="organizer-semantic-") as tmp:
        base = Path(tmp)
        root = base / "Downloads"
        root.mkdir()
        for name in names:
            (root / name).write_bytes(name.encode())
        with patch.object(storage, "HOME", base / "State"), \
                patch.object(storage, "downloads_folder", return_value=root):
            app = Desktop()
            app.scan(dict(roots=[str(root)], folderMode="new", minConfidence=.7, deep=False, covers=False,
                          semantic=use_ai))
    if titles:
        return {frozenset(f.name for f in g.members): g.title for g in app.study.groups}
    return {frozenset(f.name for f in g.members) for g in app.study.groups}


class TopicTests(unittest.TestCase):
    def test_roles_numbers_and_versions_are_removed(self):
        self.assertEqual(topic("캡스톤디자인_중간발표.pptx"), "캡스톤디자인")
        self.assertEqual(topic("머신러닝_중간고사_정리.pdf"), "머신러닝")
        self.assertEqual(topic("자료구조 HW2.pdf"), "자료구조")
        self.assertEqual(topic("network_security_lab1.pcap"), "network security")
        self.assertEqual(topic("report_final_v2.pdf"), "")


@unittest.skipIf(np is None, "numpy가 없으면 AI 기능은 꺼집니다")
class StrongPairTests(unittest.TestCase):
    def test_only_pairs_at_or_above_threshold(self):
        a = np.array([1.0, 0.0], dtype=np.float32)
        b = np.array([0.8, 0.6], dtype=np.float32)   # cosine 0.8 with a
        c = np.array([0.0, 1.0], dtype=np.float32)   # cosine 0.0 with a
        pairs = semantic.strong_pairs([a, None, b, c])
        self.assertEqual(set(pairs), {(2, 0)})  # b·c is 0.6, below the threshold
        self.assertAlmostEqual(pairs[2, 0], 0.8, places=5)


@unittest.skipUnless(semantic.status()[0], "AI 모델이 설치되지 않음")
class ModelTests(unittest.TestCase):
    def test_translations_join_only_with_ai(self):
        names = ["캡스톤디자인_중간발표.pptx", "capstone_demo.mp4", "capstone_final_report.docx"]
        # Without AI the Korean file has nothing in common with the English ones; with AI it joins.
        self.assertFalse(any(names[0] in group for group in analyze(names, False)))
        self.assertEqual(analyze(names, True), {frozenset(names)})

    def test_group_is_named_by_a_member_topic_preferring_korean(self):
        names = ["캡스톤디자인_중간발표.pptx", "capstone_demo.mp4", "capstone_final_report.docx"]
        self.assertEqual(analyze(names, True, titles=True), {frozenset(names): "캡스톤디자인"})

    def test_shared_word_names_are_left_alone(self):
        names = ["암호학 숙제 RSA.pdf", "cryptography_hw_rsa_solution.py", "RSA 공격 정리.md"]
        self.assertEqual(analyze(names, True, titles=True), {frozenset(names): "RSA"})

    def test_same_role_in_different_courses_stays_apart(self):
        names = ["자료구조 HW2.pdf", "웹프로그래밍 과제2.zip", "운영체제_HW2.pdf", "data_structures_hw2.zip"]
        self.assertEqual(analyze(names, True), set())

    def test_shared_word_pairs_are_left_to_the_spelling_engine(self):
        texts = ["시스템 보안", "네트워크 보안", "캡스톤디자인", "capstone"]
        pairs = semantic.strong_pairs(list(semantic.Embedder.get()(texts)), texts)
        self.assertNotIn((1, 0), pairs)  # only "보안" in common: different courses
        self.assertIn((3, 2), pairs)     # no shared word: a translation

    def test_everyday_names_stay_apart(self):
        names = ["엄마 생일 케이크.jpg", "학교 시간표.xlsx", "고양이 사진.jpg", "강아지 사진.jpg", "회사 지도.png"]
        self.assertEqual(analyze(names, True), set())


if __name__ == "__main__":
    unittest.main()
