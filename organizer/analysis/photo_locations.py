"""Conservative, offline location groups for otherwise unclassified photos.

Only embedded EXIF is read. Coordinates are never retained in the study or
sent to a geocoding service. The small gazetteer intentionally leaves places
outside its coverage unclassified instead of guessing a nearby city.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import struct
from uuid import NAMESPACE_URL, uuid5

from organizer.analysis.eligibility import MIN_UNIQUE, check_source
from organizer.analysis.universal import _owner_root
from organizer.models import Group


# Offline city centres (latitude, longitude). Use a short matching radius so a
# point near a municipal boundary is not assigned a confident but wrong name.
# This initial gazetteer covers major South Korean cities only.
CITIES = (
    ("서울", 37.5665, 126.9780), ("인천", 37.4563, 126.7052),
    ("수원", 37.2636, 127.0286), ("성남", 37.4200, 127.1260),
    ("고양", 37.6584, 126.8320), ("용인", 37.2411, 127.1776),
    ("부천", 37.5034, 126.7660), ("안양", 37.3943, 126.9568),
    ("안산", 37.3219, 126.8309), ("의정부", 37.7381, 127.0337),
    ("부산", 35.1796, 129.0756), ("대구", 35.8714, 128.6014),
    ("대전", 36.3504, 127.3845), ("광주", 35.1595, 126.8526),
    ("울산", 35.5384, 129.3114), ("세종", 36.4800, 127.2890),
    ("제주", 33.4996, 126.5312), ("서귀포", 33.2539, 126.5600),
    ("청주", 36.6424, 127.4890), ("천안", 36.8151, 127.1139),
    ("아산", 36.7898, 127.0020), ("춘천", 37.8813, 127.7298),
    ("원주", 37.3422, 127.9202), ("강릉", 37.7519, 128.8761),
    ("속초", 38.2070, 128.5918), ("포항", 36.0190, 129.3435),
    ("경주", 35.8562, 129.2247), ("구미", 36.1195, 128.3446),
    ("안동", 36.5684, 128.7294), ("창원", 35.2281, 128.6811),
    ("김해", 35.2285, 128.8894), ("진주", 35.1800, 128.1076),
    ("통영", 34.8544, 128.4332), ("거제", 34.8806, 128.6210),
    ("여수", 34.7604, 127.6622), ("순천", 34.9506, 127.4872),
    ("목포", 34.8118, 126.3922), ("전주", 35.8242, 127.1480),
    ("익산", 35.9483, 126.9576), ("군산", 35.9677, 126.7366),
)
MAX_CITY_KM = 15.0
MAX_TRIP_DAYS = 7
MAX_EXIF_BYTES = 1024 * 1024
MAX_JPEG_PNG_EXIF_BYTES = 256 * 1024


def _tiff_entry(data: bytes, offset: int, endian: str):
    if offset < 0 or offset + 2 > len(data):
        return []
    count = struct.unpack_from(endian + "H", data, offset)[0]
    if count > 256 or offset + 2 + count * 12 > len(data):
        return []
    entries = []
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 10: 8}
    for i in range(count):
        pos = offset + 2 + i * 12
        tag, kind, n, value = struct.unpack_from(endian + "HHII", data, pos)
        size = sizes.get(kind, 0) * n
        if not size or size > 4096:
            continue
        start = pos + 8 if size <= 4 else value
        if start + size <= len(data):
            entries.append((tag, kind, n, data[start:start + size], value))
    return entries


def _ifd_offset(data: bytes, endian: str, entries, tag: int):
    for t, kind, n, raw, value in entries:
        if t == tag and kind == 4 and n == 1:
            return value if value < len(data) else 0
    return 0


def _exif_info(payload: bytes):
    if payload.startswith(b"Exif\0\0"):
        payload = payload[6:]
    if len(payload) < 8 or payload[:2] not in (b"II", b"MM"):
        return None
    endian = "<" if payload[:2] == b"II" else ">"
    if struct.unpack_from(endian + "H", payload, 2)[0] != 42:
        return None
    root = _tiff_entry(payload, struct.unpack_from(endian + "I", payload, 4)[0], endian)
    gps = _tiff_entry(payload, _ifd_offset(payload, endian, root, 0x8825), endian)
    exif = _tiff_entry(payload, _ifd_offset(payload, endian, root, 0x8769), endian)
    fields = {tag: (kind, n, raw) for tag, kind, n, raw, _ in gps}

    def coordinate(ref_tag, value_tag, positive):
        ref = fields.get(ref_tag)
        value = fields.get(value_tag)
        if not ref or not value or value[0] != 5 or value[1] != 3:
            return None
        side = ref[2][:1].upper()
        if side not in positive:
            return None
        parts = []
        for i in range(3):
            num, den = struct.unpack_from(endian + "II", value[2], i * 8)
            if not den:
                return None
            parts.append(num / den)
        if parts[1] >= 60 or parts[2] >= 60:
            return None
        result = parts[0] + parts[1] / 60 + parts[2] / 3600
        return result * positive[side]

    lat = coordinate(1, 2, {b"N": 1, b"S": -1})
    lon = coordinate(3, 4, {b"E": 1, b"W": -1})
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    shot = None
    for entries, tag in ((exif, 0x9003),):
        for entry_tag, kind, _, raw, _ in entries:
            if entry_tag == tag and kind == 2:
                try:
                    shot = datetime.strptime(raw.split(b"\0", 1)[0].decode("ascii"), "%Y:%m:%d %H:%M:%S")
                except (ValueError, UnicodeDecodeError):
                    pass
                break
        if shot:
            break
    return lat, lon, shot


def _read_exif(path: Path):
    """Read bounded JPEG/PNG/HEIC EXIF without decoding image pixels."""
    with path.open("rb") as stream:
        header = stream.read(12)
        stream.seek(0)
        limit = MAX_EXIF_BYTES if header[4:8] == b"ftyp" else MAX_JPEG_PNG_EXIF_BYTES
        data = stream.read(limit)
    if data.startswith(b"\xff\xd8"):
        pos = 2
        while pos + 4 <= len(data):
            if data[pos] != 0xff:
                break
            marker = data[pos + 1]
            if marker in (0xd8, 0xd9):
                pos += 2
                continue
            size = int.from_bytes(data[pos + 2:pos + 4], "big")
            if size < 2 or pos + 2 + size > len(data):
                break
            if marker == 0xe1 and data[pos + 4:pos + 10] == b"Exif\0\0":
                return _exif_info(data[pos + 4:pos + 2 + size])
            pos += size + 2
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        pos = 8
        while pos + 12 <= len(data):
            size = int.from_bytes(data[pos:pos + 4], "big")
            if size > MAX_EXIF_BYTES or pos + 12 + size > len(data):
                break
            kind = data[pos + 4:pos + 8]
            if kind == b"eXIf":
                return _exif_info(data[pos + 8:pos + 8 + size])
            if kind == b"IDAT":
                break
            pos += size + 12
    elif data[4:8] == b"ftyp" and data[8:12] in {b"heic", b"heix", b"hevc", b"mif1"}:
        # HEIF stores EXIF as a separate item. Its payload contains a TIFF
        # header, sometimes preceded by a four-byte offset. Scan only the
        # bounded metadata prefix and require a valid GPS IFD before use.
        for signature in (b"II*\x00", b"MM\x00*"):
            start = 0
            while (pos := data.find(signature, start)) >= 0:
                info = _exif_info(data[pos:])
                if info is not None:
                    return info
                start = pos + 4
    return None


def _distance_km(lat1, lon1, lat2, lon2):
    a = sin(radians(lat2 - lat1) / 2) ** 2
    a += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    return 12742 * asin(min(1.0, sqrt(a)))


def _city(lat: float, lon: float):
    name, distance = min(((name, _distance_km(lat, lon, y, x)) for name, y, x in CITIES), key=lambda row: row[1])
    return name if distance <= MAX_CITY_KM else None


def assign_photo_locations(study, stop=lambda: None, status=lambda text: None):
    """After normal relation grouping, propose location folders for remaining photos."""
    status("사진 위치 정보 확인 중")
    roots = list(study.roots or [study.root])
    blocked = (study.rules.fixed | study.rules.hold) if study.rules is not None else set()
    buckets = defaultdict(list)
    for file in study.files:
        stop()
        if (file.group is not None or file.hold_reason or file.duplicate_of is not None
                or file.index in blocked or file.path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".heic", ".heif"}):
            continue
        try:
            check_source(file)
            info = _read_exif(file.path)
            check_source(file)
        except (OSError, ValueError, struct.error):
            continue
        if info is None:
            continue
        lat, lon, shot = info
        city = _city(lat, lon)
        if city is None or shot is None:
            continue
        owner = _owner_root(file.path, roots, study.root)
        buckets[(owner, city)].append((shot, file))

    for (root, city), entries in sorted(buckets.items(), key=lambda row: (str(row[0][0]).casefold(), row[0][1])):
        stop()
        entries.sort(key=lambda row: (row[0], str(row[1].path).casefold()))
        runs = []
        start = end = 0
        while start < len(entries):
            while end < len(entries) and entries[end][0] - entries[start][0] <= timedelta(days=MAX_TRIP_DAYS):
                end += 1
            if end - start >= MIN_UNIQUE:
                runs.append(entries[start:end])
                start = end
            else:
                # Retry the tail of an undersized window with a later start.
                start += 1
        for run in runs:
            members = [file for _, file in run]
            if len(members) < MIN_UNIQUE:
                continue
            title = f"{city} 사진"
            gid = str(uuid5(NAMESPACE_URL, "photo-location/" + str(root) + "/" + city + "/" + run[0][0].date().isoformat()))
            group = Group(gid, title, members, title_kind="location",
                          title_note="사진의 촬영 시각과 내장 위치정보로 찾은 지역",
                          new_parent=root)
            for file in members:
                file.group = group
                file.state = "위치별 정리"
                file.note = "같은 지역에서 7일 이내 촬영된 사진"
            study.groups.append(group)
