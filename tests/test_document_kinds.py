"""Conservative document-kind hints should never change the organizer's move plan."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from organizer.analysis import engine
from organizer.analysis.document_kinds import annotate_unclassified, classify
from organizer.desktop_service import Desktop
from organizer.files import storage


class DocumentKindTests(TestCase):
    def test_first_page_evidence_and_derivative_take_priority(self):
        cover = ("Research Article\nAuthors: A. Kim, B. Lee\n"
                 "Abstract: We examine the evidence.\n"
                 "Journal of Digital Forensics\nDOI: 10.1234/paper.123")
        self.assertEqual(classify("opaque-download.pdf", cover)[0], "논문 원본")
        self.assertEqual(classify("논문_국문번역.pdf", cover)[0], "논문 관련 자료")
        self.assertEqual(classify("opaque-download.pdf", "국문 번역\n" + cover)[0], "논문 관련 자료")
        self.assertEqual(classify("lecture.pdf", "Abstract: Text. University."), ("", ""))

    def test_certificate_requires_exact_document_name(self):
        self.assertEqual(classify("재학증명서.pdf")[0], "증명서")
        self.assertEqual(classify("성적 증명서.hwp")[0], "증명서")
        self.assertEqual(classify("소득금액증명.pdf")[0], "증명서")
        self.assertEqual(classify("주민등록등본.pdf")[0], "증명서")
        self.assertEqual(classify("재학증명서_발급안내.pdf"), ("", ""))
        self.assertEqual(classify("증명서_신청서.pdf"), ("", ""))

    def test_unnamed_certificate_uses_cover_without_retaining_personal_values(self):
        korean = ("재학증명서\n성명: 홍길동\n학번: 20260001\n"
                  "위 사실을 증명합니다.\n2026년 12월 1일\n가나다대학교 총장")
        english = ("Certificate of Employment\nThis is to certify that Jane Doe is employed.\n"
                   "Issued by Example Corporation\nDate of Issue: 2026-12-01")
        for cover in (korean, english):
            kind, reason = classify("download.pdf", cover)
            self.assertEqual(kind, "증명서")
            self.assertNotIn("홍길동", reason)
            self.assertNotIn("20260001", reason)
            self.assertNotIn("Jane Doe", reason)
        self.assertEqual(classify("download.pdf", "증명서 신청서\n발급기관\n발급일자"), ("", ""))
        self.assertEqual(classify("download.pdf", "재학증명서\n위 사실을 증명합니다"), ("", ""))

    def test_only_unclassified_pdfs_are_read_and_hints_do_not_move(self):
        root = Path("C:/example")
        pdf = SimpleNamespace(path=root / "paper.pdf", name="paper.pdf", ext="pdf",
                              group=None, hold_reason="", duplicate_of=None,
                              document_kind="", document_kind_reason="")
        grouped = SimpleNamespace(path=root / "grouped.pdf", name="grouped.pdf", ext="pdf",
                                  group=object(), hold_reason="", hold_kind="evidence",
                                  document_kind="", document_kind_reason="")
        held = SimpleNamespace(path=root / "duplicate.pdf", name="duplicate.pdf", ext="pdf",
                               group=None, hold_reason="duplicate", hold_kind="duplicate",
                               document_kind="", document_kind_reason="")
        certificate = SimpleNamespace(path=root / "재학증명서.pdf", name="재학증명서.pdf", ext="pdf",
                                      group=None, hold_reason="", duplicate_of=None,
                                      document_kind="", document_kind_reason="")
        study = SimpleNamespace(files=[pdf, grouped, held, certificate], deep=True)
        cover = "Research Article Authors: Kim Abstract: A study. Journal of Security."
        with patch("organizer.analysis.document_kinds.readers.read", return_value=(cover, "일부 판독")) as read:
            annotate_unclassified(study)
        read.assert_called_once()
        self.assertIs(read.call_args.args[0], pdf)
        self.assertEqual(pdf.document_kind, "논문 원본")
        self.assertIsNone(pdf.group)
        self.assertEqual(grouped.document_kind, "")
        self.assertEqual(held.document_kind, "")
        self.assertEqual(certificate.document_kind, "증명서")

    def test_single_certificate_does_not_create_folder(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            original = root / "재학증명서.pdf"
            original.write_bytes(b"certificate placeholder")
            with patch.object(storage, "HOME", Path(directory) / "state"):
                study = engine.analyze(root, deep=False)
            self.assertEqual(len(study.groups), 0)
            self.assertEqual(study.files[0].document_kind, "증명서")
            self.assertEqual(study.files[0].state, "미분류")
            self.assertTrue(original.is_file())

    def test_desktop_scan_shows_content_hint_without_moving_file(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            original = root / "download.pdf"
            original.write_bytes(b"sample file; parser is replaced for this integration test")
            cover = "재학증명서\n위 사실을 증명합니다.\n발급일자: 2026-12-01\n가나다대학교 총장"
            with patch.object(storage, "HOME", Path(directory) / "state"):
                app = Desktop()
                with patch("organizer.analysis.document_kinds.readers.read", return_value=(cover, "일부 판독")):
                    result = app.run("scan", {"roots": [str(root)], "deep": True,
                                              "covers": False, "groupBy": "related"})
                row = result["files"][0]
                detail = app.run("detail", {"generation": result["generation"], "id": row["id"]})
            self.assertEqual(row["documentKind"], "증명서")
            self.assertIn("첫 페이지", detail["documentKindReason"])
            self.assertIsNone(row["group"])
            self.assertEqual(result["layout"], [])
            self.assertTrue(original.is_file())
