"""Generate deep-green (#0F5132) & gold-coin (#D4AF37) PWA icons and iOS splash screen."""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ICONS_DIR = Path(__file__).parent / "static" / "icons"

WHITE = (255, 255, 255, 255)
DEEP_GREEN = (15, 81, 50, 255)       # #0F5132
DEEP_GREEN_LIGHT = (25, 135, 84, 255)
GOLD = (212, 175, 55, 255)           # #D4AF37
GOLD_LIGHT = (244, 217, 122, 255)    # #F4D97A
GOLD_DARK = (168, 132, 28, 255)      # #A8841C
SLATE_GRAY = (100, 116, 139, 255)    # #64748B


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/meiryob.ttc",
        "C:/Windows/Fonts/YuGothB.ttc",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _load_regular_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/meiryo.ttc",
        "C:/Windows/Fonts/YuGothR.ttc",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_master_icon(size: int = 1024) -> Image.Image:
    """Pure white background, deep-green iOS rounded frame, bold GGM + growth line, gold coin peeking behind right."""
    img = Image.new("RGBA", (size, size), WHITE)
    draw = ImageDraw.Draw(img)

    # Outer deep-green rounded square frame (iOS squircle feel)
    pad = int(size * 0.075)
    frame_rad = int(size * 0.21)
    border_w = max(8, int(size * 0.036))

    # 1) Gold coin peeking ~halfway from behind the right side of the GGM logo & growth arrow
    coin_cx = int(size * 0.68)
    coin_cy = int(size * 0.37)
    coin_r = int(size * 0.175)

    # Soft shadow behind coin
    draw.ellipse(
        [coin_cx - coin_r + 6, coin_cy - coin_r + 10, coin_cx + coin_r + 6, coin_cy + coin_r + 10],
        fill=(15, 81, 50, 24),
    )
    # Main gold coin body + rim
    draw.ellipse(
        [coin_cx - coin_r, coin_cy - coin_r, coin_cx + coin_r, coin_cy + coin_r],
        fill=GOLD,
        outline=GOLD_DARK,
        width=max(4, int(size * 0.011)),
    )
    # Inner coin ring
    inner_r = int(coin_r * 0.80)
    draw.ellipse(
        [coin_cx - inner_r, coin_cy - inner_r, coin_cx + inner_r, coin_cy + inner_r],
        outline=GOLD_LIGHT,
        width=max(3, int(size * 0.008)),
    )

    # Glossy diagonal shine streak across the coin
    shine_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shine_layer)
    sdraw.line(
        [
            (coin_cx - int(coin_r * 0.50), coin_cy - int(coin_r * 0.75)),
            (coin_cx + int(coin_r * 0.72), coin_cy + int(coin_r * 0.48)),
        ],
        fill=(255, 255, 255, 105),
        width=int(coin_r * 0.25),
    )
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([coin_cx - coin_r, coin_cy - coin_r, coin_cx + coin_r, coin_cy + coin_r], fill=255)
    shine_clipped = Image.composite(shine_layer, Image.new("RGBA", (size, size), (0, 0, 0, 0)), mask)
    img = Image.alpha_composite(img, shine_clipped)
    draw = ImageDraw.Draw(img)

    # ¥ mark positioned cleanly on the visible right-upper half of the coin
    yen_font = _load_bold_font(int(coin_r * 0.96))
    yen_x = coin_cx + int(coin_r * 0.16)
    yen_y = coin_cy - int(coin_r * 0.03)
    draw.text((yen_x, yen_y), "¥", fill=(255, 252, 238, 255), font=yen_font, anchor="mm")

    # Sparkle glint at upper-right rim of coin
    sp_x = coin_cx + int(coin_r * 0.74)
    sp_y = coin_cy - int(coin_r * 0.72)
    sp_r = int(size * 0.044)
    sparkle_pts = [
        (sp_x, sp_y - sp_r),
        (sp_x + int(sp_r * 0.24), sp_y - int(sp_r * 0.24)),
        (sp_x + sp_r, sp_y),
        (sp_x + int(sp_r * 0.24), sp_y + int(sp_r * 0.24)),
        (sp_x, sp_y + sp_r),
        (sp_x - int(sp_r * 0.24), sp_y + int(sp_r * 0.24)),
        (sp_x - sp_r, sp_y),
        (sp_x - int(sp_r * 0.24), sp_y - int(sp_r * 0.24)),
    ]
    draw.polygon(sparkle_pts, fill=GOLD_LIGHT, outline=GOLD_DARK)

    # 2) Bold Gothic "GGM" in deep green (#0F5132) with crisp white halo so the coin peeks naturally from behind M!
    ggm_font = _load_bold_font(int(size * 0.22))
    draw.text(
        (int(size * 0.44), int(size * 0.48)),
        "GGM",
        fill=DEEP_GREEN,
        font=ggm_font,
        anchor="mm",
        stroke_width=int(size * 0.028),
        stroke_fill=WHITE,
    )

    # 3) Upward-sloping growth line in deep green (#0F5132) below GGM
    line_pts = [
        (int(size * 0.19), int(size * 0.77)),
        (int(size * 0.37), int(size * 0.70)),
        (int(size * 0.53), int(size * 0.73)),
        (int(size * 0.76), int(size * 0.59)),
    ]
    tip_pt = (int(size * 0.82), int(size * 0.555))

    # Crisp white halo under growth line
    draw.line(line_pts, fill=WHITE, width=int(size * 0.056), joint="curve")
    draw.line(line_pts, fill=DEEP_GREEN, width=int(size * 0.034), joint="curve")

    # Razor-sharp arrowhead at tip_pt
    ax, ay = tip_pt
    prev_x, prev_y = line_pts[-2]
    angle = math.atan2(ay - prev_y, ax - prev_x)
    head_len = int(size * 0.076)
    left_pt = (ax - int(head_len * math.cos(angle - 0.52)), ay - int(head_len * math.sin(angle - 0.52)))
    right_pt = (ax - int(head_len * math.cos(angle + 0.52)), ay - int(head_len * math.sin(angle + 0.52)))
    draw.polygon([tip_pt, left_pt, right_pt], fill=DEEP_GREEN)

    # Subtle white-filled nodes on the growth line
    for px, py in line_pts[:-1]:
        nr = int(size * 0.020)
        draw.ellipse([px - nr, py - nr, px + nr, py + nr], fill=WHITE, outline=DEEP_GREEN, width=int(size * 0.010))

    # 4) Outer deep-green rounded square frame drawn cleanly on top
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=frame_rad,
        outline=DEEP_GREEN,
        width=border_w,
    )

    return img


