"""Build the Windows installer or MSIX stage from a Git checkout, Tauri v2 binary, Python embeddable ZIP, and Inno Setup 6.

    python packaging/build_windows.py --python-embed python-3.13.14-embed-amd64.zip \
        --iscc ISCC.exe --output dist

The version comes from desktop/package.json (and src-tauri/tauri.conf.json). Stage new application files before building.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PYTHON_SHA256 = "90b4e5b9898b72d744650524bff92377c367f44bd5fbd09e3148656c080ad907"


def unpack_runtime(archive, expected_hash, destination):
    with archive.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    if checksum != expected_hash:
        raise ValueError(f"Unexpected SHA-256 for {archive.name}: {checksum}")
    with ZipFile(archive) as source:
        source.extractall(destination)


def stage_application(stage):
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    for name in tracked.decode("utf-8").split("\0"):
        if not name:
            continue
        path = Path(name)
        module = path.parts[0] == "organizer" and path.parts[:2] != ("organizer", "legacy") and path.suffix == ".py"
        asset = path.parts[0] == "vendor" or name in {
            "desktop/assets/downloads.ico",
            "organizer/analysis/terms.json",
            "organizer/analysis/ocr_windows.ps1",
            "demo.zip",
            "icons/brand.png",
            "LICENSE",
            "THIRD_PARTY_LICENSES.md",
        }
        if module or asset:
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, target)


def resolve_tauri_exe(explicit: Path | None, build_if_missing: bool) -> Path:
    if explicit is not None:
        exe = explicit.resolve()
        if not exe.is_file():
            raise FileNotFoundError(f"Tauri executable not found: {exe}")
        return exe
    candidate = ROOT / "src-tauri" / "target" / "release" / "Filo.exe"
    if build_if_missing or not candidate.is_file():
        subprocess.run(
            ["cargo", "build", "--release", "--manifest-path", str(ROOT / "src-tauri" / "Cargo.toml")],
            cwd=ROOT,
            check=True,
        )
    if not candidate.is_file():
        raise FileNotFoundError(f"Expected built Tauri executable at {candidate}")
    return candidate


def populate_stage(stage: Path, tauri_exe: Path, python_embed: Path) -> str:
    stage_application(stage)
    package = json.loads((ROOT / "desktop" / "package.json").read_bytes())
    version = package["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"Expected a numeric release version, got {version}")
    shutil.copyfile(tauri_exe, stage / "Filo.exe")
    embedded = stage / "python"
    unpack_runtime(python_embed, PYTHON_SHA256, embedded)
    (embedded / "python313._pth").write_text("python313.zip\n.\n..\n", encoding="ascii")
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python-embed", required=True, type=Path, help="Official Python 3.13.14 AMD64 embeddable ZIP")
    parser.add_argument("--tauri-exe", type=Path, default=None, help="Pre-built Filo.exe from src-tauri/target/release")
    parser.add_argument("--rebuild-tauri", action="store_true", help="Force `cargo build --release` before staging")
    parser.add_argument("--webview2-bootstrapper", type=Path, default=None,
                        help="Optional MicrosoftEdgeWebview2Setup.exe to embed for Windows 10 systems without WebView2")
    parser.add_argument("--iscc", default="ISCC.exe", help="Inno Setup 6 compiler path or command on PATH")
    parser.add_argument("--msix-stage", type=Path, default=None,
                        help="If set, populate an MSIX staging directory (with Assets and AppxManifest.template.xml) instead of running Inno Setup")
    parser.add_argument("--output", required=True, type=Path, help="Directory for the setup executable")
    args = parser.parse_args()

    tauri_exe = resolve_tauri_exe(args.tauri_exe, args.rebuild_tauri)

    if args.msix_stage is not None:
        msix_stage = args.msix_stage.resolve()
        if msix_stage.exists():
            shutil.rmtree(msix_stage)
        msix_stage.mkdir(parents=True, exist_ok=True)
        version = populate_stage(msix_stage, tauri_exe, args.python_embed)
        shutil.copytree(ROOT / "packaging" / "msix" / "Assets", msix_stage / "Assets")
        shutil.copyfile(ROOT / "packaging" / "msix" / "AppxManifest.template.xml", msix_stage / "AppxManifest.xml")
        print(f"MSIX stage ready ({version}): {msix_stage}")
        return

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix="installer-build-") as temporary:
        stage = Path(temporary)
        version = populate_stage(stage, tauri_exe, args.python_embed)
        iscc_cmd = [args.iscc, "/Qp", f"/DAppVersion={version}", f"/DStage={stage}", f"/O{output}"]
        if args.webview2_bootstrapper is not None:
            bootstrapper = args.webview2_bootstrapper.resolve()
            if not bootstrapper.is_file():
                raise FileNotFoundError(f"WebView2 bootstrapper not found: {bootstrapper}")
            iscc_cmd.append(f"/DWebView2Bootstrapper={bootstrapper}")
        iscc_cmd.append(str(ROOT / "packaging" / "windows.iss"))
        subprocess.run(iscc_cmd, check=True)
    installer = output / f"Filo-{version}-Setup-x64.exe"
    with installer.open("rb") as stream:
        print(f"{installer}\nSHA-256 {hashlib.file_digest(stream, 'sha256').hexdigest()}")


if __name__ == "__main__":
    main()
