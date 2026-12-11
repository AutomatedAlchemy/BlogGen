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


def _clean_name(wanted, fallback):
    """Basename only, characters outside [\\w.-] replaced, no leading dot, capped.
    Returns (stem, ext)."""
    name = os.path.basename(str(wanted or "").replace("\\", "/"))
    name = _NAME_OK.sub("_", name).lstrip(".")
    if not name or not name.strip("_"):
        name = fallback
    return os.path.splitext(_cap_bytes(name, MAX_NAME_BYTES - 6))


def unique_image_names(wanted_names, fallback="image.png"):
    """Clean the model's suggested names and make them unique, before the HTML
    that refers to them is written. Two images that wanted fig.png become
    fig.png and fig_2.png, so every reference in the post names one file."""
    taken, out = set(), []
    for wanted in wanted_names:
        stem, ext = _clean_name(wanted, fallback)
        candidate, n = stem + ext, 1
        while candidate.lower() in taken or candidate.lower() in RESERVED_NAMES:
            n += 1
            candidate = f"{stem}_{n}{ext}"
        taken.add(candidate.lower())
        out.append(candidate)
    return out


def safe_image_name(post_dir, wanted, fallback="image.png"):
    """Return a file name that is safe to create inside post_dir.

    Keeps only the basename, replaces every character outside [\\w.-], refuses
    leading dots and names that resolve outside post_dir, and never returns the
    name of an existing file: a duplicate gets _2, _3, ... before the extension.
    """
    stem, ext = _clean_name(wanted, fallback)
    root = os.path.realpath(post_dir)
    candidate, n = stem + ext, 1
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


_ATTR_QUOTED = r"""(?:"[^"]*"|'[^']*'|[^>"'])"""
_META_START = re.compile(r"<meta(?=[\t\n\f\r />])", re.I)
_WS = "\t\n\f\r "


def _scan_meta(html, pos):
    """Parse the <meta start tag at html[pos] the way a browser tokenizer does.

    Returns (end, has_http_equiv). end is the index after the closing ">", or
    None when the input ends inside the tag (a browser drops such a tag).
    """
    n = len(html)
    i = pos + len("<meta")
    state = "tagname"
    name = []
    found = False

    def finish_name():
        nonlocal found
        if "".join(name).lower() == "http-equiv":
            found = True
        name.clear()

    while i < n:
        c = html[i]
        if state == "tagname":
            if c in _WS:
                state = "before_name"
            elif c == "/":
                state = "self_closing"
            elif c == ">":
                return i + 1, found
            i += 1
        elif state == "before_name":
            if c in _WS:
                i += 1
            elif c == "/":
                state = "self_closing"
                i += 1
            elif c == ">":
                return i + 1, found
            else:
                # "=" here starts a name, like any other character.
                state = "name"
                name.append(c)
                i += 1
        elif state == "name":
            if c in _WS or c in "/>":
                finish_name()
                state = "after_name"
            elif c == "=":
                finish_name()
                state = "before_value"
                i += 1
            else:
                name.append("\ufffd" if c == "\0" else c)
                i += 1
        elif state == "after_name":
            if c in _WS:
                i += 1
            elif c == "/":
                state = "self_closing"
                i += 1
            elif c == "=":
                state = "before_value"
                i += 1
            elif c == ">":
                return i + 1, found
            else:
                state = "name"
                name.append(c)
                i += 1
        elif state == "before_value":
            if c in _WS:
                i += 1
            elif c == '"':
                state = "dq"
                i += 1
            elif c == "'":
                state = "sq"
                i += 1
            elif c == ">":
                return i + 1, found
            else:
                state = "unquoted"
        elif state in ("dq", "sq"):
            if c == ('"' if state == "dq" else "'"):
                state = "after_quoted"
            i += 1
        elif state == "unquoted":
            if c in _WS:
                state = "before_name"
            elif c == ">":
                return i + 1, found
            i += 1
        elif state == "after_quoted":
            if c in _WS:
                state = "before_name"
                i += 1
            elif c == "/":
                state = "self_closing"
                i += 1
            elif c == ">":
                return i + 1, found
            else:
                state = "before_name"  # reconsume: starts a new attribute
        else:  # self_closing
            if c == ">":
                return i + 1, found
            state = "before_name"  # reconsume
    return None, found


