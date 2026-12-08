from pathlib import Path
import os
import re
from PIL import Image, ImageDraw, ImageFont
import tempfile
import urllib.request

BRAND_NAME = os.getenv("BRAND_NAME", "Shivannnks Bot")

def _font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def _avatar(url, unavailable=False):
    size = 220
    if unavailable or not url:
        im = Image.new("RGB", (size, size), (205, 205, 205))
        d = ImageDraw.Draw(im)
        d.ellipse((70, 45, 150, 125), fill=(145, 145, 145))
        d.rounded_rectangle((45, 125, 175, 205), radius=40, fill=(145, 145, 145))
        d.line((20, 20, 200, 200), fill=(225, 35, 40), width=18)
        d.line((200, 20, 20, 200), fill=(225, 35, 40), width=18)
        return im
    try:
        req = urllib.request.Request(url, headers={
            # Instagram's CDN rejects urllib's default User-Agent.
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        })
        with urllib.request.urlopen(req, timeout=12) as r:
            data = r.read()
        from io import BytesIO
        im = Image.open(BytesIO(data)).convert("RGB")
        return im.resize((size, size))
    except Exception:
        return _avatar(None, unavailable=True)

def _wrap_text(text, font, max_width):
    words = str(text or "").split()
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines

def create_profile_card(
    profile,
    username,
    unavailable=False,
    title=None,
    subtitle=None,
    footer=None,
):
    # Dark account card with status, account details, and an Instagram preview.
    W, H = 980, 760
    bg = Image.new("RGB", (W, H), (35, 35, 40))
    draw = ImageDraw.Draw(bg)
    accent = (225, 55, 75) if unavailable else (35, 210, 125)
    draw.rounded_rectangle((18, 18, W - 18, H - 18), radius=16, outline=accent, width=8)

    avatar = _avatar(getattr(profile, "profile_pic_url", None), unavailable)
    mask = Image.new("L", (220, 220), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 220, 220), fill=255)
    bg.paste(avatar, (65, 75), mask)

    white = (245, 245, 245)
    blue = (20, 145, 245)
    gray = (180, 180, 180)

    heading = title or ("❌ Account Unavailable" if unavailable else "📱 Instagram Account")
    draw.text((325, 45), heading, fill=white, font=_font(32, True))
    draw.text((325, 95), f"@{username}", fill=white, font=_font(28, True))
    if subtitle:
        draw.text((325, 140), subtitle, fill=gray, font=_font(22))

    draw.rounded_rectangle((325, 185, 475, 235), radius=12, fill=blue)
    draw.text((370, 196), "Follow", fill=white, font=_font(23, True))
    draw.text((500, 190), "•••", fill=white, font=_font(30, True))

    posts = getattr(profile, "posts", 0) if profile else 0
    followers = getattr(profile, "followers", 0) if profile else 0
    following = getattr(profile, "following", 0) if profile else 0

    draw.text((325, 270), f"{posts:,} posts", fill=white, font=_font(25))
    draw.text((545, 270), f"{followers:,} followers", fill=white, font=_font(25))
    draw.text((775, 270), f"{following:,} following", fill=white, font=_font(25))

    if unavailable:
        draw.text((325, 320), "UserNotFound", fill=gray, font=_font(22))
    else:
        bio = getattr(profile, "bio", None) if profile else None
        if bio:
            draw.text((325, 320), "Bio", fill=white, font=_font(22, True))
            for index, line in enumerate(_wrap_text(bio, _font(20), 570)[:2]):
                draw.text((325, 350 + index * 27), line, fill=gray, font=_font(20))

    panel_top = 440
    draw.rounded_rectangle((65, panel_top, W - 65, H - 65), radius=14, fill=(0, 0, 0))
    panel_avatar = _avatar(getattr(profile, "profile_pic_url", None), unavailable).resize((160, 160))
    panel_mask = Image.new("L", (160, 160), 0)
    ImageDraw.Draw(panel_mask).ellipse((0, 0, 160, 160), fill=255)
    bg.paste(panel_avatar, (100, panel_top + 55), panel_mask)
    draw.text((325, panel_top + 55), username, fill=white, font=_font(30, True))
    draw.rounded_rectangle((520, panel_top + 50, 660, panel_top + 95), radius=10, fill=blue)
    draw.text((558, panel_top + 60), "Follow", fill=white, font=_font(20, True))
    draw.text((680, panel_top + 53), "•••", fill=white, font=_font(28, True))
    draw.text((325, panel_top + 125), f"{posts:,} posts", fill=white, font=_font(21))
    draw.text((535, panel_top + 125), f"{followers:,} followers", fill=white, font=_font(21))
    draw.text((760, panel_top + 125), f"{following:,} following", fill=white, font=_font(21))
    draw.text((325, panel_top + 170), f"@{username}", fill=gray, font=_font(18))
    draw.text((65, H - 48), footer or BRAND_NAME, fill=(190, 190, 190), font=_font(18, True))

    # Sanitize username to avoid issues in temp file prefix
    safe_username = re.sub(r'[^\w\-.]', '_', username) if username else 'unknown'
    if not safe_username.strip('_'):
        safe_username = 'user'

    fd, path = tempfile.mkstemp(suffix=".png", prefix=f"shivannnks_{safe_username}_")
    os.close(fd)
    try:
        bg.save(path, "PNG")
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise
    return path
