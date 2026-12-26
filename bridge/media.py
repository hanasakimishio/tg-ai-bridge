"""Choose and render an inline preview of the current Telegram message."""

import base64
import importlib.util
import io


def image_part(msg):
    """Pick one visual per Telegram message, never a quoted message's file."""
    if st := msg.get("sticker"):
        animated = st.get("is_animated") or st.get("is_video")
        label = "动态贴纸" if animated else "贴纸"
        if st.get("emoji"):
            label += " " + st["emoji"]
        return "sticker", label, (st.get("thumbnail") if animated else st)
    if anim := msg.get("animation"):
        item = anim if anim.get("mime_type") == "image/gif" else anim.get("thumbnail")
        return "animation", "动图", item
    if photos := msg.get("photo"):
        return "photo", "图片", max(photos, key=lambda p: p["width"] * p["height"])
    doc = msg.get("document") or {}
    if doc.get("mime_type") in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        return "photo", "图片", doc
    return None


def preview(raw, kind):
    """Make a bounded inline preview, without Telegram URLs or photo metadata."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "GIF"]) as src:
        src.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        im = ImageOps.exif_transpose(src)
        transparent = "A" in im.getbands() or "transparency" in im.info
        im = im.convert("RGBA" if transparent else "RGB")
    im.info.clear()
    # Preserve transparency and fine outlines on stickers. Keep a single
    # encoded preview under 192 KiB so the peer socket can carry it atomically.
    for edge, quality in ((1280, 88), (960, 78), (640, 68), (384, 58)):
        im.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if transparent:
            frame = (
                im if edge == 1280 else im.quantize(colors=256 if edge > 384 else 64)
            )
            frame.save(out, "PNG")
        else:
            im.save(out, "JPEG", quality=quality)
        if out.tell() <= 144 * 1024:
            return {
                "kind": kind,
                "mimeType": "image/png" if transparent else "image/jpeg",
                "data": base64.b64encode(out.getvalue()).decode("ascii"),
            }
    raise ValueError("preview too large")


def incoming(bot, msg, text, *, on_demand=False):
    """Run only after the listener has checked the sender and binding."""
    media = image_part(msg)
    if not media:
        return text, None
    kind, label, item = media
    if item and item.get("file_id") and importlib.util.find_spec("PIL"):
        if on_demand:
            return text or f"（{label}）", {"kind": kind, "file_id": item["file_id"]}
        try:
            return text or f"（{label}）", preview(bot.download(item["file_id"]), kind)
        except Exception:
            # Download errors can include a URL containing the bot token.
            pass
    return text + f"（{label}，预览不可用）", None
