"""Safety helpers for what the model decides: file names inside a post folder."""

import base64
import hashlib
import os
import re

_NAME_OK = re.compile(r"[^\w.\-]")
MAX_NAME_BYTES = 100
# Files the post folder writes itself. An image must never take these names.
RESERVED_NAMES = frozenset({"index.html", "source.json"})


def _cap_bytes(name, limit=MAX_NAME_BYTES):
    """Cut name to limit UTF-8 bytes at a character boundary, keeping the extension."""
    if len(name.encode("utf-8")) <= limit:
        return name
    stem, ext = os.path.splitext(name)
    if len(ext.encode("utf-8")) > 20:
        stem, ext = name, ""
    room = limit - len(ext.encode("utf-8"))
    stem = stem.encode("utf-8")[:room].decode("utf-8", "ignore")
    return (stem or "image") + ext


def safe_image_name(post_dir, wanted, fallback="image.png"):
    """Return a file name that is safe to create inside post_dir.

    Keeps only the basename, replaces every character outside [\\w.-], refuses
    leading dots and names that resolve outside post_dir, and never returns the
    name of an existing file: a duplicate gets _2, _3, ... before the extension.
    """
    name = os.path.basename(str(wanted or "").replace("\\", "/"))
    name = _NAME_OK.sub("_", name).lstrip(".")
    if not name or not name.strip("_"):
        name = fallback
    root = os.path.realpath(post_dir)
    stem, ext = os.path.splitext(_cap_bytes(name, MAX_NAME_BYTES - 6))
    name = stem + ext
    candidate, n = name, 1
    while True:
        target = os.path.realpath(os.path.join(root, candidate))
        if os.path.dirname(target) != root:
            raise ValueError(f"file name leaves the post folder: {wanted!r}")
        if (candidate.lower() not in RESERVED_NAMES
                and not os.path.lexists(os.path.join(root, candidate))):
            return candidate
        n += 1
        candidate = f"{stem}_{n}{ext}"


# ---- Content-Security-Policy for generated posts ---------------------------
# The model writes the HTML and the browser opens it as file://, so a post must
# not be able to run inline script, load remote script or send data anywhere.
# The one exception is MathJax, pinned to an exact version. No integrity hash
# is set: it could not be computed from a file in this repo or the pip cache.
MATHJAX_BASE = "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/"
MATHJAX_URL = MATHJAX_BASE + "tex-mml-chtml.js"

# The one inline script allowed: the MathJax settings in assets/template.html
# (adds $...$ and $$...$$ delimiters). Allowed by hash, so no other inline
# script runs. The text must match the template byte for byte.
MATHJAX_CONFIG = (r"window.MathJax={tex:{inlineMath:[['$','$'],['\\(','\\)']],"
                  r"displayMath:[['$$','$$'],['\\[','\\]']]}};")
_CONFIG_HASH = "sha256-" + base64.b64encode(
    hashlib.sha256(MATHJAX_CONFIG.encode()).digest()).decode()

CSP = "; ".join([
    "default-src 'none'",
    f"script-src {MATHJAX_BASE} '{_CONFIG_HASH}'",
    "style-src 'unsafe-inline' https://cdn.jsdelivr.net",
    "font-src https://cdn.jsdelivr.net data:",
    "img-src 'self' data: file:",
    "media-src 'self' data: file:",
    "connect-src 'none'",
    "form-action 'none'",
    "frame-src 'none'",
    "object-src 'none'",
    "base-uri 'none'",
])
CSP_META = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'

_MATHJAX_REF = re.compile(
    r"https://cdn\.jsdelivr\.net/npm/mathjax@[\w.\-^~]*/es5/tex-mml-chtml\.js")
_LEADING_DOCTYPE = re.compile(r"\A\s*<!doctype[^>]*>", re.I)
PREFIX = '<!DOCTYPE html><meta charset="utf-8">' + CSP_META


def secure_post_html(html):
    """Pin MathJax to the exact version and put the CSP first in the file.

    The file starts with a doctype, a charset and the CSP meta tag, before any
    byte the model wrote, so the policy governs the whole page and cannot be
    hidden in a comment or pushed behind a script, <base> or <meta http-equiv>.
    A doctype the model wrote at the very start is dropped.
    """
    html = _MATHJAX_REF.sub(MATHJAX_URL, html)
    html = _LEADING_DOCTYPE.sub("", html, count=1)
    return PREFIX + html


_ATTR_REF = re.compile(r"""(\b(?:src|href)\s*=\s*)(["'])(.*?)\2""", re.I | re.S)


def rewrite_image_refs(html, renames):
    """Point src/href attribute values at the names the images were saved under.

    renames is a list of (wanted, saved) pairs, one per image, in image order.
    Only a value that equals a wanted name exactly is replaced, so myfig.png is
    not touched by a rename of fig.png. When several images wanted the same
    name, the first reference in the HTML takes the first image's file, the
    second reference the second image's file, and so on.
    """
    queues = {}
    for wanted, saved in renames:
        queues.setdefault(wanted, []).append(saved)
    if not any(w != s for w, s in renames):
        return html

    def swap(m):
        value = m.group(3)
        queue = queues.get(value)
        if not queue:
            return m.group(0)
        new = queue.pop(0) if len(queue) > 1 else queue[0]
        return f"{m.group(1)}{m.group(2)}{new}{m.group(2)}"

    return _ATTR_REF.sub(swap, html)
