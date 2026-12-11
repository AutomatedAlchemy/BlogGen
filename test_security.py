"""Tests for the fixes from the security audit (B1, B2, B3, B5). Offline."""

import os
import re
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


def test_save_content_keeps_each_image_reference_on_its_own_file(main_mod, tmp_path, monkeypatch):
    post = tmp_path / "post"
    post.mkdir()
    a, b, c = (tmp_path / n for n in ("a.png", "b.png", "c.png"))
    a.write_bytes(b"A"); b.write_bytes(b"B"); c.write_bytes(b"C")
    monkeypatch.setattr(main_mod, "_session_post_dir", lambda base: str(post))
    monkeypatch.setattr(main_mod, "_record_provenance", lambda d, h: h)
    monkeypatch.setattr(main_mod.webbrowser, "register", lambda *a, **k: None)
    monkeypatch.setattr(main_mod.webbrowser, "get",
                        lambda *a, **k: type("B", (), {"open": lambda s, u: None})())
    descs = [
        {"original_path": str(a), "filename": "fig.png", "description": ""},
        {"original_path": str(b), "filename": "fig.png", "description": ""},
        {"original_path": str(c), "filename": "myfig.png", "description": ""},
    ]
    html = '<img src="fig.png"><img src="fig.png"><img src="myfig.png">'
    main_mod.save_and_open_blogpost_content(html, descs, "t")
    out = (post / "index.html").read_text(encoding="utf-8")
    assert '<img src="fig.png"><img src="fig_2.png"><img src="myfig.png">' in out
    assert (post / "fig.png").read_bytes() == b"A"
    assert (post / "fig_2.png").read_bytes() == b"B"
    assert (post / "myfig.png").read_bytes() == b"C"


def test_every_post_gets_a_strict_csp_first_in_head():
    html = postsafety.secure_post_html(
        "<!DOCTYPE html><html><head><title>t</title>"
        '<script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>'
        "</head><body>x</body></html>")
    assert html.startswith(postsafety.PREFIX)
    assert html.count("<!DOCTYPE") == 1
    csp = postsafety.CSP
    assert "default-src 'none'" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert "script-src https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/ 'sha256-" in csp
    for directive in ("connect-src 'none'", "form-action 'none'", "frame-src 'none'"):
        assert directive in csp
    assert "mathjax@3/" not in html and "mathjax@3.2.2/es5/tex-mml-chtml.js" in html


def test_csp_is_the_first_thing_in_the_file():
    prefix = postsafety.PREFIX
    assert prefix.startswith('<!DOCTYPE html><meta charset="utf-8"><meta http-equiv')
    for evil in ("<p>x</p>",
                 "<html lang=en><body>x</body></html>",
                 "<html><script>alert(1)</script><head></head>",
                 "<base href='http://evil/'><meta http-equiv='refresh' content='0'>",
                 "<!-- <head> --><html><head></head><body>x</body></html>",
                 "<!doctype html>\n<html><head></head></html>"):
        out = postsafety.secure_post_html(evil)
        assert out.startswith(prefix)
        body = out[len(prefix):]
        assert "<!-- <head>" not in out[:len(prefix)]
        assert not body.lower().lstrip().startswith("<!doctype")
        assert out.count(postsafety.CSP_META) == 1
        assert "refresh" not in body.lower()


def test_every_meta_with_http_equiv_is_removed():
    evil = [
        '<meta http-equiv="refresh" content="0;url=https://x">',
        "<META HTTP-EQUIV=Refresh CONTENT='0;url=https://x'>",
        "<meta http-equiv=refresh content=0;url=https://x>",
        '<meta content="a>b" http-equiv="refresh">',
        '<meta\nhttp-equiv\n=\n"refresh"\ncontent="0">',
        "<meta/http-equiv=refresh content=0>",
        '<meta http-equiv="set-cookie" content="a=b">',
        "<me<meta http-equiv=x>ta http-equiv=refresh content=0>",
    ]
    for tag in evil:
        out = postsafety.secure_post_html("<head>" + tag + "</head><p>ok</p>")
        assert out == postsafety.PREFIX + "<head></head><p>ok</p>", tag
    keep = '<meta name="viewport" content="width=device-width"><meta charset="utf-8">'
    assert postsafety.secure_post_html(keep) == postsafety.PREFIX + keep


