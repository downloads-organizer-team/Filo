"""Site-agnostic URL structural similarity and corpus DF specificity."""
from collections import Counter
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlsplit


GENERIC_LANDING_PATHS = {
    "", "/", "/index", "/index.html", "/index.htm", "/home", "/main", "/search",
    "/mail", "/mail/u/0", "/mail/u/1", "/drive", "/drive/my-drive", "/drive/u/0/my-drive",
    "/my", "/chat", "/c", "/downloads", "/download", "/files",
}

NOISE_QUERY_KEYS = {
    "viewid", "token", "auth", "sig", "signature", "expires", "exp", "fbclid", "gclid",
    "t", "ts", "timestamp", "nonce", "state", "download", "dl", "ref", "source",
    "disposition", "response-content-disposition", "x-amz-signature", "x-amz-credential",
    "x-amz-date", "x-amz-expires", "x-amz-signedheaders", "x-amz-security-token",
}

PATH_QUERY_KEYS = {"id", "path", "folder", "dir", "prefix", "root"}


@dataclass(frozen=True)
class UrlOrigin:
    host: str
    path_segments: tuple[str, ...]
    query_items: frozenset[tuple[str, str]]
    exact_key: tuple[str, tuple[str, ...], frozenset[tuple[str, str]]] | None


def _clean_segments(raw_path: str) -> tuple[str, ...]:
    decoded = unquote(raw_path or "")
    parts = [seg.strip().casefold() for seg in decoded.split("/") if seg.strip()]
    # Drop terminal filename-like segment when it has a dot extension (e.g. /files/report.pdf)
    if parts and "." in parts[-1] and len(parts[-1].rsplit(".", 1)[-1]) <= 6:
        parts = parts[:-1]
    return tuple(parts)


def parse_url_origin(url: str, fallback_host: str = "") -> UrlOrigin | None:
    """Parse any HTTP/HTTPS URL into (host, path_segments, query_items, exact_key) without site hardcoding."""
    if url:
        try:
            parsed = urlsplit(url)
            if parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username:
                host = parsed.netloc.casefold()
                norm_path = parsed.path.rstrip("/")
                segs = list(_clean_segments(norm_path))
                q_items: set[tuple[str, str]] = set()
                for k, v in parse_qsl(parsed.query, keep_blank_values=False):
                    lk = k.casefold()
                    if lk in NOISE_QUERY_KEYS or lk.startswith("utm_"):
                        continue
                    dv = unquote(v).strip()
                    if not dv:
                        continue
                    if lk in PATH_QUERY_KEYS and "/" in dv:
                        segs.extend(_clean_segments(dv))
                    else:
                        q_items.add((lk, dv.casefold()[:160]))
                path_tuple = tuple(segs)
                qf = frozenset(q_items)
                is_generic = (
                    (norm_path.casefold() in GENERIC_LANDING_PATHS and not qf and len(path_tuple) <= 1)
                    or (not path_tuple and not qf)
                )
                exact = None if is_generic else (host, path_tuple, qf)
                return UrlOrigin(host=host, path_segments=path_tuple, query_items=qf, exact_key=exact)
        except ValueError:
            pass
    if fallback_host:
        return UrlOrigin(host=fallback_host.casefold(), path_segments=(), query_items=frozenset(), exact_key=None)
    return None


def specificity(df: int, total_files: int) -> float:
    """Downweight catch-all bulk URLs (high DF) while keeping specific project/board pages high."""
    if df <= 0:
        return 0.0
    n = max(1, total_files)
    return max(0.15, min(1.0, 1.0 - max(0, df - 20) / max(1.0, 0.15 * n)))


class UrlIndex:
    """Precomputed corpus URL origins, prefix/exact DFs, and structural similarity lookup."""

    def __init__(self, files):
        self.total = len(files)
        self.origins: list[UrlOrigin | None] = []
        self.exact_df: Counter = Counter()
        self.prefix_df: Counter = Counter()
        self._exact_spec: list[float] = []
        self._rel_cache: dict[tuple[int, int], tuple[float, bool, bool]] = {}
        interned: dict[UrlOrigin, UrlOrigin] = {}

        for f in files:
            origin = parse_url_origin(f.download.source_page)
            if origin is None or origin.exact_key is None:
                fallback = parse_url_origin(f.download.url, f.host)
                if origin is None:
                    origin = fallback
                elif fallback is not None and fallback.exact_key is not None and fallback.host == origin.host:
                    origin = fallback
            if origin is not None:
                origin = interned.setdefault(origin, origin)
            self.origins.append(origin)
            if origin is None:
                continue
            if origin.exact_key is not None:
                self.exact_df[origin.exact_key] += 1
            for k in range(2, len(origin.path_segments) + 1):
                self.prefix_df[(origin.host, origin.path_segments[:k])] += 1

        for origin in self.origins:
            if origin is None or origin.exact_key is None:
                self._exact_spec.append(0.0)
            else:
                self._exact_spec.append(specificity(self.exact_df[origin.exact_key], self.total))

    def exact_specificity(self, i: int) -> float:
        return self._exact_spec[i]

    def relation(self, i: int, j: int) -> tuple[float, bool, bool]:
        """Return (url_sim in [0,1], host_conflict, page_conflict)."""
        a, b = self.origins[i], self.origins[j]
        if a is None or b is None:
            return 0.0, False, False
        if a is b:
            return (self._exact_spec[i], False, False) if a.exact_key is not None else (0.10, False, False)
        if a.host != b.host:
            return (0.0, True, False) if (a.host and b.host) else (0.0, False, False)

        ia, ib = id(a), id(b)
        cache_key = (ia, ib) if ia < ib else (ib, ia)
        cached = self._rel_cache.get(cache_key)
        if cached is not None:
            return cached

        # Common path prefix length
        pa, pb = a.path_segments, b.path_segments
        common = 0
        for sa, sb in zip(pa, pb):
            if sa == sb:
                common += 1
            else:
                break

        shared_q = a.query_items & b.query_items
        union_q = a.query_items | b.query_items
        q_jacc = (len(shared_q) / len(union_q)) if union_q else 0.0

        if common >= 2 or (common >= 1 and shared_q):
            max_len = max(len(pa), len(pb), 1)
            base = min(0.85, 0.70 * (common / max_len) + 0.20 * q_jacc)
            spec = specificity(self.prefix_df[(a.host, pa[:common])], self.total) if common >= 2 else 0.70
            res = (round(base * spec, 4), False, False)
        elif (a.exact_key is not None and b.exact_key is not None
              and self._exact_spec[i] >= 0.65 and self._exact_spec[j] >= 0.65):
            res = (0.0, False, True)
        else:
            res = (0.10, False, False)
        self._rel_cache[cache_key] = res
        return res
