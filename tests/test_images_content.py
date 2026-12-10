"""Photos by capture record, text read in screenshots, and names from file contents."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import sys
import tempfile
import struct
import unittest
import zipfile

from organizer.analysis import content_names, ocr, photos, semantic, semantic_pack
from organizer.desktop_service import Desktop
from organizer.files import storage


def _ascii(text):
    return text.encode("ascii") + b"\0"


def exif_jpeg(path, taken, gps=None, make="Apple", model="iPhone 15"):
    """Write a small JPEG whose EXIF says when (and where) it was taken."""
    entries0 = []           # (tag, type, count, payload bytes)
    entries0.append((0x010F, 2, _ascii(make)))
    entries0.append((0x0110, 2, _ascii(model)))
    exif_entries = [(0x9003, 2, _ascii(taken.strftime("%Y:%m:%d %H:%M:%S")))]
    gps_entries = []
    if gps:
        lat, lon = gps

        def dms(value):
            value = abs(value)
            d = int(value)
            m = int((value - d) * 60)
            s = round(((value - d) * 60 - m) * 60 * 1000)
            return struct.pack(">IIIIII", d, 1, m, 1, s, 1000)
        gps_entries = [(1, 2, _ascii("N" if lat >= 0 else "S")), (2, 5, dms(lat)),
                       (3, 2, _ascii("E" if lon >= 0 else "W")), (4, 5, dms(lon))]

    def ifd_size(entries):
        return 2 + 12 * len(entries) + 4

    pointers0 = [(0x8769, 4, b"")] + ([(0x8825, 4, b"")] if gps_entries else [])
    all0 = entries0 + pointers0
    ifd0_at = 8
    data_at = ifd0_at + ifd_size(all0)
    blob = bytearray()

    def place(entries, start):
        """Return (directory bytes, data bytes) with offsets counted from start."""
        size = ifd_size(entries)
        data = bytearray()
        directory = bytearray(struct.pack(">H", len(entries)))
        for tag, kind, payload in entries:
            count = len(payload) if kind == 2 else (len(payload) // 8 if kind == 5 else 1)
            if kind == 4:
                directory += struct.pack(">HHII", tag, kind, 1, 0)
            elif len(payload) <= 4:
                directory += struct.pack(">HHI", tag, kind, count) + payload.ljust(4, b"\0")
            else:
                directory += struct.pack(">HHII", tag, kind, count, start + size + len(data))
                data += payload
        directory += b"\0\0\0\0"
        return directory, data

    # Lay out IFD0, then Exif IFD, then GPS IFD.
    d0, data0 = place(all0, ifd0_at)
    exif_at = ifd0_at + len(d0) + len(data0)
    de, datae = place(exif_entries, exif_at)
    gps_at = exif_at + len(de) + len(datae)
    dg, datag = place(gps_entries, gps_at) if gps_entries else (b"", b"")
    # Patch pointer values in IFD0.
    d0 = bytearray(d0)
    for k, (tag, kind, payload) in enumerate(all0):
        if tag == 0x8769:
            d0[2 + 12 * k + 8:2 + 12 * k + 12] = struct.pack(">I", exif_at)
        if tag == 0x8825:
            d0[2 + 12 * k + 8:2 + 12 * k + 12] = struct.pack(">I", gps_at)
    blob = b"MM\0\x2a" + struct.pack(">I", ifd0_at) + bytes(d0) + bytes(data0) + bytes(de) + bytes(datae) + bytes(dg) + bytes(datag)
    del data_at
    app1 = b"Exif\0\0" + blob
    comment = b"filo-test" * 300
    jpeg = (b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
            + b"\xff\xfe" + struct.pack(">H", len(comment) + 2) + comment + b"\xff\xd9")
    path.write_bytes(jpeg)


def run(root, base, **options):
    with patch.object(storage, "HOME", base / "State"), \
            patch.object(storage, "downloads_folder", return_value=root):
        app = Desktop()
        app.scan(dict(roots=[str(root)], folderMode="new", minConfidence=.7, deep=False, covers=False,
                      semantic=False, **options))
    return app.study


def groups(study):
    return {frozenset(f.name for f in g.members): g for g in study.groups}


class ExifTests(unittest.TestCase):
    def test_capture_time_place_and_camera_are_read(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "IMG_0001.jpg"
            exif_jpeg(path, datetime(2026, 11, 1, 10, 5, 7), gps=(37.5665, 126.9780))
            info = photos.parse_tiff(photos.exif_block(path.read_bytes()))
        self.assertEqual(info["taken"], "2026:11:01 10:05:07")
        self.assertEqual(info["make"], "Apple")
        self.assertAlmostEqual(info["gps"][0], 37.5665, places=3)
        self.assertAlmostEqual(info["gps"][1], 126.9780, places=3)

    def test_not_a_photo_gives_nothing(self):
        self.assertEqual(photos.parse_tiff(photos.exif_block(b"PNG not exif")), {})


class PhotoEventTests(unittest.TestCase):
    def build(self, root):
        day = datetime(2026, 11, 1)
        exif_jpeg(root / "IMG_1001.jpg", day.replace(hour=10), gps=(33.45, 126.56))
        exif_jpeg(root / "IMG_1002.jpg", day.replace(hour=10, minute=40), gps=(33.46, 126.57))
        exif_jpeg(root / "IMG_1003.jpg", day.replace(hour=12, minute=10), gps=(33.45, 126.55))
        exif_jpeg(root / "IMG_2001.jpg", datetime(2026, 11, 6, 15), gps=(37.56, 126.97))   # five days later
        exif_jpeg(root / "IMG_3001.jpg", datetime(2026, 11, 9, 9), gps=(37.56, 126.97))
        exif_jpeg(root / "IMG_3002.jpg", datetime(2026, 11, 9, 9, 30), gps=(35.17, 129.07))  # Busan: too far

    def test_photos_taken_together_form_one_dated_folder(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            self.build(root)
            study = run(root, base)
        found = groups(study)
        trip = frozenset({"IMG_1001.jpg", "IMG_1002.jpg", "IMG_1003.jpg"})
        self.assertIn(trip, found)
        self.assertEqual(found[trip].title, "2026-11-01 사진")
        self.assertEqual(found[trip].title_kind, "photos")
        for name in ("IMG_2001.jpg", "IMG_3001.jpg", "IMG_3002.jpg"):
            self.assertFalse(any(name in members for members in found))

    def test_photos_have_no_switch_any_more(self):
        """An old saved setting (photos off) no longer turns the photo grouping off."""
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            self.build(root)
            study = run(root, base, photos=False, contentNames=False)
        self.assertIn(frozenset({"IMG_1001.jpg", "IMG_1002.jpg", "IMG_1003.jpg"}), groups(study))


def fake_engine(texts):
    def engine(paths, timeout):
        return {str(p): texts.get(Path(p).name) for p in paths}
    return engine


class OcrTests(unittest.TestCase):
    def test_screenshot_text_joins_the_matching_work(self):
        texts = {
            "스크린샷 2026-11-03 101010.png": "운영체제 과제3\n스케줄링 구현 명세\n제출 기한 11월 20일",
            "스크린샷 2026-11-12 201500.png": "파일 홈 공유 보기\n검색 닫기 확인",
        }
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            (root / "운영체제_과제3.pdf").write_bytes(b"x")
            (root / "운영체제_과제3_제출.hwp").write_bytes(b"y")
            for name in texts:
                (root / name).write_bytes(b"\x89PNG" + os.urandom(4000))
            with patch.object(ocr, "engine", return_value=fake_engine(texts)), \
                    patch.object(ocr, "status", return_value=(True, "test")):
                study = run(root, base, ocr=True)
                found = groups(study)
                work = next(m for m in found if "운영체제_과제3.pdf" in m)
                self.assertIn("스크린샷 2026-11-03 101010.png", work)
                self.assertFalse(any("스크린샷 2026-11-12 201500.png" in m for m in found))
                # Second scan: read from the cache, the engine is not called again.
                with patch.object(ocr, "engine", side_effect=AssertionError("cached")):
                    run(root, base, ocr=True)

    def test_page_mentioning_many_works_links_to_none(self):
        texts = {"스크린샷 2026-11-03 101010.png": "운영체제 과제3 안내\n캡스톤디자인 발표 일정\n머신러닝 기말 공지\n자료구조 실습"}
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            for name in ("운영체제_과제3.pdf", "운영체제_과제3_제출.hwp", "캡스톤디자인_발표.pptx", "캡스톤디자인_회의록.docx",
                         "머신러닝_기말.pdf", "머신러닝_정리.pdf"):
                (root / name).write_bytes(name.encode())
            for name in texts:
                (root / name).write_bytes(b"\x89PNG" + os.urandom(4000))
            with patch.object(ocr, "engine", return_value=fake_engine(texts)), \
                    patch.object(ocr, "status", return_value=(True, "test")):
                study = run(root, base, ocr=True)
        self.assertFalse(any("스크린샷 2026-11-03 101010.png" in m for m in groups(study)))

    def test_camera_photos_are_not_read(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "IMG_5000.jpg"
            exif_jpeg(path, datetime(2026, 11, 1, 10))
            from organizer.models import File
            f = File(path, "u", "", path.stat().st_size, 0, 0, 0, False, ext="jpg")
            photos.read(f)
            self.assertFalse(ocr.wanted(f))
            f2 = File(Path(tmp) / "image (3).png", "v", "", 5000, 0, 0, 0, False, ext="png")
            self.assertTrue(ocr.wanted(f2))

    def test_clean_drops_noise(self):
        self.assertEqual(ocr.clean("ㅣ ."), "")
        self.assertEqual(ocr.clean("  운영체제   과제 \n\n 명세 "), "운영체제 과제\n명세")
        # Korean-only recognizer on an English screen; Korean brackets stay.
        self.assertEqual(ocr.clean("ssa@VMwa「e Vi「tual /us「/bin 「과제」"), "ssa@VMware Virtual /usr/bin 「과제」")


def hwpx(path, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Contents/section0.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><sec xmlns:hp="urn:hp">'
                   + "".join(f"<hp:p><hp:run><hp:t>{line}</hp:t></hp:run></hp:p>" for line in text.splitlines())
                   + "</sec>")


class ContentNameTests(unittest.TestCase):
    def test_phrase_found_in_most_files_wins(self):
        texts = ["2026학년도 2학기 교내장학금 신청서\n성명 학번 학과",
                 "2026학년도 2학기 교내장학금 신청 안내\n신청 기간 11월 3일부터",
                 "개인정보 수집 이용 동의서\n교내장학금 선발을 위하여 아래와 같이"]
        pool, found_in = content_names.candidates(texts)
        self.assertEqual(found_in, 3)
        self.assertEqual(content_names.tidy(content_names.choose(pool, texts)), "교내장학금")

    def test_attachments_from_one_page_are_named_from_their_text(self):
        from organizer.analysis import engine, features
        page = "https://www.example.ac.kr/notice/view?id=77"
        docs = {"신청서.hwpx": "2026학년도 2학기 교내장학금 신청서\n성명\n학번",
                "안내문.hwpx": "2026학년도 2학기 교내장학금 신청 안내\n신청 기간"}
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            for k, (name, text) in enumerate(docs.items()):
                hwpx(root / name, text)
                os.utime(root / name, (1764745500 + 10 * k,) * 2)
            source = lambda path: {"HostUrl": "https://www.example.ac.kr/files/" + Path(path).name, "ReferrerUrl": page}
            with patch.object(storage, "HOME", base / "State"), patch.object(features, "zone_transfer", side_effect=source):
                plain = engine.discover_relations(root, deep=False, content_names=False)
                named = engine.discover_relations(root, deep=False, content_names=True)
        before = {frozenset(f.name for f in g.members): g for g in plain.groups}
        after = {frozenset(f.name for f in g.members): g for g in named.groups}
        key = frozenset(docs)
        self.assertIn(key, before)
        self.assertTrue(content_names.weak(before[key]), before[key].title)
        self.assertEqual(after[key].title, "교내장학금")
        self.assertEqual(after[key].title_kind, "content")

    def test_off_keeps_the_download_time_name(self):
        group = type("G", (), {})()
        group.title, group.title_kind, group.title_note = "2026-11-03 14시 05분 다운로드", "session", "… · 그룹 이름을 확인하세요"
        self.assertTrue(content_names.weak(group))
        group.title_kind, group.title_note = "topic", "모든 파일 이름에 공통으로 나타난 주제 · 운영체제"
        self.assertFalse(content_names.weak(group))


class SemanticPackTests(unittest.TestCase):
    """The optional AI pack is fetched in the app, checked by SHA-256 and kept out of the bundled Python."""

    def fake_sources(self, tmp):
        import hashlib, io, tarfile, zipfile
        sources = {}
        wheels = []
        for name, url, _, _ in semantic_pack.WHEELS:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as wheel:
                wheel.writestr(f"{name}/__init__.py", "")
            data = buffer.getvalue()
            sources[url] = data
            wheels.append((name, url, hashlib.sha256(data).hexdigest(), len(data)))
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tgz:
            for member in [*semantic_pack.MODEL_MEMBERS, "package/../../evil.txt"]:
                body = member.encode()
                info = tarfile.TarInfo(member);info.size = len(body)
                tgz.addfile(info, io.BytesIO(body))
        data = buffer.getvalue()
        sources[semantic_pack.MODEL[0]] = data
        model = (semantic_pack.MODEL[0], hashlib.sha256(data).hexdigest(), len(data))
        return sources, tuple(wheels), model

    def opener(self, sources):
        import io
        class Response(io.BytesIO):
            def __enter__(self):return self
            def __exit__(self, *a):self.close()
        return lambda request, timeout=0: Response(sources[request.full_url])

    def test_install_puts_libraries_and_model_in_the_data_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources, wheels, model = self.fake_sources(tmp)
            messages = []
            with patch.object(semantic_pack, "home", return_value=Path(tmp)), \
                    patch.object(semantic_pack, "supported", return_value=True), \
                    patch.object(semantic_pack, "WHEELS", wheels), patch.object(semantic_pack, "MODEL", model), \
                    patch.object(semantic_pack, "_check", return_value=(True, [""])), \
                    patch.object(semantic_pack.urllib.request, "urlopen", self.opener(sources)), \
                    patch.object(semantic_pack.sys, "path", list(sys.path)), \
                    patch.object(semantic, "status", return_value=(True, "ok")):
                self.assertEqual(semantic_pack.install(messages.append), (True, "ok"))
                self.assertTrue(semantic_pack.installed())
                self.assertIn(str(semantic_pack.lib_dir()), semantic_pack.sys.path)
            lib = Path(tmp) / "Packs" / "semantic" / "py313"
            self.assertTrue((lib / "onnxruntime" / "__init__.py").is_file())
            folder = Path(tmp) / "Models" / semantic.MODEL_NAME
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(semantic_pack.MODEL_MEMBERS.values()))
            self.assertFalse((Path(tmp) / "evil.txt").exists())
            self.assertFalse((Path(tmp) / "Packs" / "semantic" / "download").exists())
            self.assertTrue(any("AI 팩 받는 중" in m for m in messages))

    def test_damaged_download_is_refused_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources, wheels, model = self.fake_sources(tmp)
            broken = ((wheels[0][0], wheels[0][1], "0" * 64, wheels[0][3]),) + wheels[1:]
            with patch.object(semantic_pack, "home", return_value=Path(tmp)), \
                    patch.object(semantic_pack, "supported", return_value=True), \
                    patch.object(semantic_pack, "WHEELS", broken), patch.object(semantic_pack, "MODEL", model), \
                    patch.object(semantic_pack.urllib.request, "urlopen", self.opener(sources)):
                with self.assertRaisesRegex(ValueError, "손상"):
                    semantic_pack.install()
                self.assertFalse(semantic_pack.installed())
            self.assertFalse((Path(tmp) / "Packs" / "semantic" / "download").exists())

    def test_wheel_cannot_write_outside_the_pack(self):
        import io, zipfile
        with tempfile.TemporaryDirectory() as tmp:
            wheel = Path(tmp) / "bad.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("../escape.py", "")
            with self.assertRaises(ValueError):
                semantic_pack._unpack_wheel(wheel, Path(tmp) / "lib")
            self.assertFalse((Path(tmp) / "escape.py").exists())

    def test_without_the_pack_the_option_explains_how_to_get_it(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(semantic_pack, "home", return_value=Path(tmp)), \
                patch.object(semantic_pack, "supported", return_value=True), \
                patch.object(semantic, "model_dirs", return_value=[Path(tmp) / "none"]):
            ready, note = semantic.status()
        self.assertFalse(ready)
        self.assertIn("AI 팩", note)

    def test_pack_is_refused_outside_the_windows_build(self):
        with patch.object(semantic_pack, "supported", return_value=False):
            with self.assertRaisesRegex(ValueError, "requirements-ai.txt"):
                semantic_pack.install()

    def test_switches_default_off(self):
        from organizer.files import storage
        self.assertEqual(storage.FEATURES, {"semantic": False, "ocr": False})

if __name__ == "__main__":
    unittest.main()
