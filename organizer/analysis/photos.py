"""Camera photos taken together belong together: an outing, a meeting, a whiteboard.

Phones and cameras write the moment of capture (and often the place) into the JPEG
file itself (EXIF). File names such as IMG_1234.jpg or 1700000000000.jpg say nothing,
and the file time only says when the photo was copied. This module reads that capture
record without extra libraries and forms *events*: photos whose capture times follow
one another within PHOTO_GAP, and whose places, when both are known, are within
PHOTO_DISTANCE_KM. A lone photo is not an event.
"""
from datetime import datetime
from math import asin, cos, radians, sin, sqrt
import struct

PHOTO_EXT = {"jpg", "jpeg", "jpe", "tif", "tiff", "heic", "heif"}
PHOTO_GAP = 3 * 3600          # a pause of more than three hours starts a new event
PHOTO_SPAN = 18 * 3600        # one event never stretches beyond most of a day
PHOTO_DISTANCE_KM = 5.0
READ_LIMIT = 256 * 1024       # EXIF lives at the start of the file


def _rational(data, offset, endian):
    num, den = struct.unpack(endian + "II", data[offset:offset + 8])
    return num / den if den else 0.0


def _ifd(data, offset, endian):
    """Yield (tag, type, count, value-or-offset bytes) of one TIFF directory."""
    if offset < 0 or offset + 2 > len(data):
        return
    (count,) = struct.unpack(endian + "H", data[offset:offset + 2])
    for k in range(min(count, 512)):
        at = offset + 2 + 12 * k
        if at + 12 > len(data):
            return
        tag, kind, n = struct.unpack(endian + "HHI", data[at:at + 8])
        yield tag, kind, n, at + 8


def _ascii(data, kind, n, field, endian):
    if kind != 2:
        return ""
    if n <= 4:
        raw = data[field:field + n]
    else:
        (pointer,) = struct.unpack(endian + "I", data[field:field + 4])
        raw = data[pointer:pointer + n]
    return raw.split(b"\0", 1)[0].decode("ascii", errors="ignore").strip()


def _pointer(data, field, endian):
    return struct.unpack(endian + "I", data[field:field + 4])[0]


def parse_tiff(data):
    """Return dict(taken=str, offset=str, make=str, model=str, gps=(lat, lon)) from a TIFF/EXIF block."""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        return {}
    endian = "<" if data[:2] == b"II" else ">"
    if struct.unpack(endian + "H", data[2:4])[0] != 42:
        return {}
    info = {}
    exif_at = gps_at = None
    for tag, kind, n, field in _ifd(data, _pointer(data, 4, endian), endian):
        if tag == 0x010F:
            info["make"] = _ascii(data, kind, n, field, endian)
        elif tag == 0x0110:
            info["model"] = _ascii(data, kind, n, field, endian)
        elif tag == 0x0132:
            info.setdefault("taken", _ascii(data, kind, n, field, endian))
        elif tag == 0x8769:
            exif_at = _pointer(data, field, endian)
        elif tag == 0x8825:
            gps_at = _pointer(data, field, endian)
    if exif_at:
        for tag, kind, n, field in _ifd(data, exif_at, endian):
            if tag == 0x9003:  # DateTimeOriginal: the moment of capture
                info["taken"] = _ascii(data, kind, n, field, endian) or info.get("taken", "")
            elif tag == 0x9011:
                info["offset"] = _ascii(data, kind, n, field, endian)
    if gps_at:
        refs, values = {}, {}
        for tag, kind, n, field in _ifd(data, gps_at, endian):
            if tag in (1, 3):
                refs[tag] = _ascii(data, kind, n, field, endian)
            elif tag in (2, 4) and kind == 5 and n == 3:
                pointer = _pointer(data, field, endian)
                try:
                    d, m, s = (_rational(data, pointer + 8 * k, endian) for k in range(3))
                except struct.error:
                    continue
                values[tag] = d + m / 60 + s / 3600
        if 2 in values and 4 in values:
            lat = values[2] * (-1 if refs.get(1, "N").upper() == "S" else 1)
            lon = values[4] * (-1 if refs.get(3, "E").upper() == "W" else 1)
            if (lat, lon) != (0.0, 0.0) and -90 <= lat <= 90 and -180 <= lon <= 180:
                info["gps"] = (lat, lon)
    return info


def exif_block(data):
    """Find the EXIF TIFF block in JPEG, TIFF or HEIF bytes."""
    if data[:2] == b"\xff\xd8":
        at = 2
        while at + 4 <= len(data) and data[at] == 0xFF:
            marker = data[at + 1]
            if marker in (0xD9, 0xDA):
                break
            (size,) = struct.unpack(">H", data[at + 2:at + 4])
            if marker == 0xE1 and data[at + 4:at + 10] == b"Exif\0\0":
                return data[at + 10:at + 2 + size]
            at += 2 + size
        return b""
    if data[:2] in (b"II", b"MM"):
        return data
    # HEIF keeps EXIF in an item whose payload starts with a 4-byte offset and "Exif\0\0".
    found = data.find(b"Exif\0\0")
    if found >= 0 and data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1", b"ftypheif"):
        return data[found + 6:]
    return b""


def taken_time(text):
    try:
        return datetime.strptime(text[:19], "%Y:%m:%d %H:%M:%S").timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def read(f):
    """Fill f.taken, f.gps and f.camera from the photo's own capture record."""
    if f.ext not in PHOTO_EXT or f.offline or f.size < 1024:
        return
    try:
        with f.path.open("rb") as stream:
            data = stream.read(READ_LIMIT)
        info = parse_tiff(exif_block(data))
    except (OSError, struct.error, ValueError):
        return
    f.taken = taken_time(info.get("taken", ""))
    if f.taken is None:
        return
    f.gps = info.get("gps")
    f.camera = " ".join(x for x in (info.get("make", ""), info.get("model", "")) if x)


def distance_km(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * asin(min(1, sqrt(h)))


def events(files):
    """Event id per file (None outside an event of two or more photos)."""
    result = [None] * len(files)
    photos = sorted((f for f in files if getattr(f, "taken", None) is not None and not f.hold_reason),
                    key=lambda f: (f.taken, f.index))
    run = []

    def close():
        if len(run) >= 2:
            event = min(f.index for f in run)
            for f in run:
                result[f.index] = event

    for f in photos:
        if run:
            previous = run[-1]
            places = [p.gps for p in run if p.gps]
            far = f.gps is not None and any(distance_km(f.gps, p) > PHOTO_DISTANCE_KM for p in places[-3:])
            if f.taken - previous.taken > PHOTO_GAP or f.taken - run[0].taken > PHOTO_SPAN or far:
                close()
                run = []
        run.append(f)
    close()
    return result


def title(members):
    days = sorted({datetime.fromtimestamp(f.taken).date() for f in members})
    first, last = days[0], days[-1]
    label = f"{first:%Y-%m-%d}" if first == last else f"{first:%Y-%m-%d}~{last:%m-%d}"
    placed = sum(1 for f in members if f.gps)
    note = "사진 속 촬영 기록 · 3시간 이내 간격으로 이어서 찍은 사진"
    if placed >= 2:
        note += " · 촬영 위치 5km 이내"
    return f"{label} 사진", note
