"""Generate Afterglow's branded application icon & installer bitmaps (DEV tool, needs Pillow).

Derived from the Afterglow crescent mark in C/ui/host.html and the warm dark
cinema horizon glow in AfterglowIdleScreen.shader.

Outputs:
  C/ui/afterglow.ico              Multi-size Windows app/installer/favicon icon (16..256 px)
  C/ui/afterglow-icon.svg         Crisp vector badge for Linux .desktop entry & web
  Install/afterglow-wizard.bmp    Inno Setup sidebar banner (164x314)
  Install/afterglow-wizard-small.bmp  Inno Setup header mark (55x55)
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def render_badge(size: int) -> Image.Image:
    ss = 1024
    im = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    px = im.load()

    # Rounded dark obsidian tile with warm peach horizon afterglow
    pad = int(ss * 0.04)
    rad = int(ss * 0.22)
    mask = Image.new("L", (ss, ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, ss - pad, ss - pad), radius=rad, fill=255)
    mpx = mask.load()

    for y in range(ss):
        ny = y / ss
        for x in range(ss):
            a = mpx[x, y]
            if a == 0:
                continue
            nx = x / ss
            dx = (nx - 0.5) * 1.15
            dy = (ny - 0.80) * 1.25
            glow = pow(max(0.0, 1.0 - min(1.0, (dx * dx + dy * dy) * 1.35)), 2.2) * 0.34
            r = int(min(255, (0.0863 + 1.0 * glow) * 255))
            g = int(min(255, (0.0706 + 0.671 * glow) * 255))
            b = int(min(255, (0.1137 + 0.529 * glow) * 255))
            px[x, y] = (r, g, b, a)

    # Subtle luminous border
    rim = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(
        (pad + 4, pad + 4, ss - pad - 4, ss - pad - 4),
        radius=rad - 4,
        outline=(255, 224, 200, 44),
        width=8,
    )
    im = Image.alpha_composite(im, rim)

    # Crisp peach crescent moon
    moon = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    md = ImageDraw.Draw(moon)
    cx, cy, r_main = ss * 0.49, ss * 0.51, ss * 0.285
    md.ellipse((cx - r_main, cy - r_main, cx + r_main, cy + r_main), fill=(255, 193, 148, 255))

    # Carve inner eclipse cleanly using alpha mask
    ec_mask = Image.new("L", (ss, ss), 255)
    ed = ImageDraw.Draw(ec_mask)
    ex, ey, r_cut = ss * 0.605, ss * 0.415, ss * 0.245
    ed.ellipse((ex - r_cut, ey - r_cut, ex + r_cut, ey + r_cut), fill=0)
    _, _, _, ma = moon.split()
    from PIL import ImageChops
    combined_alpha = ImageChops.multiply(ma, ec_mask)
    moon.putalpha(combined_alpha)

    im = Image.alpha_composite(im, moon)
    if size != ss:
        im = im.resize((size, size), Image.LANCZOS)
    return im


def render_wizard_banner(w: int, h: int, with_mark: bool = True) -> Image.Image:
    im = Image.new("RGB", (w, h), (22, 18, 29))
    px = im.load()
    for y in range(h):
        ny = y / max(1, h)
        for x in range(w):
            nx = x / max(1, w)
            dx = (nx - 0.5) * 1.4
            dy = (ny - 0.72) * 1.15
            glow = pow(max(0.0, 1.0 - min(1.0, (dx * dx + dy * dy) * 1.25)), 2.2) * 0.36
            r = int(min(255, (0.0863 + 1.0 * glow) * 255))
            g = int(min(255, (0.0706 + 0.671 * glow) * 255))
            b = int(min(255, (0.1137 + 0.529 * glow) * 255))
            px[x, y] = (r, g, b)
    if with_mark:
        mark_size = int(min(w, h) * 0.62)
        badge = render_badge(mark_size)
        im.paste(badge, ((w - mark_size) // 2, int(h * 0.16) if h > w else (h - mark_size) // 2), badge)
    return im


SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <radialGradient id="agGlow" cx="50%" cy="78%" r="72%">
      <stop offset="0%" stop-color="#ffab87" stop-opacity="0.34"/>
      <stop offset="65%" stop-color="#1e1729" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="#16121d" stop-opacity="1"/>
    </radialGradient>
    <mask id="agMoon">
      <rect width="128" height="128" fill="white"/>
      <circle cx="77.4" cy="53.1" r="31.4" fill="black"/>
    </mask>
  </defs>
  <rect x="5" y="5" width="118" height="118" rx="28" fill="#16121d"/>
  <rect x="5" y="5" width="118" height="118" rx="28" fill="url(#agGlow)" stroke="#ffe0c8" stroke-opacity="0.18" stroke-width="2"/>
  <circle cx="62.7" cy="65.3" r="36.5" fill="#ffc194" mask="url(#agMoon)"/>
</svg>
"""


def main():
    base = render_badge(256)
    ico_path = ROOT / "C/ui/afterglow.ico"
    base.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    svg_path = ROOT / "C/ui/afterglow-icon.svg"
    svg_path.write_text(SVG, encoding="utf-8")

    wiz = render_wizard_banner(164, 314, with_mark=True)
    wiz.save(ROOT / "Install/afterglow-wizard.bmp", format="BMP")

    wiz_sm = render_badge(55)
    bg_sm = Image.new("RGB", (55, 55), (245, 245, 248))
    bg_sm.paste(wiz_sm, (0, 0), wiz_sm)
    bg_sm.save(ROOT / "Install/afterglow-wizard-small.bmp", format="BMP")
    print("Generated brand assets:", ico_path, svg_path, ROOT / "Install/afterglow-wizard.bmp", ROOT / "Install/afterglow-wizard-small.bmp")


if __name__ == "__main__":
    main()
