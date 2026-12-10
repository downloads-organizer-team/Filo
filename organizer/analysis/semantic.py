"""Optional on-device meaning similarity between file-name topics.

A small multilingual embedding model (multilingual-e5-small fine-tuned for Korean,
int8 ONNX, about 120 MB) turns the topic part of a file name into a vector, so that
"네트워크 보안 1주차" and "network_security_lab1" can meet although they share no
spelling. Nothing leaves the computer.

The model is only a supporting signal. Names are reduced to their topic first, so
two different courses' "과제 2" files do not look alike, and only cosines at or above
THRESHOLD count. On the project's evaluation pairs no different-task pair reached it.
Without numpy, onnxruntime, tokenizers or the model files the feature turns itself off.
"""
from base64 import b64decode, b64encode
import json
import re
import unicodedata

from organizer import APP_ROOT

MODEL_NAME = "multilingual-e5-small-ko-v2"
MODEL_FILE = "model_quantized.onnx"
TOKENIZER_FILE = "tokenizer.json"
THRESHOLD = 0.70
BATCH = 64
MAX_TOKENS = 48

EN_ROLES = frozenset("""hw homework assignment assign lab report summary solution solutions slides slide demo
proposal final midterm exam quiz notes note draft lecture lec week chapter ch project proj paper writeup review
presentation ppt template form copy v ver version setup install installer""".split())
KO_ROLES = frozenset("""과제 숙제 보고서 발표 발표자료 자료 중간 기말 중간고사 기말고사 시험 족보 정리 요약 명세 풀이 답안 제출 초안
최종 양식 신청서 안내 결과 제안서 계획서 회의록 주차 차시 강의 실습 내용 주 회차 교시""".split())


def model_dirs():
    from organizer.files import storage
    return [APP_ROOT / "models" / MODEL_NAME, storage.HOME / "Models" / MODEL_NAME]


def model_dir():
    for folder in model_dirs():
        if (folder / MODEL_FILE).is_file() and (folder / TOKENIZER_FILE).is_file():
            return folder
    return None


def status():
    """(ready, message) for the settings screen."""
    from organizer.analysis import semantic_pack as pack
    pack.activate()
    missing = f"설정에서 AI 팩({pack.SIZE_LABEL})을 받으면 쓸 수 있습니다." if pack.supported() else \
        "AI 모델을 쓰려면 pip install -r requirements-ai.txt와 모델 파일이 필요합니다."
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:
        return False, missing
    if model_dir() is None:
        return False, missing
    return True, "PC 안에서 동작하는 AI 모델로 뜻이 같은 파일명을 연결합니다."


def topic_text(f):
    """The topic words of a file name, without roles, numbers or versions."""
    from organizer.analysis.features import GENERIC, ROLES, SERIES, VERSION
    STOPWORDS = frozenset("a an the and or of in on at to for from by with into via vs about as is are be "
                          "this that these those its it our your we you i my".split())

    def split_markers(text):
        return re.sub(r"(?<!\d)(\d{1,2})\s*주(?=\d)", r"\1주 ", text)
    stem = unicodedata.normalize("NFKC", f.path.stem).casefold()
    stem = SERIES.sub(" ", split_markers(VERSION.sub(" ", stem)))
    stem = re.sub(r"\d+\s*(?:차시|회차|교시)", " ", stem)
    roles = KO_ROLES | {x for x in ROLES | GENERIC if re.fullmatch("[가-힣]+", x)}
    kept = []
    for word in re.findall(r"[a-z]+|[가-힣]+", stem):
        if word in EN_ROLES or word in STOPWORDS or word in roles:
            continue
        # "머신러닝중간고사", "캡스톤디자인중간발표": strip trailing roles, keeping the topic.
        stripped = True
        while stripped:
            stripped = False
            for role in sorted(roles, key=len, reverse=True):
                if word.endswith(role) and len(word) - len(role) >= 2:
                    word = word[:-len(role)]
                    stripped = True
                    break
        if word not in roles:
            kept.append(word)
    text = " ".join(kept)
    return text if len(text.replace(" ", "")) >= 2 else ""


class Embedder:
    _instance = None

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls(model_dir())
        return cls._instance

    def __init__(self, folder):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(folder / TOKENIZER_FILE))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def __call__(self, texts):
        np = self.np
        encoded = self.tokenizer.encode_batch(["query: " + t for t in texts])
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = self.session.run(None, feed)[0]
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(1) / weights.sum(1)
        return pooled / np.linalg.norm(pooled, axis=1, keepdims=True)