def test_meta_tags_a_browser_reads_are_removed():
    for tag in ('<meta content="0;url=https://x/"http-equiv=refresh>',
                "<meta a\"b http-equiv=refresh content=0;url=https://x>",
                "<meta content='0'HTTP-EQUIV='refresh'>",
                "<meta http-equiv=refresh/>",
                "<meta/http-equiv=refresh/>"):
        out = postsafety.secure_post_html("<p>a</p>" + tag + "<p>b</p>")
        assert out == postsafety.PREFIX + "<p>a</p><p>b</p>", tag


def test_meta_inside_another_tags_quoted_value_or_a_comment_is_still_checked():
    html = '<!-- <meta title=" --><meta http-equiv=refresh content=0>"> -->'
    out = postsafety.secure_post_html(html)
    assert "refresh" not in out[len(postsafety.PREFIX):]
    out = postsafety.secure_post_html('<meta title="<meta http-equiv=refresh>">')
    assert "refresh" not in out[len(postsafety.PREFIX):]


def test_meta_names_are_compared_exactly():
    for tag in ("<meta http\x00-equiv=refresh content=0>",
                "<meta name=viewport content=\"http-equiv=refresh\">",
                "<meta http-equivalent=refresh>",
                "<meta http-equiv=refresh"):  # no closing ">": browsers drop it
        assert postsafety.secure_post_html(tag) == postsafety.PREFIX + tag, tag


def test_prose_and_escaped_code_naming_http_equiv_stay_as_written():
    for text in ("<p>http-equiv</p>", "&lt;meta http-equiv=x&gt;",
                 "<pre><code>&lt;meta http-equiv=refresh&gt;</code></pre>"):
        assert postsafety.secure_post_html(text) == postsafety.PREFIX + text


def test_model_text_never_precedes_the_csp():
    out = postsafety.secure_post_html("MODEL<script>x</script><head>")
    assert out.index("MODEL") > out.index(postsafety.CSP_META)



def test_saved_post_carries_the_csp(main_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "_session_post_dir", lambda base: str(tmp_path))
    monkeypatch.setattr(main_mod, "_record_provenance", lambda d, h: h)
    monkeypatch.setattr(main_mod.webbrowser, "register", lambda *a, **k: None)
    monkeypatch.setattr(main_mod.webbrowser, "get",
                        lambda *a, **k: type("B", (), {"open": lambda s, u: None})())
    main_mod.save_and_open_blogpost_content(
        "<html><head></head><body><script>fetch('http://x')</script></body></html>", [], "t")
    saved = (tmp_path / "index.html").read_text()
    assert "Content-Security-Policy" in saved


def _built_docs(root):
    import json
    import build_index
    out = build_index.build(str(root), str(root / "out.html"), quiet=True)
    page = Path(out).read_text()
    raw = page.split("const DOCS = ", 1)[1].split(";\nconst META", 1)[0]
    return {d["h"]: d for d in json.loads(raw.replace("<\\/", "</"))}