def strip_http_equiv_meta(html):
    """Remove every <meta> tag that has an http-equiv attribute (any value).

    A refresh would navigate a post away from the page the index framed. Only
    the CSP meta in PREFIX may carry http-equiv. Every "<meta" is parsed on its
    own, also inside a comment or another tag's quoted value, because a browser
    may read it as a real tag. Repeats until nothing changes, so removing one
    tag cannot join its neighbours into a new one. Text that is not a meta tag
    (prose, escaped code) is left as written.
    """
    while True:
        cuts = []
        for m in _META_START.finditer(html):
            end, found = _scan_meta(html, m.start())
            if end is not None and found:
                cuts.append((m.start(), end))
        if not cuts:
            return html
        out, last = [], 0
        for start, end in cuts:  # merge overlapping cuts
            if start < last:
                if end > last:
                    last = end
                continue
            out.append(html[last:start])
            last = end
        out.append(html[last:])
        html = "".join(out)


def secure_post_html(html):
    """Pin MathJax to the exact version and put the CSP first in the file.

    The file starts with a doctype, a charset and the CSP meta tag, before any
    byte the model wrote, so the policy governs the whole page and cannot be
    hidden in a comment or pushed behind a script or <base>. Every other
    <meta http-equiv> (such as a refresh) is removed. A doctype the model wrote
    at the very start is dropped. A post that already starts with the prefix
    comes out unchanged, so securing it again adds nothing.
    """
    while html.startswith(PREFIX):
        html = html[len(PREFIX):]
    html = strip_http_equiv_meta(html)
    html = _MATHJAX_REF.sub(MATHJAX_URL, html)
    html = _LEADING_DOCTYPE.sub("", html, count=1)
    return PREFIX + html


# One pattern for the places an image can be named, so matches come in document
# order. Comments and scripts are skipped. A <style> block gets its url(...)
# rewritten. Any other tag has its attributes scanned one by one.
_VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s"'>]+?(?=/?>|\s))"""
_REF = re.compile(
    r"""(?P<skip><!--.*?(?:-->|\Z)|<script\b""" + _ATTR_QUOTED + r"""*>.*?(?:</script|\Z))"""
    r"""|(?P<blk><style\b""" + _ATTR_QUOTED + r"""*>)(?P<bv>.*?)(?=</style|\Z)"""
    r"""|(?P<tag><[a-zA-Z]""" + _ATTR_QUOTED + r"""*>)""",
    re.I | re.S)
_ATTR = re.compile(
    # An attribute may also follow the closing quote of the previous value
    # directly (<img alt="x"src="a.png">); browsers read it as an attribute.
    r"""(?P<pre>[\s/]|(?<=["']))(?P<name>[^\s"'>/=]+)(?P<eq>\s*=\s*)(?P<val>""" + _VALUE + ")",
    re.S)
_CSS_URL = re.compile(r"""(url\(\s*)(["']?)([^"')]*?)\2(\s*\))""", re.I)


def _unquote(value):
    if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) > 1:
        return value[0], value[1:-1]
    return "", value


def rewrite_image_refs(html, renames):
    """Point image references at the names the images were saved under.

    renames is a list of (wanted, saved) pairs, one per image, in image order.
    Covers src, href and poster values (quoted or not; a link to a name that
    several images wanted is left as written), every URL of a srcset
    (descriptors are kept), url(...) in style attributes and <style> blocks, and
    a leading ./. Only a value that equals a wanted name exactly is replaced, so
    myfig.png is not touched by a rename of fig.png. When several images wanted
    the same name, the first reference in the HTML takes the first image's file,
    the second reference the second image's file, and so on.
    """
    queues = {}
    for wanted, saved in renames:
        queues.setdefault(wanted, []).append(saved)
    queues_all = {w: list(q) for w, q in queues.items()}
    if not any(w != s for w, s in renames):
        return html

    def new_name(url, consume=True):
        # An image-loading reference (src, poster, srcset, url()) takes the next
        # file for a duplicated name. A link (href) never takes one, so a linked
        # image does not shift the files of the images after it.
        lead = "./" if url.startswith("./") else ""
        wanted = url[len(lead):]
        queue = queues.get(wanted)
        if not queue:
            return url
        if not consume:
            # Which of several same-named images a link means cannot be told
            # from the HTML; leave such a link as written.
            return lead + queue[0] if len(set(queues_all[wanted])) == 1 else url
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

    def attr(m):
        name = m.group("name").lower()
        if name in ("src", "poster"):
            fn = new_name
        elif name == "href":
            def fn(url):
                return new_name(url, consume=False)
        elif name == "srcset":
            fn = srcset
        elif name == "style":
            fn = css
        else:
            return m.group(0)
        quote, inner = _unquote(m.group("val"))
        return f"{m.group('pre')}{m.group('name')}{m.group('eq')}{quote}{fn(inner)}{quote}"

    def swap(m):
        if m.group("blk"):
            return m.group("blk") + css(m.group("bv"))
        if m.group("tag"):
            return _ATTR.sub(attr, m.group("tag"))
        return m.group(0)

    return _REF.sub(swap, html)
