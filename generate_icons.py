"""Generate crisp high-resolution PWA app icons for Gordon Growth Screener JP."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ICONS_DIR = Path(__file__).parent / "static" / "icons"


def render_master_icon(size: int = 1024) -> Image.Image:
    """Render a sleek financial-app emblem at high resolution for clean downsampling."""
    img = Image.new("RGBA", (size, size), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)

    # Rich deep-navy to slate-indigo diagonal gradient background
    for y in range(size):
        t = y / (size - 1)
        r = int(11 + t * 14)
        g = int(20 + t * 24)
        b = int(42 + t * 36)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    # Subtle radial emerald glow behind chart
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse(
        [int(size * 0.14), int(size * 0.16), int(size * 0.92), int(size * 0.94)],
        fill=(16, 185, 129, 52),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=int(size * 0.11)))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Subtle inner border frame
    pad = int(size * 0.085)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.18),
        outline=(148, 163, 184, 52),
        width=max(2, int(size * 0.008)),
    )

    # Subtle horizontal valuation reference grid lines
    grid_left = int(size * 0.17)
    grid_right = int(size * 0.83)
    for frac in (0.32, 0.50, 0.68):
        gy = int(size * frac)
        draw.line([(grid_left, gy), (grid_right, gy)], fill=(148, 163, 184, 34), width=max(2, int(size * 0.004)))

    # Rising dividend & operating profit bars (background bars)
    bar_specs = [
        (0.21, 0.78, 0.64),
        (0.35, 0.78, 0.56),
        (0.49, 0.78, 0.48),
        (0.63, 0.78, 0.37),
        (0.77, 0.78, 0.27),
    ]
    bar_w = int(size * 0.075)
    for i, (cx_f, bot_f, top_f) in enumerate(bar_specs):
        cx = int(size * cx_f)
        x0 = cx - bar_w // 2
        x1 = cx + bar_w // 2
        y0 = int(size * top_f)
        y1 = int(size * bot_f)
        alpha = 115 + i * 28
        fill = (37, 99, 235, alpha) if i < 3 else (16, 185, 129, alpha)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=int(size * 0.02), fill=fill)

    # Smooth emerald growth curve representing Gordon Growth intrinsic value
    pts = [
        (int(size * 0.19), int(size * 0.67)),
        (int(size * 0.35), int(size * 0.57)),
        (int(size * 0.51), int(size * 0.46)),
        (int(size * 0.67), int(size * 0.33)),
        (int(size * 0.81), int(size * 0.21)),
    ]
    # Curve glow
    curve_glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cg_draw = ImageDraw.Draw(curve_glow)
    cg_draw.line(pts, fill=(52, 211, 153, 175), width=int(size * 0.045), joint="curve")
    curve_glow = curve_glow.filter(ImageFilter.GaussianBlur(radius=int(size * 0.022)))
    img = Image.alpha_composite(img, curve_glow)
    draw = ImageDraw.Draw(img)

    # Crisp main line
    draw.line(pts, fill=(110, 231, 183, 255), width=int(size * 0.026), joint="curve")

    # Nodes along the growth curve
    for idx, (px, py) in enumerate(pts):
        is_last = idx == len(pts) - 1
        rad = int(size * (0.040 if is_last else 0.020))
        if is_last:
            draw.ellipse([px - rad - 10, py - rad - 10, px + rad + 10, py + rad + 10], fill=(16, 185, 129, 95))
            draw.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(16, 185, 129, 255), outline=(255, 255, 255, 255), width=int(size * 0.011))
        else:
            draw.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(15, 23, 42, 255), outline=(110, 231, 183, 255), width=int(size * 0.008))

    # Crisp top-left emerald/gold shield badge accent (symbolizing Equity Ratio safety)
    sx, sy = int(size * 0.24), int(size * 0.25)
    sr = int(size * 0.088)
    shield_pts = [
        (sx, sy - sr),
        (sx + int(sr * 0.82), sy - int(sr * 0.56)),
        (sx + int(sr * 0.72), sy + int(sr * 0.34)),
        (sx, sy + sr),
        (sx - int(sr * 0.72), sy + int(sr * 0.34)),
        (sx - int(sr * 0.82), sy - int(sr * 0.56)),
    ]
    draw.polygon(shield_pts, fill=(16, 185, 129, 235), outline=(236, 253, 245, 255))
    # Checkmark inside shield
    chk = [
        (sx - int(sr * 0.34), sy + int(sr * 0.02)),
        (sx - int(sr * 0.06), sy + int(sr * 0.30)),
        (sx + int(sr * 0.40), sy - int(sr * 0.26)),
    ]
    draw.line(chk, fill=(255, 255, 255, 255), width=max(4, int(size * 0.022)), joint="curve")

    return img


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    master = render_master_icon(1024)
    for px, filename in [
        (512, "icon-512.png"),
        (192, "icon-192.png"),
        (180, "icon-180.png"),
        (32, "favicon-32.png"),
    ]:
        out = master.resize((px, px), Image.Resampling.LANCZOS)
        # iOS apple-touch-icon prefers opaque RGB PNG without alpha transparency
        if px == 180:
            rgb = Image.new("RGB", (px, px), (15, 23, 42))
            rgb.paste(out, mask=out.split()[3])
            rgb.save(ICONS_DIR / filename, format="PNG", optimize=True)
        else:
            out.save(ICONS_DIR / filename, format="PNG", optimize=True)
    print(f"Generated icons in {ICONS_DIR}")


if __name__ == "__main__":
    main()