def _cache_path():
    from organizer.files import storage
    return storage.HOME / "Models" / f"cache-{MODEL_NAME}.json"


def _load_cache(np):
    try:
        raw = json.loads(_cache_path().read_text(encoding="utf-8"))
        return {k: np.frombuffer(b64decode(v), dtype=np.float16).astype(np.float32) for k, v in raw.items()}
    except (OSError, ValueError, TypeError):
        return {}


def _save_cache(cache, np):
    from organizer.files import storage
    try:
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.save(path, {k: b64encode(v.astype(np.float16).tobytes()).decode() for k, v in cache.items()})
    except OSError:
        pass  # The cache only saves time.


def vectors(study, stop=lambda: None, report=lambda text: None):
    """One unit vector per file, or None where the name has no usable topic."""
    result = [None] * len(study.files)
    ready, _ = status()
    if not ready:
        return result
    try:
        embed = Embedder.get()
    except Exception:
        return result  # A broken model must never stop the analysis.
    np = embed.np
    texts = {}
    for f, opaque in zip(study.files, study.opaque_formats):
        if f.hold_reason or getattr(f, "app", "") or opaque:
            continue
        text = topic_text(f)
        if text:
            texts[f.index] = text
    cache = _load_cache(np)
    missing = sorted({t for t in texts.values() if t not in cache})
    if missing:
        report("AI 모델로 파일명 뜻 비교 중")
    try:
        for start in range(0, len(missing), BATCH):
            stop()
            chunk = missing[start:start + BATCH]
            for text, vector in zip(chunk, embed(chunk)):
                cache[text] = vector
    except InterruptedError:
        raise
    except Exception:
        return result
    if missing:
        _save_cache(cache, np)
    for index, text in texts.items():
        result[index] = cache[text]
    return result


NAME_FLOOR = 0.75   # A name must sit close to the group's overall meaning.
NAME_MARGIN = 0.05  # Within this margin a Korean topic is preferred.


def _spelling(text, members):
    """Restore each topic word's spelling from the original names ("RSA", not "rsa")."""
    words = []
    for word in text.split():
        found = next((m.group() for f in members
                      if (m := re.search(re.escape(word), unicodedata.normalize("NFKC", f.path.stem), re.I))), word)
        words.append(found)
    return " ".join(words)


def representative(study, members):
    """The member topic closest to the group's average meaning, or None.

    Used only when the names share no common word, so the group would otherwise get a
    stitched name such as "capstone · demo". It picks one of the members' own topics;
    it never invents a word.
    """
    vectors_ = getattr(study, "semantic_vectors", None)
    if not vectors_:
        return None
    import numpy as np
    topics = {}
    for f in members:
        vector = vectors_[f.index]
        if vector is not None:
            topics.setdefault(topic_text(f), []).append(vector)
    if len(topics) < 2:
        return None
    # One vote per distinct topic: "capstone" twice should not outvote "캡스톤디자인".
    centre = np.stack([group[0] for group in topics.values()]).mean(0)
    centre /= np.linalg.norm(centre)
    scores = {text: float(group[0] @ centre) for text, group in topics.items()}
    best = max(scores.values())
    if best < NAME_FLOOR:
        return None
    close = [t for t, s in scores.items() if s >= best - NAME_MARGIN]
    pick = max(close, key=lambda t: (bool(re.search("[가-힣]", t)), len(topics[t]), scores[t], -len(t)))
    return _spelling(pick, members)


def strong_pairs(vectors_, topics=None):
    """{(i, j): cosine} for i > j with cosine >= THRESHOLD, from one matrix product.

    Pairs whose topics already share a word are skipped: the spelling engine judges
    those, and the model rates "시스템 보안" and "네트워크 보안" alike only because of
    the shared "보안". The model is for names with no word in common.
    """
    present = [i for i, v in enumerate(vectors_) if v is not None]
    if len(present) < 2:
        return {}
    import numpy as np
    matrix = np.stack([vectors_[i] for i in present])
    cosines = matrix @ matrix.T
    rows, cols = np.nonzero(np.triu(cosines >= THRESHOLD, 1))
    words = [set(t.split()) for t in topics] if topics else None
    return {(max(present[r], present[c]), min(present[r], present[c])): float(cosines[r, c])
            for r, c in zip(rows, cols)
            if not words or not (words[present[r]] & words[present[c]])}


def topics(study):
    return [topic_text(f) for f in study.files]
