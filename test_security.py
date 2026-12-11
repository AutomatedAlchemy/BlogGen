"""Tests for the fixes from the security audit (B1, B2, B3, B5). Offline."""

import os
import sys
from pathlib import Path

import pytest

TOOL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOL_DIR))

import postsafety  # noqa: E402
from test_screenshot_path_handoff import main_mod  # noqa: E402,F401


def test_filename_cannot_leave_the_post_folder(tmp_path):
    post = tmp_path / "post"
    post.mkdir()
    for evil in ("../../escape.png", "/tmp/abs_marker.png", "a/../../b.png",
                 "..\\..\\c.png", "..", ".", "", ".hidden", "x y;$(z).png"):
        name = postsafety.safe_image_name(str(post), evil)
        assert os.path.dirname(os.path.join(post, name)) == str(post)
        assert os.path.basename(name) == name
        assert not name.startswith(".")
        assert all(c.isalnum() or c in "_.-" for c in name)


def test_duplicate_name_gets_a_number_and_nothing_is_overwritten(tmp_path):
    (tmp_path / "fig.png").write_bytes(b"first")
    assert postsafety.safe_image_name(str(tmp_path), "fig.png") == "fig_2.png"
    (tmp_path / "fig_2.png").write_bytes(b"second")
    assert postsafety.safe_image_name(str(tmp_path), "fig.png") == "fig_3.png"


def test_save_content_does_not_write_outside_or_overwrite(main_mod, tmp_path, monkeypatch):
    post = tmp_path / "post"
    post.mkdir()
    outside = tmp_path / "marker_must_not_appear.png"
    src = tmp_path / "src.png"
    src.write_bytes(b"img")
    (post / "keep.png").write_bytes(b"original")
    monkeypatch.setattr(main_mod, "_session_post_dir", lambda base: str(post))
    monkeypatch.setattr(main_mod, "_record_provenance", lambda d, h: h)
    monkeypatch.setattr(main_mod.webbrowser, "register", lambda *a, **k: None)
    monkeypatch.setattr(main_mod.webbrowser, "get",
                        lambda *a, **k: type("B", (), {"open": lambda s, u: None})())
    descs = [
        {"original_path": str(src), "filename": "../marker_must_not_appear.png", "description": ""},
        {"original_path": str(src), "filename": "keep.png", "description": ""},
    ]
    html = '<img src="../marker_must_not_appear.png"><img src="keep.png">'
    main_mod.save_and_open_blogpost_content(html, descs, "t")
    assert not outside.exists()
    assert (post / "keep.png").read_bytes() == b"original"
    assert (post / "keep_2.png").read_bytes() == b"img"
    assert (post / "marker_must_not_appear.png").exists()
