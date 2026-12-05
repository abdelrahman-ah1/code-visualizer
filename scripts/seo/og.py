"""Regenerate the RunSight link-preview and icon images in frontend/public/brand.

Run by .github/workflows/seo-assets.yml, which then deletes both files.
Needs Pillow, ImageMagick and network access for the brand font.
"""

import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "frontend" / "public" / "brand"
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/spacegrotesk/SpaceGrotesk%5Bwght%5D.ttf"
RSVG = shutil.which("rsvg-convert")
IM = shutil.which("magick") or shutil.which("convert")

BG, INK, MUTED, SIGNAL, LINE = (246, 247, 249), (21, 24, 29), (85, 94, 107), (234, 164, 34), (213, 218, 225)


def raster(svg: Path, width: int, out: Path) -> None:
    # librsvg first: it honours the mask in the logo, which ImageMagick's own renderer does not.
    if RSVG:
        subprocess.run([RSVG, "-w", str(width), "-o", str(out), str(svg)], check=True)
    else:
        subprocess.run([IM, "-background", "none", "-density", "480", str(svg), "-resize", f"{width}x", str(out)], check=True)


def load_font(path: Path, size: int, weight=None):
    font = ImageFont.truetype(str(path), size)
    if weight is not None:
        try:
            font.set_variation_by_axes([weight])
        except Exception:
            pass
    return font


def main() -> None:
    work = Path(tempfile.mkdtemp())
    font_file = work / "space-grotesk.ttf"
    urllib.request.urlretrieve(FONT_URL, font_file)

    # The logo SVG sets its wordmark in Space Grotesk, so librsvg needs the font installed.
    fonts = Path.home() / ".fonts"
    fonts.mkdir(exist_ok=True)
    shutil.copy(font_file, fonts / "SpaceGrotesk.ttf")
    if shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f", str(fonts)], check=False)

    logo_png, icon_png = work / "logo.png", work / "icon.png"
    raster(BRAND / "runsight-logo.svg", 900, logo_png)
    raster(BRAND / "runsight-icon.svg", 256, icon_png)

    # Link preview: 1200x630, the size chat apps and social cards expect.
    img = Image.new("RGB", (1200, 630), BG)
    draw = ImageDraw.Draw(img)
    logo = Image.open(logo_png).convert("RGBA")
    lw = 320
    logo = logo.resize((lw, round(logo.height * lw / logo.width)), Image.LANCZOS)
    img.paste(logo, (80, 64), logo)
    draw.rectangle([80, 210, 144, 215], fill=SIGNAL)

    head = load_font(font_file, 54, 600)
    body = load_font(font_file, 28, 400)
    small = load_font(font_file, 26, 500)

    for i, line in enumerate(["See what your code does to memory,", "one line at a time."]):
        draw.text((80, 250 + 66 * i), line, font=head, fill=INK)
    for i, line in enumerate([
        "Record a Python or C++ program once, then step through it",
        "forwards and backwards: every variable, object and pointer",
        "drawn where it lives. Replaying never runs your code again.",
    ]):
        draw.text((80, 400 + 40 * i), line, font=body, fill=MUTED)
    draw.line([80, 545, 1120, 545], fill=LINE, width=2)
    draw.text((80, 566), "runsight.tech", font=small, fill=INK)
    draw.text((1120, 566), "Python and C++", font=small, fill=MUTED, anchor="ra")
    img.save(BRAND / "og.png", optimize=True)

    # iOS home-screen icon: the mark on the brand background, 180x180.
    icon = Image.open(icon_png).convert("RGBA")
    tile = Image.new("RGB", (180, 180), BG)
    sized = icon.resize((132, 132), Image.LANCZOS)
    tile.paste(sized, (24, 24), sized)
    tile.save(BRAND / "apple-touch-icon.png", optimize=True)

    # Legacy /favicon.ico for readers that ask for it by name.
    ico = Image.new("RGB", (256, 256), BG)
    big = icon.resize((200, 200), Image.LANCZOS)
    ico.paste(big, (28, 28), big)
    ico.save(ROOT / "frontend" / "public" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], optimize=True)

    for path in ("og.png", "apple-touch-icon.png"):
        print(path, (BRAND / path).stat().st_size, "bytes")
    print("favicon.ico", (ROOT / "frontend" / "public" / "favicon.ico").stat().st_size, "bytes")


if __name__ == "__main__":
    main()
