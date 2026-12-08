"""Conservative document-kind hints should never change the organizer's move plan."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from organizer.analysis import engine
from organizer.analysis import readers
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
        for name in ("재학증명서_제출_안내.pdf", "certificate-application-guide.pdf",
                     "회의 transcript.txt"):
            self.assertEqual(classify(name), ("", ""), name)
        self.assertEqual(classify("academic transcript.pdf")[0], "증명서")
        self.assertEqual(classify("재학증명서 온라인 발급 서비스 이용 안내.pdf"), ("", ""))

    def test_explicit_language_translation_suffix_is_derivative(self):
        cover = ("Urban School Gardens\nAuthors: A. Kim\nAbstract: Research results.\n"
                 "Journal of Education\nDOI: 10.1234/paper.123")
        for suffix in (
            "(English Translation)",
            "(English Translation) (1)",
            "(English Translation)(2)",
            "(English Translation) - Copy",
            "(English Translation) - 복사본 (1)",
            "(Translated Version)",
            "(Korean Translation)",
        ):
            self.assertEqual(classify(f"Urban School Gardens {suffix}.pdf", cover)[0], "논문 관련 자료", suffix)
        self.assertEqual(classify("Neural Machine Translation for Low-Resource Languages.pdf", cover)[0], "논문 원본")
        self.assertEqual(classify("Neural Machine Translation for Low-Resource Languages (1).pdf", cover)[0], "논문 원본")

    def test_bilingual_certificate_title(self):
        evidence = "\n가상대학교 총장\n발급일자: 2026-01-01\n위 사실을 증명합니다."
        for title in ("재학증명서", "재학증명서 (Certificate of Enrollment)",
                      "Certificate of Enrollment (재학증명서)"):
            self.assertEqual(classify("download.pdf", title + evidence)[0], "증명서")

    def test_checklist_item_and_instruction_are_not_issuance_evidence(self):
        checklist = ("Checklist for onboarding\nCertificate of Employment\n"
                     "Verify the date of issue and the name of the university.")
        korean_checklist = ("제출 서류 목록\n재직증명서\n가상대학교 총장\n발급일자: 2026-01-01")
        verified_certificate = (
            "Certificate of Employment\n"
            "Please verify this certificate using the QR code.\n"
            "Issued by Example University\n"
            "Date of Issue: 2026-01-01\n"
            "We hereby certify that the named person is employed."
        )
        self.assertEqual(classify("download.pdf", checklist), ("", ""))
        self.assertEqual(classify("download.pdf", korean_checklist), ("", ""))
        self.assertEqual(classify("download.pdf", "Certificate of Employment\n"
                                  "Verify the date of issue and the name of the university."), ("", ""))
        self.assertEqual(classify("download.pdf", verified_certificate)[0], "증명서")

    def test_translation_in_paper_topic_is_not_a_derivative(self):
        cover = ("Neural Machine Translation for Low-Resource Languages\n"
                 "Authors: A. Kim, B. Lee\nAbstract: We study translation systems.\n"
                 "Journal of Language Research\nDOI: 10.1234/paper.123")
        metaphor_cover = ("The Translation of Culture-Specific Metaphors in Modern Poetry\n"
                          "Authors: A. Kim, B. Lee\nAbstract: We examine metaphor translation in modern poetry.\n"
                          "Journal of Literary Studies\nDOI: 10.1234/poetry.123")
        self.assertEqual(classify("download.pdf", cover)[0], "논문 원본")
        self.assertEqual(classify("Neural Machine Translation for Low-Resource Languages.pdf", cover)[0], "논문 원본")
        self.assertEqual(classify("download.pdf", metaphor_cover)[0], "논문 원본")
        self.assertEqual(
            classify("The Translation of Culture-Specific Metaphors in Modern Poetry.pdf", metaphor_cover)[0],
            "논문 원본",
        )
        self.assertEqual(classify("download.pdf", "Translated by A. Kim\n" + cover)[0], "논문 관련 자료")
        self.assertEqual(classify("download.pdf", "Translated by A. Kim\n" + metaphor_cover)[0], "논문 관련 자료")
        self.assertEqual(classify("download.pdf", "English Translation\n" + metaphor_cover)[0], "논문 관련 자료")
        self.assertEqual(
            classify("download.pdf", "English translation of “도시 학교 정원”\n" + cover)[0],
            "논문 관련 자료",
        )
        self.assertEqual(
            classify("download.pdf", "Translation of: Urban School Gardens\n" + cover)[0],
            "논문 관련 자료",
        )
        self.assertEqual(classify("paper_translation.pdf", cover)[0], "논문 관련 자료")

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

    def test_certificate_mentioned_in_checklist_is_not_the_document_title(self):
        checklist = ("Checklist for onboarding\n"
                     "Please attach a Certificate of Employment.\n"
                     "Verify the date of issue and the name of the university.\n")
        certificate = ("Certificate of Employment\n"
                       "Issued by Example University\nDate of Issue: 2026-12-01\n")
        self.assertEqual(classify("download.pdf", checklist), ("", ""))
        self.assertEqual(classify("download.pdf", certificate)[0], "증명서")

    def test_renaming_same_paper_does_not_change_its_kind(self):
        cover = ("Neural Machine Translation for Low-Resource Languages\n"
                 "Authors: A. Kim, B. Lee\nAbstract: We study translation systems.\n"
                 "Journal of Language Research\nDOI: 10.1234/paper.123")
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            paper = root / "download.pdf"
            paper.write_bytes(b"same paper")
            with patch.object(storage, "HOME", Path(directory) / "state"), \
                    patch.object(readers, "pdf", return_value=cover):
                before = engine.analyze(root, deep=True)
                renamed = root / "Neural Machine Translation for Low-Resource Languages.pdf"
                paper.rename(renamed)
                after = engine.analyze(root, deep=True)
            self.assertEqual(before.files[0].document_kind, "논문 원본")
            self.assertEqual(after.files[0].document_kind, "논문 원본")

    def test_scan_discards_sensitive_pdf_cover_after_detail(self):
        cover = ("재학증명서\n성명: 홍길동\n증명번호: 123456789\n"
                 "발급일자: 2026-12-01\n가나다대학교 총장")
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Downloads"
            root.mkdir()
            (root / "download.pdf").write_bytes(b"placeholder")
            with patch.object(storage, "HOME", Path(directory) / "state"), \
                    patch.object(readers, "pdf", return_value=cover):
                app = Desktop()
                result = app.run("scan", {"roots": [str(root)], "deep": True,
                                          "covers": False, "groupBy": "related"})
                row = result["files"][0]
                detail = app.run("detail", {"generation": result["generation"], "id": row["id"]})
            self.assertEqual(row["documentKind"], "증명서")
            self.assertEqual(app.study.pdf_cover_cache, {})
            self.assertNotIn("123456789", detail["documentKindReason"])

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
        with patch("organizer.analysis.document_kinds.readers.read_pdf_cover", return_value=(cover, "일부 판독")) as read:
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
                with patch("organizer.analysis.document_kinds.readers.read_pdf_cover", return_value=(cover, "일부 판독")):
                    result = app.run("scan", {"roots": [str(root)], "deep": True,
                                              "covers": False, "groupBy": "related"})
                row = result["files"][0]
                detail = app.run("detail", {"generation": result["generation"], "id": row["id"]})
                self.assertEqual(app.study.pdf_cover_cache, {})
            self.assertEqual(row["documentKind"], "증명서")
            self.assertIn("첫 페이지", detail["documentKindReason"])
            self.assertIsNone(row["group"])
            self.assertEqual(result["layout"], [])
            self.assertTrue(original.is_file())

    def test_pdf_metadata_title_is_not_visible_cover_evidence(self):
        from organizer import APP_ROOT
        import sys
        sys.path.insert(0, str(APP_ROOT / "vendor" / "pypdf.zip"))
        from pypdf import PdfWriter
        with TemporaryDirectory() as directory:
            path = Path(directory) / "download.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=612, height=792)
            writer.add_metadata({"/Title": "Certificate of Employment - Issued by University - Date of Issue"})
            with path.open("wb") as stream:
                writer.write(stream)
            f = SimpleNamespace(path=path, name=path.name, ext="pdf", size=path.stat().st_size,
                                offline=False, group=None, hold_reason="", duplicate_of=None,
                                document_kind="", document_kind_reason="")
            study = SimpleNamespace(files=[f], deep=True, pdf_cover_cache={})
            annotate_unclassified(study)
            self.assertEqual(f.document_kind, "")

    def test_page_one_is_reused_during_same_scan(self):
        from organizer.analysis.cover_series import extract_page1_header
        with TemporaryDirectory() as directory:
            cache = {}
            files = []
            for number in (1, 2):
                path = Path(directory) / f"Lecture {number}.pdf"
                path.write_bytes(b"placeholder")
                files.append(SimpleNamespace(path=path, name=path.name, ext="pdf", size=11,
                                             offline=False, group=None, hold_reason="", duplicate_of=None,
                                             document_kind="", document_kind_reason=""))
            with patch.object(readers, "pdf", return_value="Lecture\nUnrelated page text") as parser:
                for f in files:
                    extract_page1_header(f, cache)
                annotate_unclassified(SimpleNamespace(files=files, deep=True, pdf_cover_cache=cache))
                self.assertEqual(parser.call_count, 2)
                annotate_unclassified(SimpleNamespace(files=files, deep=True, pdf_cover_cache={}))
                self.assertEqual(parser.call_count, 4)
