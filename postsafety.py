"""Safety helpers for what the model decides: file names inside a post folder."""

import base64
import hashlib
import os
import re

_NAME_OK = re.compile(r"[^\w.\-]")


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
    stem, ext = os.path.splitext(name)
    candidate, n = name, 1
    while True:
        target = os.path.realpath(os.path.join(root, candidate))
        if os.path.dirname(target) != root:
            raise ValueError(f"file name leaves the post folder: {wanted!r}")
        if not os.path.lexists(os.path.join(root, candidate)):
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
_HEAD_OPEN = re.compile(r"<head(\s[^>]*)?>", re.I)
_HTML_OPEN = re.compile(r"<html(\s[^>]*)?>", re.I)


def secure_post_html(html):
    """Pin MathJax to the exact version and put the CSP meta tag first in <head>.

    The tag goes before everything else the model wrote, so it governs the whole
    page. A post that has no <head> gets one.
    """
    html = _MATHJAX_REF.sub(MATHJAX_URL, html)
    m = _HEAD_OPEN.search(html)
    if m:
        return html[:m.end()] + CSP_META + html[m.end():]
    m = _HTML_OPEN.search(html)
    if m:
        return html[:m.end()] + "<head>" + CSP_META + "</head>" + html[m.end():]
    return "<head>" + CSP_META + "</head>" + html
