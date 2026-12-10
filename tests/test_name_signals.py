"""Lecture series, week/period notes, versions, app-stamped names and spaced task names."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from organizer.analysis import engine
from organizer.files import storage


def grouped(names, day_apart=True):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "Downloads"
        root.mkdir()
        with patch.object(storage, "HOME", Path(tmp) / "State"):
            for k, name in enumerate(names):
                (root / name).write_bytes(f"{name}{k}".encode() * 30)
                stamp = 1764745500 + (86400 if day_apart else 30) * k
                os.utime(root / name, (stamp, stamp))
            study = engine.analyze(root, deep=False)
    return {frozenset(f.name for f in g.members): g.title for g in study.groups if g.title_kind != "duplicate"}


class NameSignalTests(unittest.TestCase):
    def test_framed_lecture_series_with_a_skipped_episode(self):
        names = ["[Lec01] Introduction.pdf", "[Lec02] Fundamental Concept for SysSec.pdf", "[Lec03] Attack on Hardware.pdf",
                 "[Lec05] Security in the SW Lifecycle.pdf", "[Lec06] Control Flow Integrity.pdf"]
        self.assertEqual(grouped(names), {frozenset(names): "회차별 자료 (1–6회차)"})

    def test_two_courses_with_the_same_episode_numbers_stay_apart(self):
        names = ["[Lec01] Intro.pdf", "[Lec02] Memory.pdf", "[Lec03] Paging.pdf",
                 "[Lec01] Overview.pdf", "[Lec02] Sorting.pdf", "[Lec03] Graphs.pdf"]
        self.assertEqual(grouped(names), {})

    def test_week_and_period_notes(self):
        names = ["1주 1차시내용.pdf", "1주 2차시내용.pdf", "2주 1차시내용.pdf", "2주 2차시내용.pdf"]
        self.assertEqual(grouped(names), {frozenset(names): "주차별 강의 자료 (1–2주)"})

    def test_versions_of_one_document(self):
        names = ["중간발표자료.pptx", "중간발표자료 (1).pptx", "중간발표자료 (2).pptx"]
        self.assertEqual(grouped(names), {frozenset(names): "중간발표자료"})

    def test_placeholder_versions_stay(self):
        self.assertEqual(grouped(["무제.hwp", "무제 (1).hwp", "무제 (2).hwp", "image.png", "image (1).png", "image (2).png"]), {})

    def test_kakaotalk_saves_group_by_burst_not_by_app_name(self):
        burst = ["KakaoTalk_20261101_101010123.jpg", "KakaoTalk_20261101_101030456.jpg", "KakaoTalk_20261101_101100789.jpg"]
        self.assertEqual(grouped(burst + ["KakaoTalk_20261120_090000111.jpg"]),
                         {frozenset(burst): "카카오톡 2026-11-01 10시 10분"})

    def test_spaced_task_and_compound_names(self):
        internship = ["인턴십 지원서.pdf", "인턴십 자기소개서.docx", "인턴십 포트폴리오.pdf"]
        self.assertEqual(grouped(internship), {frozenset(internship): "인턴십"})
        security = ["시스템 보안 요약.pdf", "시스템 보안 기말.pdf", "시스템보안 과제.pdf"]
        programming = ["시스템 프로그래밍 과제1.pdf", "시스템 프로그래밍 과제2.pdf", "시스템 프로그래밍 정리.pdf"]
        found = grouped(security + programming)
        self.assertEqual(set(found), {frozenset(security), frozenset(programming)})

    def test_everyday_words_do_not_name_a_task(self):
        self.assertEqual(grouped(["회사 소개서.pdf", "회사 지도.png", "회사 연봉표.xlsx",
                                  "엄마 생일.jpg", "엄마 선물.png", "엄마 주소.txt"]), {})


    def test_document_kind_words_do_not_name_a_task(self):
        """Review finding: "프로젝트 보고서" and "프로젝트 회의록" share only a kind of document."""
        self.assertEqual(grouped(["프로젝트 보고서.pdf", "프로젝트 회의록.docx", "프로젝트 일정표.xlsx",
                                  "과제 제출.pdf", "과제 안내.hwp", "과제 양식.docx",
                                  "기말 보고서.pdf", "기말 발표.pptx", "기말 정리.pdf",
                                  "팀 회의.docx", "팀 명단.xlsx", "팀 규칙.pdf"]), {})

    def test_a_real_task_name_before_a_kind_word_still_joins(self):
        names = ["캡스톤 프로젝트 보고서.pdf", "캡스톤 프로젝트 회의록.docx", "캡스톤 발표.pptx"]
        self.assertEqual(set(grouped(names)), {frozenset(names)})

if __name__ == "__main__":
    unittest.main()
