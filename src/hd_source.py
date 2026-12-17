"""HD official images (Kint, Dec 18 2026: "can we make everything look HD as well please").

The plan names an official image by the address it has on the official page. Brand image servers often hand out a
smaller, more compressed or even an UPSCALED copy of the same file through the size query (Adobe's helpx images on
Scene7 came as "jpegSize=400" JPEGs, about 210 KB for a 2000 x 647 screenshot, and a 1200 px master was handed out
blown up to 2000 px by "wid=2000"). best_url asks for the SAME file at its own full size and best quality:

- Scene7 (Adobe helpx, Nikon and other brands, any host ending in scene7.com): the server is asked for the master's
  real size (?req=imageprops) and the file is requested at exactly that width (never wider: no server side upscale),
  as a lossless PNG when the master is 2400 px or less on the long side (UI screenshots: razor sharp control names),
  else as a quality 95 JPEG at up to 3000 px.
- Adobe Franklin media files (blog.adobe.com and other ".../media_<hash>.jpg?width=2000&optimize=medium" addresses):
  the size query is dropped, which returns the original upload instead of a recompressed copy.

Only the query changes, never the host or the path, so the file is still the one found on the official page (the
page check ignores the size query) and every other image rule still runs on the bytes that are downloaded. Nothing
is generated, sharpened or upscaled here. Without a fetch function (tests, offline) the address is left unchanged.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit, urlunsplit

PNG_MAX_LONG = 2400  # a master up to this size comes as a lossless PNG
JPEG_MAX_WIDTH = 3000  # a bigger master comes as a quality 95 JPEG, at most this wide (keeps the build fast)
JPEG_QUALITY = 95
FRANKLIN_MEDIA = re.compile(r"/media_[0-9a-f]{20,}\.(?:jpe?g|png|webp)$", re.I)


def _is_scene7(host: str) -> bool:
    return host == "scene7.com" or host.endswith(".scene7.com")


def scene7_size(props: str) -> tuple[int, int] | None:
    """(width, height) from a Scene7 ?req=imageprops answer, or None."""
    w = re.search(r"^image\.width=(\d+)\s*$", props or "", re.M)
    h = re.search(r"^image\.height=(\d+)\s*$", props or "", re.M)
    if not (w and h):
        return None
    size = int(w.group(1)), int(h.group(1))
    return size if size[0] > 0 and size[1] > 0 else None


def scene7_query(size: tuple[int, int]) -> str:
    width, height = size
    if max(width, height) <= PNG_MAX_LONG:
        return f"wid={width}&fmt=png"
    return f"wid={min(width, JPEG_MAX_WIDTH)}&fmt=jpeg&qlt={JPEG_QUALITY}"


def best_url(url: str, fetch_text=None) -> tuple[str, str]:
    """(address to download, note for sources.md; empty when unchanged)."""
    if fetch_text is None or not isinstance(url, str):
        return url, ""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if _is_scene7(host) and "/is/image/" in parts.path:
        try:
            size = scene7_size(fetch_text(urlunsplit((parts.scheme, parts.netloc, parts.path, "req=imageprops", ""))))
        except Exception:  # the server's size could not be read: the plan's own address is used
            size = None
        if not size:
            return url, ""
        better = urlunsplit((parts.scheme, parts.netloc, parts.path, scene7_query(size), ""))
        if better == url:
            return url, ""
        return better, (f"HD: the official Scene7 file asked for at its own full size {size[0]}x{size[1]} "
                        f"({'lossless PNG' if 'fmt=png' in better else 'quality 95 JPEG'}) instead of {parts.query!r}")
    if FRANKLIN_MEDIA.search(parts.path) and parts.query:
        keys = {k.lower() for k, _ in parse_qsl(parts.query)}
        if keys & {"width", "height", "optimize", "format"}:
            better = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            return better, f"HD: the original official upload instead of the resized copy ({parts.query!r})"
    return url, ""


def fetch_text(url: str) -> str:
    """A short text answer (Scene7 imageprops) with the build's normal browser headers."""
    import images
    return images.fetch_bytes(url).decode("utf-8", "replace")

