"""Optional "PC 안 AI" pack, downloaded inside the app by people who want it.

The base installer stays small: it carries neither the embedding model nor numpy/onnxruntime/tokenizers.
This module fetches pinned files (checked by SHA-256) into the app's data folder:

    %LOCALAPPDATA%\\MoaFileReview\\Packs\\semantic\\py313\\   numpy, onnxruntime, tokenizers (Windows wheels)
    %LOCALAPPDATA%\\MoaFileReview\\Models\\multilingual-e5-small-ko-v2\\   model_quantized.onnx, tokenizer.json

Nothing is installed into the bundled Python; the pack folder is only added to sys.path when present.
Developers running from source can still use `pip install -r requirements-ai.txt` instead.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

PYTHON = (3, 13)
WHEELS = (
    ("numpy", "https://files.pythonhosted.org/packages/45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/numpy-2.5.5-cp313-cp313-win_amd64.whl",
     "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68", 12573354),
    ("onnxruntime", "https://files.pythonhosted.org/packages/6f/ee/a776ccc71ba54de3739c20c7c815d9695c55db1d08e2b3c621452676c23f/onnxruntime-1.32.0-cp313-cp313-win_amd64.whl",
     "c7f9aa98036ba2a47aa041a4a8c6d0a1f7bfe1bde44c131dcd15ce334f2f148d", 16697937),
    ("tokenizers", "https://files.pythonhosted.org/packages/d1/6c/24f074c9a0efb98e61b20aafe6b2641922d5db24e447d5d6daffd9e17555/tokenizers-0.23.3-cp310-abi3-win_amd64.whl",
     "1f0823bb00c5fdc98e487354d54dd55a03848d61a1a0bf29a68c77f24f3b26c3", 2872101),
)
# multilingual-e5-small-ko-v2, int8 ONNX (Apache-2.0), packaged on npm as @jee1/memento-embedding-e5-small-ko-v2.
MODEL = ("https://registry.npmjs.org/@jee1/memento-embedding-e5-small-ko-v2/-/memento-embedding-e5-small-ko-v2-1.0.0.tgz",
         "995fcc55e277dad361ccfa697e0fb4c7a997770409f38858822d9adede22fd0d", 81209918)
MODEL_MEMBERS = {
    "package/multilingual-e5-small-ko-v2/onnx/model_quantized.onnx": "model_quantized.onnx",
    "package/multilingual-e5-small-ko-v2/tokenizer.json": "tokenizer.json",
    "package/LICENSE": "LICENSE",
    "package/NOTICE": "NOTICE",
}
DOWNLOAD_BYTES = MODEL[2] + sum(w[3] for w in WHEELS)
SIZE_LABEL = f"약 {round(DOWNLOAD_BYTES / 1048576 / 5) * 5}MB"
DONE = ".complete"


def home():
    from organizer.files import storage
    return storage.HOME


def lib_dir():
    return home() / "Packs" / "semantic" / f"py{PYTHON[0]}{PYTHON[1]}"


def model_dir():
    from organizer.analysis.semantic import MODEL_NAME
    return home() / "Models" / MODEL_NAME


def supported():
    """The pinned wheels are for 64-bit Windows and the bundled Python 3.13."""
    return os.name == "nt" and sys.version_info[:2] == PYTHON and sys.maxsize > 2**32


def installed():
    return (lib_dir() / DONE).is_file()


def activate():
    """Make the downloaded libraries importable (no-op when the pack is absent)."""
    folder = lib_dir()
    if installed() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    return installed()


def _fetch(url, sha256, size, target, report, done, stop):
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "Filo"})
    with urllib.request.urlopen(request, timeout=60) as response, open(target, "wb") as out:
        while chunk := response.read(1 << 20):
            stop()
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            report(done)
    if digest.hexdigest() != sha256:
        raise ValueError(f"내려받은 파일이 손상되었습니다 ({Path(target).name}). 다시 시도하세요.")
    return done


def _unpack_wheel(wheel, destination):
    root = destination.resolve()
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if root not in target.parents and target != root:
                raise ValueError("팩 파일 경로가 올바르지 않습니다.")
        archive.extractall(destination)


def _unpack_model(archive, destination):
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tgz:
        for member in tgz.getmembers():
            name = MODEL_MEMBERS.get(member.name)
            if name and member.isfile():
                with tgz.extractfile(member) as source, open(destination / name, "wb") as out:
                    shutil.copyfileobj(source, out)
    missing = [n for n in MODEL_MEMBERS.values() if not (destination / n).is_file()]
    if missing:
        raise ValueError("AI 모델 파일을 풀지 못했습니다: " + ", ".join(missing))


def _check(folder):
    """Import the libraries in a fresh process so a missing Windows DLL cannot crash the app."""
    code = ("import sys;sys.path.insert(0,sys.argv[1]);"
            "import numpy,onnxruntime,tokenizers;print(onnxruntime.__version__)")
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    result = subprocess.run([sys.executable, "-I", "-c", code, str(folder)], capture_output=True,
                            text=True, timeout=120, creationflags=flags)
    return result.returncode == 0, (result.stderr or result.stdout).strip().splitlines()[-1:] or [""]


def _borrow_cpp_runtime(folder):
    """onnxruntime needs MSVCP140.dll; numpy's wheel ships one, so reuse it when Windows has none."""
    bundled = sorted((folder / "numpy.libs").glob("msvcp140-*.dll"))
    if bundled:
        shutil.copyfile(bundled[0], folder / "onnxruntime" / "capi" / "msvcp140.dll")
        return True
    return False


def install(report=lambda text: None, stop=lambda: None):
    """Download and set up the pack. Returns the new (ready, note) status."""
    if not supported():
        raise ValueError("AI 팩은 Windows용 Filo 설치본에서만 받을 수 있습니다. "
                         "소스에서 실행 중이면 pip install -r requirements-ai.txt를 쓰세요.")
    base = home() / "Packs" / "semantic"
    staging = base / "download"
    shutil.rmtree(staging, ignore_errors=True)
    (staging / "files").mkdir(parents=True)
    lib, model = staging / "lib", staging / "model"
    total = DOWNLOAD_BYTES
    done = 0

    def progress(now):
        report(f"AI 팩 받는 중 {now / 1048576:.0f} / {total / 1048576:.0f}MB")

    try:
        for name, url, sha256, size in WHEELS:
            wheel = staging / "files" / Path(url).name
            done = _fetch(url, sha256, size, wheel, progress, done, stop)
            _unpack_wheel(wheel, lib)
        archive = staging / "files" / "model.tgz"
        done = _fetch(*MODEL, archive, progress, done, stop)
        report("AI 팩 설치 중")
        _unpack_model(archive, model)
        ok, detail = _check(lib)
        if not ok and _borrow_cpp_runtime(lib):
            ok, detail = _check(lib)
        if not ok:
            raise RuntimeError("AI 팩을 불러오지 못했습니다. Microsoft Visual C++ 재배포 패키지(x64)를 설치한 뒤 "
                               f"다시 시도하세요. ({detail[0]})")
        (lib / DONE).write_text("ok", encoding="ascii")
        shutil.rmtree(lib_dir(), ignore_errors=True)
        lib_dir().parent.mkdir(parents=True, exist_ok=True)
        lib.rename(lib_dir())
        shutil.rmtree(model_dir(), ignore_errors=True)
        model_dir().parent.mkdir(parents=True, exist_ok=True)
        model.rename(model_dir())
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    activate()
    from organizer.analysis import semantic
    return semantic.status()

