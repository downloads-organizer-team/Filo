"""Generate Microsoft Store / MSIX visual assets including unplated taskbar icons.

Why unplated assets are required:
Windows 10/11 wraps MSIX `Square44x44Logo.png` in a solid accent-colored (blue)
backplate on the taskbar and Start menu app list unless the package includes
`targetsize-*_altform-unplated.png` and `targetsize-*_altform-lightunplated.png`
assets indexed into `resources.pri` via `MakePri.exe`.

Usage:
    python -B -X utf8 packaging/msix/render_store_assets.py
"""
from pathlib import Path
from PIL import Image


ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent / "Assets"
LIGHT_SRC = ROOT / "icons" / "3x" / "brand.png"
DARK_SRC = ROOT / "icons" / "3x" / "brand-dark.png"


def load_trimmed(path: Path) -> Image.Image:
    """Load RGBA icon and trim excess outer transparent margin."""
    im = Image.open(path).convert("RGBA")
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    return im


def fit_square(src: Image.Image, size: int, padding_ratio: float = 0.0) -> Image.Image:
    """Render src centered onto a transparent size x size RGBA canvas."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pad = round(size * padding_ratio)
    inner = max(1, size - pad * 2)
    resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
    offset = (size - inner) // 2
    canvas.alpha_composite(resized, (offset, offset))
    return canvas


def fit_wide(src: Image.Image, width: int, height: int) -> Image.Image:
    """Render src centered onto a transparent wide tile canvas."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    inner = round(height * 0.68)
    resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
    canvas.alpha_composite(resized, ((width - inner) // 2, (height - inner) // 2))
    return canvas


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dark_icon = load_trimmed(DARK_SRC)
    light_icon = load_trimmed(LIGHT_SRC)

    # Store Logo (Partner Center / Microsoft Store listing)
    for name, size in [
        ("StoreLogo.png", 50),
        ("StoreLogo.scale-125.png", 63),
        ("StoreLogo.scale-150.png", 75),
        ("StoreLogo.scale-200.png", 100),
        ("StoreLogo.scale-400.png", 200),
    ]:
        fit_square(light_icon, size, padding_ratio=0.02).save(OUT_DIR / name)

    # Start menu medium & wide tiles (transparent canvas, BackgroundColor="transparent")
    for name, size in [
        ("Square150x150Logo.png", 150),
        ("Square150x150Logo.scale-200.png", 300),
    ]:
        fit_square(light_icon, size, padding_ratio=0.14).save(OUT_DIR / name)

    for name, w, h in [
        ("Wide310x150Logo.png", 310, 150),
        ("Wide310x150Logo.scale-200.png", 620, 300),
    ]:
        fit_wide(light_icon, w, h).save(OUT_DIR / name)

    # App list / Taskbar base scale assets
    for name, size in [
        ("Square44x44Logo.png", 44),
        ("Square44x44Logo.scale-125.png", 55),
        ("Square44x44Logo.scale-150.png", 66),
        ("Square44x44Logo.scale-200.png", 88),
        ("Square44x44Logo.scale-400.png", 176),
    ]:
        fit_square(dark_icon, size, padding_ratio=0.0).save(OUT_DIR / name)

    # Target-size & unplated variants (eliminates Windows blue #0078D4 taskbar plate!)
    for size in (16, 24, 32, 48, 256):
        fit_square(dark_icon, size, padding_ratio=0.0).save(
            OUT_DIR / f"Square44x44Logo.targetsize-{size}.png"
        )
        # Dark taskbar / default unplated
        fit_square(dark_icon, size, padding_ratio=0.0).save(
            OUT_DIR / f"Square44x44Logo.targetsize-{size}_altform-unplated.png"
        )
        # Light taskbar unplated
        fit_square(light_icon, size, padding_ratio=0.0).save(
            OUT_DIR / f"Square44x44Logo.targetsize-{size}_altform-lightunplated.png"
        )

    files = sorted(p.name for p in OUT_DIR.glob("*.png"))
    print(f"Generated {len(files)} MSIX store icon assets in {OUT_DIR}")


if __name__ == "__main__":
    main()