def render_ios_startup_image(icon: Image.Image, width: int = 1170, height: int = 2532) -> Image.Image:
    """Generate a clean pure-white iOS apple-touch-startup-image matching the HTML splash overlay."""
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    icon_size = 380
    resized = icon.resize((icon_size, icon_size), Image.Resampling.LANCZOS)
    ix = (width - icon_size) // 2
    iy = int(height * 0.36)
    canvas.paste(resized, (ix, iy), mask=resized.split()[3])

    draw = ImageDraw.Draw(canvas)
    title_font = _load_bold_font(62)
    sub_font = _load_regular_font(34)
    draw.text((width // 2, iy + icon_size + 78), "GGM SCREENER", fill=(15, 81, 50), font=title_font, anchor="mm")
    draw.text((width // 2, iy + icon_size + 148), "割安 × 高収益株を瞬時に発掘", fill=(100, 116, 139), font=sub_font, anchor="mm")
    return canvas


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
        # Flatten cleanly onto pure white for opaque iOS/PWA icons
        rgb = Image.new("RGB", (px, px), (255, 255, 255))
        rgb.paste(out, mask=out.split()[3])
        rgb.save(ICONS_DIR / filename, format="PNG", optimize=True)

    splash = render_ios_startup_image(master)
    splash.save(ICONS_DIR / "splash-1170x2532.png", format="PNG", optimize=True)
    print(f"Generated deep-green & gold-coin icons + splash in {ICONS_DIR}")


if __name__ == "__main__":
    main()
