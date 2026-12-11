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


_VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s"'>]+)"""
# One pattern for every place an image can be named, so matches come in
# document order. Groups: a plain src/href/poster, a srcset, a style attribute,
# a <style> block.
_REF = re.compile(
    r"""(?P<plain>\b(?:src|href|poster)\s*=\s*)(?P<pv>""" + _VALUE + r""")"""
    r"""|(?P<sset>\bsrcset\s*=\s*)(?P<sv>""" + _VALUE + r""")"""
    r"""|(?P<sty>\bstyle\s*=\s*)(?P<yv>""" + _VALUE + r""")"""
    r"""|(?P<blk><style\b[^>]*>)(?P<bv>.*?)(?=</style)""",
    re.I | re.S)
_CSS_URL = re.compile(r"""(url\(\s*)(["']?)([^"')]*?)\2(\s*\))""", re.I)


def _unquote(value):
    if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) > 1:
        return value[0], value[1:-1]
    return "", value


def rewrite_image_refs(html, renames):
    """Point image references at the names the images were saved under.

    renames is a list of (wanted, saved) pairs, one per image, in image order.
    Covers src, href and poster values (quoted or not), every URL of a srcset
    (descriptors are kept), url(...) in style attributes and <style> blocks, and
    a leading ./. Only a value that equals a wanted name exactly is replaced, so
    myfig.png is not touched by a rename of fig.png. When several images wanted
    the same name, the first reference in the HTML takes the first image's file,
    the second reference the second image's file, and so on.
    """
    queues = {}
    for wanted, saved in renames:
        queues.setdefault(wanted, []).append(saved)
    if not any(w != s for w, s in renames):
        return html

    def new_name(url):
        lead = "./" if url.startswith("./") else ""
        queue = queues.get(url[len(lead):])
        if not queue:
            return url
        return lead + (queue.pop(0) if len(queue) > 1 else queue[0])

    def css(text):
        return _CSS_URL.sub(
            lambda m: m.group(1) + m.group(2) + new_name(m.group(3)) + m.group(2)
            + m.group(4), text)

    def srcset(text):
        def cand(m):
            return m.group(1) + new_name(m.group(2)) + m.group(3)
        return ",".join(re.sub(r"(\s*)(\S+)(.*)", cand, c, count=1, flags=re.S)
                        for c in text.split(","))

    def swap(m):
        if m.group("blk"):
            return m.group("blk") + css(m.group("bv"))
        if m.group("plain"):
            head, value, fn = m.group("plain"), m.group("pv"), new_name
        elif m.group("sset"):
            head, value, fn = m.group("sset"), m.group("sv"), srcset
        else:
            head, value, fn = m.group("sty"), m.group("yv"), css
        quote, inner = _unquote(value)
        return f"{head}{quote}{fn(inner)}{quote}"

    return _REF.sub(swap, html)