def test_index_frames_only_posts_with_the_csp_prefix_without_sandbox(tmp_path):
    new = tmp_path / "new_20260101"
    old = tmp_path / "old_20250101"
    new.mkdir()
    old.mkdir()
    (new / "index.html").write_text(
        postsafety.secure_post_html("<title>n</title><p>x</p>"), encoding="utf-8")
    (old / "index.html").write_text("<title>o</title><script>1</script>", encoding="utf-8")
    (tmp_path / "loose_20240101.html").write_text(
        "<title>l</title><p>y</p>", encoding="utf-8")
    # A file that only mentions the policy later on is not a secured post.
    (tmp_path / "late_20240202.html").write_text(
        "<p>z</p>" + postsafety.PREFIX, encoding="utf-8")
    docs = _built_docs(tmp_path)
    assert docs["new_20260101/index.html"]["csp"] is True
    assert docs["old_20250101/index.html"]["csp"] is False
    assert docs["loose_20240101.html"]["csp"] is False
    assert docs["late_20240202.html"]["csp"] is False


def test_index_frame_is_always_sandboxed_and_same_origin_only_for_csp_posts():
    page = (TOOL_DIR / "assets" / "index_template.html").read_text()
    plain = "allow-scripts allow-popups allow-popups-to-escape-sandbox"
    csp = "allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox"
    tag = page.split('<iframe id="frame"', 1)[1].split(">", 1)[0]
    assert f'sandbox="{plain}"' in tag
    assert f'const SANDBOX_PLAIN = "{plain}";' in page
    assert f'const SANDBOX_CSP = "{csp}";' in page
    assert '$("frame").setAttribute("sandbox", d.csp ? SANDBOX_CSP : SANDBOX_PLAIN);' in page
    assert "same-origin" not in plain
    assert "allow-top-navigation" not in page
    assert "removeAttribute(\"sandbox\")" not in page
    assert "removeAttribute('sandbox')" not in page
    assert postsafety.secure_post_html("<p>x</p>").startswith(postsafety.PREFIX)


def test_template_inline_mathjax_config_matches_the_allowed_hash():
    page = (TOOL_DIR / "assets" / "template.html").read_text()
    inline = re.findall(r"^<script>(.*?)</script>", page, re.S | re.M)
    assert inline == [postsafety.MATHJAX_CONFIG]


def test_raw_text_file_of_the_user_is_not_deleted(main_mod, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("my own notes\n")
    assert main_mod.read_raw_text(str(notes)) == "my own notes"
    assert notes.exists()


def test_raw_text_file_marked_as_temp_is_deleted(main_mod, tmp_path):
    temp = tmp_path / "sb_text.txt"
    temp.write_text("pasted\n")
    assert main_mod.read_raw_text(str(temp), is_temp=True) == "pasted"
    assert not temp.exists()


def test_raw_text_is_temp_flag_defaults_off(main_mod, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "--raw-text-file", "n.txt"])
    assert main_mod.parse_arguments().raw_text_is_temp is False


