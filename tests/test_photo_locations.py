"""Location grouping uses embedded EXIF only after ordinary relation analysis."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import struct
import unittest
from unittest.mock import patch

from organizer.analysis.engine import analyze
from organizer.analysis.photo_locations import _read_exif
from organizer.desktop_service import Desktop
from organizer.files import storage


def jpeg_with_exif(lat, lon, shot, *, marker=b""):
    """Construct a tiny JPEG APP1 EXIF payload with GPS and DateTimeOriginal."""
    data = bytearray(b"II*\x00\x08\x00\x00\x00")
    # IFD0: GPSInfo and ExifIFD pointers.
    data += struct.pack("<H", 2)
    data += struct.pack("<HHII", 0x8825, 4, 1, 38)
    data += struct.pack("<HHII", 0x8769, 4, 1, 140)
    data += b"\x00\x00\x00\x00"
    assert len(data) == 38
    data += struct.pack("<H", 4)
    data += struct.pack("<HHI4s", 1, 2, 2, (b"N" if lat >= 0 else b"S") + b"\0\0\0")
    data += struct.pack("<HHII", 2, 5, 3, 92)
    data += struct.pack("<HHI4s", 3, 2, 2, (b"E" if lon >= 0 else b"W") + b"\0\0\0")
    data += struct.pack("<HHII", 4, 5, 3, 116)
    data += b"\x00\x00\x00\x00"
    assert len(data) == 92
    for coordinate in (lat, lon):
        degrees = int(abs(coordinate))
        minutes = int((abs(coordinate) - degrees) * 60)
        seconds = round((abs(coordinate) - degrees - minutes / 60) * 3600000)
        for num, den in ((degrees, 1), (minutes, 1), (seconds, 1000)):
            data += struct.pack("<II", num, den)
    assert len(data) == 140
    data += struct.pack("<H", 1)
    data += struct.pack("<HHII", 0x9003, 2, 20, 158)
    data += b"\x00\x00\x00\x00"
    assert len(data) == 158
    data += shot.strftime("%Y:%m:%d %H:%M:%S").encode("ascii") + b"\0"
    segment = b"Exif\0\0" + data
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(segment) + 2) + segment + marker + b"\xff\xd9"


class PhotoLocationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def photo(self, name, lat=37.5665, lon=126.9780, shot=datetime(2026, 10, 3, 12), *, exif=True):
        path = self.root / name
        path.write_bytes(jpeg_with_exif(lat, lon, shot, marker=name.encode()) if exif else b"\xff\xd8\xff\xd9" + name.encode())
        # These were received on separate days; receive time is not capture time.
        stamp = datetime(2024, 1, 1 + len(list(self.root.iterdir()))).timestamp()
        os.utime(path, (stamp, stamp))
        return path

    def test_exif_gps_and_capture_time_are_read_without_pixels(self):
        photo = self.photo("a.jpg", lat=35.1796, lon=129.0756)
        lat, lon, shot = _read_exif(photo)
        self.assertAlmostEqual(lat, 35.1796, places=3)
        self.assertAlmostEqual(lon, 129.0756, places=3)
        self.assertEqual(shot, datetime(2026, 10, 3, 12))

    def test_heic_exif_item_is_read(self):
        jpeg = jpeg_with_exif(33.4996, 126.5312, datetime(2026, 10, 3, 12))
        tiff = jpeg[jpeg.index(b"II*\x00"):jpeg.rindex(b"\xff\xd9")]
        path = self.root / "iphone.heic"
        path.write_bytes(b"\0\0\0\x10ftypheic\0\0\0\0" + b"Exif\0\0\0\0\0\0" + tiff)
        lat, lon, _ = _read_exif(path)
        self.assertAlmostEqual(lat, 33.4996, places=3)
        self.assertAlmostEqual(lon, 126.5312, places=3)

    def test_location_name_after_baseline_and_missing_gps_stays_unclassified(self):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.photo(name)
        self.photo("no-gps.jpg", exif=False)
        study = analyze(self.root, deep=False, universal=False)
        location = [g for g in study.groups if g.title_kind == "location"]
        self.assertEqual(len(location), 1)
        self.assertEqual(location[0].title, "서울 사진")
        self.assertEqual({f.name for f in location[0].members}, {"a.jpg", "b.jpg", "c.jpg"})
        self.assertEqual(next(f for f in study.files if f.name == "no-gps.jpg").state, "미분류")
        self.assertTrue(all("37." not in f.note for f in study.files))

    def test_different_places_and_trips_do_not_merge(self):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.photo(name)
        for name in ("d.jpg", "e.jpg", "f.jpg"):
            self.photo(name, lat=35.1796, lon=129.0756)
        self.photo("later.jpg", shot=datetime(2026, 12, 1, 12))
        study = analyze(self.root, deep=False, universal=False)
        names = {g.title: {f.name for f in g.members} for g in study.groups if g.title_kind == "location"}
        self.assertEqual(names["서울 사진"], {"a.jpg", "b.jpg", "c.jpg"})
        self.assertEqual(names["부산 사진"], {"d.jpg", "e.jpg", "f.jpg"})
        self.assertEqual(next(f for f in study.files if f.name == "later.jpg").state, "미분류")

    def test_three_unique_files_required(self):
        self.photo("a.jpg")
        self.photo("b.jpg")
        study = analyze(self.root, deep=False, universal=False)
        self.assertFalse(any(g.title_kind == "location" for g in study.groups))

    def test_modified_exif_date_is_not_capture_time(self):
        for index in range(3):
            name = f"KakaoTalk_20261001_12000000{index}.jpg"
            data = bytearray(jpeg_with_exif(37.5665, 126.9780, datetime(2026, 10, index + 1), marker=name.encode()))
            # Replace the ExifIFD pointer with an IFD0 DateTime tag. The existing
            # date payload is reused; DateTimeOriginal is now unreachable.
            pos = 12 + 8 + 2 + 12
            struct.pack_into("<HHII", data, pos, 0x0132, 2, 20, 158)
            path = self.root / name
            path.write_bytes(data)
            self.assertIsNone(_read_exif(path)[2])
        study = analyze(self.root, deep=False, universal=False)
        self.assertFalse(any(g.title_kind == "location" for g in study.groups))

    def test_exact_seven_days_and_over_seven_days(self):
        for hour, expected in ((6, 1), (18, 0)):
            with self.subTest(last_hour=hour):
                self.photo("a.jpg", shot=datetime(2026, 10, 1, 6))
                self.photo("b.jpg", shot=datetime(2026, 10, 4, 6))
                self.photo("c.jpg", shot=datetime(2026, 10, 8, hour))
                study = analyze(self.root, deep=False, universal=False)
                self.assertEqual(sum(g.title_kind == "location" for g in study.groups), expected)

    def test_older_single_photo_does_not_hide_valid_later_window(self):
        for day in (1, 7, 9, 10):
            self.photo(f"KakaoTalk_202610{day:02}_060000001.jpg", shot=datetime(2026, 10, day, 6))
        study = analyze(self.root, deep=False, universal=False)
        location = [g for g in study.groups if g.title_kind == "location"]
        self.assertEqual(len(location), 1)
        self.assertEqual({f.name for f in location[0].members}, {f"KakaoTalk_202610{day:02}_060000001.jpg" for day in (7, 9, 10)})

    def test_generated_kakao_names_group_only_with_location_evidence(self):
        names = ("KakaoTalk_20261003_120000001.jpg",
                 "KakaoTalk_20261003_120100002.jpg",
                 "KakaoTalk_20261003_120200003.jpg")
        for name in names:
            self.photo(name)
        self.photo("KakaoTalk_20261003_120300004.jpg", exif=False)
        study = analyze(self.root, deep=False, universal=False)
        location = [g for g in study.groups if g.title_kind == "location"]
        self.assertEqual(len(location), 1)
        self.assertEqual({f.name for f in location[0].members}, set(names))
        self.assertIsNone(next(f for f in study.files if f.name.endswith("004.jpg")).group)

    def test_location_group_precedes_optional_image_category(self):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.photo(name)
        for name in ("x.jpg", "y.jpg", "z.jpg"):
            self.photo(name, exif=False)
        study = analyze(self.root, deep=False, universal=True)
        groups = {g.title: {f.name for f in g.members} for g in study.groups}
        self.assertEqual(groups["서울 사진"], {"a.jpg", "b.jpg", "c.jpg"})
        self.assertEqual(groups["이미지"], {"x.jpg", "y.jpg", "z.jpg"})

    def test_desktop_preview_uses_region_folder_without_moving_files(self):
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.photo(name)
        with patch.object(storage, "HOME", self.root / "State"), \
             patch.object(storage, "downloads_folder", return_value=self.root):
            app = Desktop()
            result = app.scan(dict(roots=[str(self.root)], deep=False, covers=False,
                                   universal=False, dedupe=False, folderMode="new"))
            self.assertIn("서울 사진", {g["title"] for g in result["groups"]})
            rows = app.preview(dict(kind="organize"))["rows"]
            self.assertEqual(len([row for row in rows if not row["skip"]]), 3)
            self.assertTrue(all(Path(row["target"]).parent == self.root / "서울 사진" for row in rows))
            self.assertTrue(all((self.root / name).exists() for name in ("a.jpg", "b.jpg", "c.jpg")))


if __name__ == "__main__":
    unittest.main()
