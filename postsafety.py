"""Safety helpers for what the model decides: file names inside a post folder."""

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
