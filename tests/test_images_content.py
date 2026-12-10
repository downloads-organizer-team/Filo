"""Photos by capture record, text read in screenshots, and names from file contents."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import struct
import unittest
import zipfile

from organizer.analysis import content_names, namer, ocr, photos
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

    def test_option_off_keeps_photos_apart(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp);root = base / "Downloads";root.mkdir()
            self.build(root)
            study = run(root, base, photos=False)
        self.assertFalse(any("IMG_1001.jpg" in members for members in groups(study)))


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


class NamerTests(unittest.TestCase):
    def test_model_answer_must_use_words_from_the_files(self):
        texts = ["2026학년도 교내장학금 신청 안내", "교내장학금 신청서"]
        self.assertEqual(namer.allowed("교내장학금 신청", "교내장학금", texts), "교내장학금 신청")
        self.assertEqual(namer.allowed("국가장학금 서류", "교내장학금", texts), "")
        self.assertEqual(namer.allowed("", "교내장학금", texts), "")

    def test_polisher_result_is_used_only_when_allowed(self):
        group = type("G", (), {})()
        group.title, group.title_kind, group.title_note = "2026-11-03 14시 05분 다운로드", "session", "x · 그룹 이름을 확인하세요"
        files = []
        from organizer.models import File
        for k, text in enumerate(["교내장학금 신청서 성명", "교내장학금 신청 안내 기간"]):
            f = File(Path(f"/x/{k}.hwp"), str(k), "", 10, 0, 0, 0, False, ext="hwp")
            f.content_text = text
            files.append(f)
        group.members = files
        content_names.name_group(None, group, None, lambda phrase, texts: "교내장학금 신청")
        self.assertEqual(group.title, "교내장학금 신청")
        group.title_kind, group.title_note = "session", "x · 그룹 이름을 확인하세요"
        content_names.name_group(None, group, None, lambda phrase, texts: namer.allowed("엉뚱한 이름", phrase, texts))
        self.assertEqual(group.title, "교내장학금")

    def test_blocked_runtime_turns_the_option_off(self):
        import builtins
        real = builtins.__import__

        def blocked(name, *args, **kwargs):
            if name == "llama_cpp":
                raise RuntimeError("Failed to load shared library 'llama.dll': [WinError 4551]")
            return real(name, *args, **kwargs)
        with patch.object(builtins, "__import__", side_effect=blocked), \
                patch.object(namer, "onnx_model", return_value=None), \
                patch.object(namer, "model_file", return_value=Path("x.gguf")):
            ready, note = namer.status()
        self.assertFalse(ready)
        self.assertIn("스마트 앱 컨트롤", note)

    def test_onnx_model_writes_a_name_from_the_files(self):
        """A toy decoder with a key/value cache: '교내장학금' -> '신청' -> end."""
        try:
            import numpy as np
            import onnx
            from onnx import helper, TensorProto, numpy_helper
            from tokenizers import Tokenizer, models, pre_tokenizers
        except ImportError:
            self.skipTest("onnx, numpy and tokenizers are needed to build the toy model")
        import json
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "namer";folder.mkdir()
            vocab = {"[UNK]": 0, "<|im_end|>": 1, "<|im_start|>": 2, "교내장학금": 3, "신청": 4, "국가장학금": 5}
            tok = Tokenizer(models.WordLevel(vocab, unk_token="[UNK]"))
            tok.pre_tokenizer = pre_tokenizers.Whitespace()
            tok.add_special_tokens(["<|im_end|>", "<|im_start|>"])
            tok.save(str(folder / "tokenizer.json"))
            following = np.full((6, 6), -5, np.float32)
            for a, b in {0: 3, 3: 4, 4: 1, 1: 1, 2: 0, 5: 1}.items():
                following[a, b] = 5
            cache = np.arange(12, dtype=np.float32).reshape(6, 2)
            nodes = [helper.make_node("Gather", ["L", "input_ids"], ["logits"], axis=0),
                     helper.make_node("Gather", ["KV", "input_ids"], ["kv"], axis=0),
                     helper.make_node("Unsqueeze", ["kv", "ax"], ["kv4"]),
                     helper.make_node("Concat", ["past_key_values.0.key", "kv4"], ["present.0.key"], axis=2),
                     helper.make_node("Concat", ["past_key_values.0.value", "kv4"], ["present.0.value"], axis=2)]
            graph = helper.make_graph(nodes, "toy", [
                helper.make_tensor_value_info("input_ids", TensorProto.INT64, [1, "S"]),
                helper.make_tensor_value_info("attention_mask", TensorProto.INT64, [1, "T"]),
                helper.make_tensor_value_info("position_ids", TensorProto.INT64, [1, "S"]),
                helper.make_tensor_value_info("past_key_values.0.key", TensorProto.FLOAT, [1, 1, "P", 2]),
                helper.make_tensor_value_info("past_key_values.0.value", TensorProto.FLOAT, [1, 1, "P", 2])], [
                helper.make_tensor_value_info("logits", TensorProto.FLOAT, [1, "S", 6]),
                helper.make_tensor_value_info("present.0.key", TensorProto.FLOAT, [1, 1, "T", 2]),
                helper.make_tensor_value_info("present.0.value", TensorProto.FLOAT, [1, 1, "T", 2])],
                [numpy_helper.from_array(following, "L"), numpy_helper.from_array(cache, "KV"),
                 numpy_helper.from_array(np.array([1], np.int64), "ax")])
            model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
            model.ir_version = 8
            onnx.save(model, str(folder / "model_quantized.onnx"))
            (folder / "config.json").write_text(json.dumps({"model_type": "qwen2", "num_attention_heads": 1,
                                                           "num_key_value_heads": 1, "hidden_size": 2,
                                                           "eos_token_id": 1}))
            with patch.object(namer, "model_dirs", return_value=[folder]), patch.object(namer, "_polisher", None):
                self.assertTrue(namer.status()[0])
                write = namer.polisher()
                self.assertEqual(write("", ["2026학년도 교내장학금 신청 안내", "교내장학금 신청서"]), "교내장학금 신청")
                # The same answer for files that never say it is thrown away.
                self.assertEqual(write("", ["국가 서류 안내", "서류 제출"]), "")

    def test_status_without_runtime(self):
        ready, note = namer.status()
        self.assertIsInstance(ready, bool)
        self.assertTrue(note)


if __name__ == "__main__":
    unittest.main()