def test_root_dir_is_appended_not_put_ahead_of_the_stdlib(main_mod, monkeypatch):
    import importlib.util
    root = os.path.dirname(os.path.dirname(str(TOOL_DIR)))
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != root])
    spec = importlib.util.spec_from_file_location("sb_main_path_test", TOOL_DIR / "main.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "sb_main_path_test", mod)
    spec.loader.exec_module(mod)
    assert sys.path[-1] == root
    assert sys.path.index(root) > sys.path.index(os.path.dirname(os.__file__))


def test_dialog_command_marks_its_pasted_text_file_as_temp(main_mod):
    cmd = main_mod.build_dialog_command(
        {"texts": ["a", "b"], "files": ["n.pdf"], "images": ["i.png"]})
    path = cmd[cmd.index("--raw-text-file") + 1]
    try:
        assert cmd[cmd.index("--raw-text-file") + 2] == "--raw-text-is-temp"
        assert open(path, encoding="utf-8").read() == "a\n\n=== TEXT ENTRY ===\nb"
        assert cmd[cmd.index("--text-files") + 1] == "n.pdf"
        assert cmd[cmd.index("--image-files") + 1] == "i.png"
    finally:
        os.unlink(path)
    assert "--raw-text-file" not in main_mod.build_dialog_command({"files": ["n.pdf"]})


def test_image_rename_only_touches_exact_attribute_values():
    html = ('<img src="fig.png"><img src=\'myfig.png\'><a href="fig.png">fig.png</a>'
            '<p>see fig.png</p>')
    out = postsafety.rewrite_image_refs(html, [("fig.png", "fig_1.png")])
    assert out == ('<img src="fig_1.png"><img src=\'myfig.png\'><a href="fig_1.png">fig.png</a>'
                   '<p>see fig.png</p>')


def test_two_images_with_the_same_name_keep_their_own_files():
    html = '<img src="fig.png"><img src="fig.png">'
    out = postsafety.rewrite_image_refs(
        html, [("fig.png", "fig.png"), ("fig.png", "fig_2.png")])
    assert out == '<img src="fig.png"><img src="fig_2.png">'


def test_long_names_are_capped_at_a_character_boundary(tmp_path):
    for wanted in ("a" * 300 + ".png", "ä" * 200 + ".png", "ä" * 51 + "x" * 300):
        name = postsafety.safe_image_name(str(tmp_path), wanted)
        assert len(name.encode("utf-8")) <= 100
        name.encode("utf-8").decode("utf-8")
    assert postsafety.safe_image_name(str(tmp_path), "a" * 300 + ".png").endswith(".png")
    (tmp_path / ("a" * 94 + ".png")).write_bytes(b"x")
    assert len(postsafety.safe_image_name(str(tmp_path), "a" * 300 + ".png").encode()) <= 100


def test_files_the_post_folder_writes_are_reserved(tmp_path):
    for wanted in ("index.html", "INDEX.HTML", "source.json"):
        name = postsafety.safe_image_name(str(tmp_path), wanted)
        assert name.lower() not in postsafety.RESERVED_NAMES
    assert postsafety.safe_image_name(str(tmp_path), "index.html") == "index_2.html"


def _rw(html, wanted="fig.png", saved="fig_2.png"):
    return postsafety.rewrite_image_refs(html, [(wanted, saved)])


def test_image_rename_covers_srcset_poster_and_unquoted_values():
    assert _rw('<img srcset="fig.png 1x, fig.png 2x, other.png 3x">') == \
        '<img srcset="fig_2.png 1x, fig_2.png 2x, other.png 3x">'
    assert _rw('<img srcset="fig.png">') == '<img srcset="fig_2.png">'
    assert _rw('<img srcset="myfig.png 1x">') == '<img srcset="myfig.png 1x">'
    assert _rw('<video poster="fig.png">') == '<video poster="fig_2.png">'
    assert _rw("<img src=fig.png>") == "<img src=fig_2.png>"
    assert _rw("<img src=myfig.png>") == "<img src=myfig.png>"


def test_image_rename_covers_css_urls_in_style_attributes_and_blocks():
    for form in ("url(fig.png)", "url('fig.png')", 'url("fig.png")'):
        out = _rw(f'<div style="background:{form}">'.replace('"fig.png"', "'fig.png'"))
        assert "fig_2.png" in out and "fig.png" not in out.replace("fig_2.png", "")
        out = _rw(f"<style>.a{{background:{form}}}</style>")
        assert out == f"<style>.a{{background:{form.replace('fig.png', 'fig_2.png')}}}</style>"
    assert _rw("<style>.a{background:url(myfig.png)}</style>") == \
        "<style>.a{background:url(myfig.png)}</style>"
    assert _rw("<p>url(fig.png)</p>") == "<p>url(fig.png)</p>"


def test_image_rename_keeps_a_leading_dot_slash():
    assert _rw('<img src="./fig.png">') == '<img src="./fig_2.png">'
    assert _rw("<img src=./fig.png>") == "<img src=./fig_2.png>"
    assert _rw('<img src="./myfig.png">') == '<img src="./myfig.png">'


def test_duplicate_names_follow_document_order_across_forms():
    html = ('<img src="fig.png"><div style="background:url(fig.png)">'
            '<img srcset="fig.png 2x">')
    out = postsafety.rewrite_image_refs(
        html, [("fig.png", "fig.png"), ("fig.png", "fig_2.png")])
    assert out == ('<img src="fig.png"><div style="background:url(fig_2.png)">'
                   '<img srcset="fig_2.png 2x">')



def test_data_src_and_prose_are_not_image_references():
    html = ('<img data-src="fig.png"><p>x src="fig.png" in prose</p>'
            '<script>var s = \'<b src="fig.png">\';</script><!-- <img src="fig.png"> -->'
            '<img src="fig.png"><img src="fig.png">')
    out = postsafety.rewrite_image_refs(
        html, [("fig.png", "fig.png"), ("fig.png", "fig_2.png")])
    assert out.startswith(html[:html.index('<img src="fig.png"><img')])
    assert out.endswith('<img src="fig.png"><img src="fig_2.png">')


def test_self_closing_unquoted_value_is_rewritten():
    out = postsafety.rewrite_image_refs("<img src=fig.png/>", [("fig.png", "fig_2.png")])
    assert out == "<img src=fig_2.png/>"
    out = postsafety.rewrite_image_refs("<a href=x/y.png>", [("x/y.png", "z.png")])
    assert out == "<a href=z.png>"


def test_a_link_around_an_image_does_not_shift_duplicate_names():
    renames = [("x.png", "x.png"), ("x.png", "x_2.png")]
    html = '<a href="x.png"><img src="x.png"></a><img src="x.png"><a href="x.png">big</a>'
    assert postsafety.rewrite_image_refs(html, renames) == (
        '<a href="x.png"><img src="x.png"></a><img src="x_2.png"><a href="x.png">big</a>')
    assert postsafety.rewrite_image_refs('<a href="y.png">y</a>', [("y.png", "y_2.png")]) == (
        '<a href="y_2.png">y</a>')


def test_reference_right_after_a_quoted_value_is_rewritten():
    renames = [("fig.png", "fig_2.png")]
    assert postsafety.rewrite_image_refs('<img alt="x"src="fig.png">', renames) == (
        '<img alt="x"src="fig_2.png">')


def test_suggested_names_are_unique_before_the_post_is_written():
    names = postsafety.unique_image_names(
        ["fig.png", "fig.png", "../FIG.png", "index.html", "", "a b.png"])
    assert names == ["fig.png", "fig_2.png", "FIG_3.png", "index_2.html", "image.png", "a_b.png"]
    assert len({n.lower() for n in names}) == len(names)


def test_securing_a_secured_post_changes_nothing():
    once = postsafety.secure_post_html("<html><head></head><body><p>x</p></body></html>")
    assert postsafety.secure_post_html(once) == once
    assert postsafety.secure_post_html(postsafety.secure_post_html(once)) == once


def test_a_failed_temp_delete_keeps_the_text(main_mod, tmp_path, monkeypatch):
    temp = tmp_path / "pasted.txt"
    temp.write_text("pasted", encoding="utf-8")
    def refuse(path):
        raise PermissionError(path)
    monkeypatch.setattr(main_mod.os, "remove", refuse)
    assert main_mod.read_raw_text(str(temp), is_temp=True) == "pasted"


def test_the_old_skills_temp_file_is_still_deleted(main_mod, tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    old = tmp_path / "sb_text.txt"
    old.write_text("pasted", encoding="utf-8")
    assert main_mod.read_raw_text(str(old)) == "pasted"
    assert not old.exists()
    other = tmp_path / "notes.txt"
    other.write_text("mine", encoding="utf-8")
    main_mod.read_raw_text(str(other))
    assert other.exists()
    elsewhere = tmp_path / "sub"
    elsewhere.mkdir()
    (elsewhere / "sb_text.txt").write_text("mine", encoding="utf-8")
    main_mod.read_raw_text(str(elsewhere / "sb_text.txt"))
    assert (elsewhere / "sb_text.txt").exists()
