"""KakaoTalk's generated names must not invent relationships between photos."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from organizer.analysis import engine
from organizer.analysis.features import filename, task_name
from organizer.desktop_service import Desktop
from organizer.files import storage


class KakaoFilenameNoiseTests(TestCase):
    def test_generated_prefix_does_not_supply_topic_year_or_sequence(self):
        for name in ("KakaoTalk_20260327_160902169.jpg",
                     "KakaoTalk_2026111111111.jpg",
                     "KakaoTalk_20260327_160902169 - 복사본 - 복사본.jpg",
                     "KakaoTalk_20260327_160902169 - copy - copy (2).jpg",
                     "KakaoTalk_20260518_105023927_03.jpg",
                     "KakaoTalk_20261103_142938809 - 복사본.png"):
            f = SimpleNamespace(path=Path(name), number=None)
            filename(f)
            self.assertEqual(f.tokens, (), name)
            self.assertIsNone(f.year, name)
            self.assertIsNone(f.number, name)
            self.assertEqual(task_name(Path(name).stem), ("", ""), name)

        named = SimpleNamespace(path=Path("KakaoTalk_20261103_142938809_별빛축제.jpg"))
        filename(named)
        self.assertEqual(named.tokens, ("별빛축제",))
        ordinary = SimpleNamespace(path=Path("별빛축제_포스터.jpg"))
        filename(ordinary)
        self.assertIn("별빛축제", ordinary.tokens)

    def test_unrelated_generated_photos_do_not_form_a_topic_group(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Kakao"
            root.mkdir()
            names = ("KakaoTalk_20260327_160902169.jpg",
                     "KakaoTalk_20260518_105023927_03.jpg",
                     "KakaoTalk_20260710_160522475.png",
                     "KakaoTalk_20261103_142938809.jpg")
            for index, name in enumerate(names):
                path = root / name
                path.write_bytes(bytes([index + 1]) * (index + 3))
                os.utime(path, (1700000000 + index * 30 * 86400,) * 2)
            with patch.object(storage, "HOME", Path(directory) / "state"):
                study = engine.analyze(root, deep=False)
            self.assertEqual(len(study.groups), 0)
            self.assertTrue(all(f.group is None for f in study.files))
            self.assertEqual({f.path.name for f in study.files}, set(names))

    def test_source_review_marks_generated_photos_without_moving_them(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "received"
            root.mkdir()
            names = ("KakaoTalk_20260327_160902169.jpg",
                     "KakaoTalk_20260518_105023927.jpg",
                     "KakaoTalk_20261103_142938809.png")
            for name in names:
                (root / name).write_bytes(name.encode())
            (root / "report.jpg").write_bytes(b"different source")
            with patch.object(storage, "HOME", Path(directory) / "state"), \
                 patch.object(storage, "downloads_folder", return_value=root):
                app = Desktop()
                result = app.scan(dict(roots=[str(root)], deep=False, covers=False,
                                       dedupe=False, universal=False, folderMode="new"))
                kakao = [row for row in result["files"] if row["sourceKind"] == "kakaotalk"]
                self.assertEqual({row["name"] for row in kakao}, set(names))
                self.assertTrue(all(row["group"] is None for row in kakao))
                self.assertIsNone(next(row for row in result["files"] if row["name"] == "report.jpg")["sourceKind"])
                self.assertTrue(all((root / name).exists() for name in names))
                # Explicit user confirmation uses the existing edit flow.
                app.edit(dict(kind="create", files=[row["id"] for row in kakao], title="여행 사진"))
                confirmed = app.scan(dict(roots=[str(root)], deep=False, covers=False,
                                          dedupe=False, universal=False, folderMode="new"))
                self.assertIn("여행 사진", {group["title"] for group in confirmed["groups"]})
                ids = [row["id"] for row in confirmed["files"] if row["sourceKind"] == "kakaotalk"]
                rows = app.review(dict(files=ids))
                self.assertEqual(len(rows), 3)
                self.assertTrue(all((root / name).exists() for name in names))
