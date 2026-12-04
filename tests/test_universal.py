"""Synthetic tests for Tier-4 universal file-type grouping, per-root parents, and task-tier parity."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer.analysis import engine
from organizer.desktop_service import Desktop
from organizer.files import storage
from tests.test_generalization import DESIGN, DOCUMENTS, VALIDATION, generated_inbox


class UniversalCategoryTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "Downloads"
        self.kakao = base / "Kakao"
        self.root.mkdir()
        self.kakao.mkdir()
        self.enterContext(patch.object(storage, "HOME", base / "State"))
        self.enterContext(patch.object(storage, "downloads_folder", return_value=self.root))
        self.app = Desktop()

    def write(self, folder: Path, name: str, data: bytes | None = None) -> Path:
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else name.encode("utf-8"))
        return p

    def test_universal_default_off_and_persists(self):
        self.assertFalse(Desktop().options()["universal"])
        self.write(self.root, "one.pdf")
        self.app.scan(dict(roots=[str(self.root)], deep=False, covers=False, universal=True))
        self.assertTrue(Desktop().options()["universal"])

    def test_multi_root_keeps_category_folders_under_each_source_root(self):
        for n in ("setupA.exe", "setupB.msi", "setupC.exe"):
            self.write(self.root, n)
        for n in ("a.pdf", "b.hwp", "c.docx"):
            self.write(self.kakao, n)

        self.app.scan(dict(
            roots=[str(self.root), str(self.kakao)],
            deep=False, covers=False, folderMode="new", dedupe=False, universal=True,
        ))
        preview = self.app.preview(dict(kind="organize"))
        by_name = {r["name"]: Path(r["target"]) for r in preview["rows"] if not r["skip"]}
        self.assertEqual(by_name["setupA.exe"].parent, self.root / "설치 파일")
        self.assertEqual(by_name["a.pdf"].parent, self.kakao / "문서")

        self.app.execute(preview)
        self.assertTrue((self.root / "설치 파일" / "setupA.exe").is_file())
        self.assertTrue((self.kakao / "문서" / "a.pdf").is_file())

        # Undo restores across both roots and cleans empty folders.
        self.app.execute(self.app.preview(dict(kind="undo")))
        self.assertTrue((self.root / "setupA.exe").is_file())
        self.assertTrue((self.kakao / "a.pdf").is_file())
        self.assertFalse((self.root / "설치 파일").exists())
        self.assertFalse((self.kakao / "문서").exists())

    def test_option_off_parity_produces_no_category_groups(self):
        for n in ("a.exe", "b.exe", "c.msi", "d.zip", "e.7z", "f.rar"):
            self.write(self.root, n)
        off = engine.analyze(self.root, False, False, roots=[self.root], universal=False, dedupe=False)
        self.assertEqual(off.groups, [])
        on = engine.analyze(self.root, False, False, roots=[self.root], universal=True, dedupe=False)
        self.assertEqual({g.title for g in on.groups}, {"설치 파일", "압축 파일"})
        self.assertTrue(all(g.title_kind == "category" for g in on.groups))

    def test_screenshot_separated_from_regular_images(self):
        for n in ("스크린샷 2026-01-01.png", "Screenshot_20260102.png", "화면 캡처 03.jpg"):
            self.write(self.root, n)
        for n in ("cat.jpg", "dog.png", "flower.webp"):
            self.write(self.root, n)

        study = engine.analyze(self.root, False, False, roots=[self.root], universal=True, dedupe=False)
        groups = {g.title: {f.name for f in g.members} for g in study.groups}
        self.assertEqual(
            groups["스크린샷"],
            {"스크린샷 2026-01-01.png", "Screenshot_20260102.png", "화면 캡처 03.jpg"},
        )
        self.assertEqual(groups["이미지"], {"cat.jpg", "dog.png", "flower.webp"})

    def test_minimum_three_files_applies_to_new_category_folder(self):
        self.write(self.root, "only1.exe")
        self.write(self.root, "only2.msi")
        study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=True)
        self.assertEqual(study.groups, [])

    def test_dissolved_two_file_task_pair_falls_back_to_universal_category(self):
        self.write(self.root, "은하수_견적.pdf")
        self.write(self.root, "은하수_일정.pdf")
        self.write(self.root, "별도_안내서.pdf")
        off = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=False)
        self.assertEqual(off.groups, [])
        on = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="new", universal=True)
        self.assertEqual(len(on.groups), 1)
        self.assertEqual(on.groups[0].title, "문서")
        self.assertEqual(on.groups[0].title_kind, "category")
        self.assertEqual(len(on.groups[0].members), 3)

    def test_reuse_mode_routes_category_to_existing_alias_folder(self):
        (self.root / "사진").mkdir()
        (self.root / "설치파일").mkdir()
        self.write(self.root, "sunset.jpg")
        self.write(self.root, "tool_setup.exe")

        study = engine.analyze(self.root, False, False, roots=[self.root], folder_mode="reuse", universal=True)
        by_title = {g.title: g for g in study.groups}
        self.assertEqual(by_title["이미지"].destination, self.root / "사진")
        self.assertEqual(by_title["설치 파일"].destination, self.root / "설치파일")

    def test_task_tier_parity_with_universal_and_dedupe_enabled(self):
        datasets = [
            ("DESIGN", DESIGN),
            ("VALIDATION", VALIDATION),
            ("DOCUMENTS", DOCUMENTS),
            ("SEED_29", generated_inbox(29)),
        ]
        for label_name, labels in datasets:
            with self.subTest(dataset=label_name):
                with TemporaryDirectory(prefix="filo-parity-") as tmp:
                    base = Path(tmp)
                    inbox = base / "Inbox"
                    inbox.mkdir()
                    for members in labels.values():
                        for name in members:
                            (inbox / name).write_bytes(name.encode("utf-8"))
                    with patch.object(storage, "HOME", base / "State"), \
                         patch.object(storage, "downloads_folder", return_value=inbox):
                        app = Desktop()
                        app.scan(dict(roots=[str(inbox)], folderMode="new", minConfidence=0.7,
                                      deep=False, covers=False, dedupe=False, universal=False))
                        base_tasks = {
                            frozenset(f.name for f in g.members): g.title
                            for g in app.study.groups
                        }
                        app.scan(dict(roots=[str(inbox)], folderMode="new", minConfidence=0.7,
                                      deep=False, covers=False, dedupe=True, universal=True))
                        with_tiers_tasks = {
                            frozenset(f.name for f in g.members): g.title
                            for g in app.study.groups
                            if g.title_kind not in {"duplicate", "category"}
                        }
                        self.assertEqual(with_tiers_tasks, base_tasks)


if __name__ == "__main__":
    unittest.main()
