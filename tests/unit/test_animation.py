"""Pemeriksa dan kerangka halaman animasi adegan (FR-034, K-100)."""

import pytest

from klipin import animation
from klipin.providers.llm import AnimationSource
from klipin.providers.llm import scene_animation as prompt
from klipin.providers.llm.base import AnimationInput

OK = AnimationSource(
    css="#a{position:absolute;background:url(#gradasi)}",
    html='<svg id="a" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle r="4"/></svg>',
    js='tl.fromTo("#a",{x:0},{x:9,duration:D,repeat:2},0);')


def test_clean_scene_passes():
    assert animation.problems(OK) == []


@pytest.mark.parametrize(("field", "text", "word"), [
    ("html", "<script>alert(1)</script>", "script"),
    ("html", '<IFRAME src="x"></IFRAME>', "dilarang"),
    ("html", '<img src="a.png">', "img"),
    ("html", "Halo 🚀", "emoji"),
    ("html", '<a href="https://contoh.com">x</a>', "alamat luar"),
    ("css", "@import 'x.css';", "import"),
    ("css", "#a{background:url('foto.png')}", "url()"),
    ("css", "</style><script>", "tag HTML"),
    ("js", "fetch('/api/v1/scripts')", "fetch"),
    ("js", "new XMLHttpRequest()", "XMLHttpRequest"),
    ("js", "import('x')", "import"),
    ("js", "eval('1')", "eval"),
    ("js", "new Function('1')()", "Function"),
    ("js", "setInterval(f, 10)", "setInterval"),
    ("js", "requestAnimationFrame(f)", "requestAnimationFrame"),
    ("js", "const x = Math.random()", "Math.random"),
    ("js", "const x = Date.now()", "waktu nyata"),
    ("js", "tl.to('#a',{x:1,repeat: -1})", "repeat"),
    ("js", "window.location = 'x'", "location"),
    ("js", "document.cookie", "cookie"),
    ("js", "/*" + "x" * 60_000 + "*/", "terlalu panjang"),
])
def test_banned_patterns_are_named(field, text, word):
    source = AnimationSource(**{"css": "", "html": "<p>a</p>", "js": "", field: text})
    assert any(word in p for p in animation.problems(source)), animation.problems(source)


def test_page_is_closed_to_the_network_and_sized_to_the_scene():
    html = animation.page(OK, 150, "paper")
    assert "Content-Security-Policy" in html and "connect-src 'self'" in html
    assert html.count('data-duration="5.0"') == 2 and "const D = 5.0;" in html
    assert animation.PALETTES["paper"][1][0] in html
    assert "http://" not in html.replace("http://www.w3.org/2000/svg", "") and "https://" not in html


def _input(**over) -> AnimationInput:
    return AnimationInput(**{"number": 2, "narration": "Gurita berenang.", "visual": "Laut",
                             "duration_s": 4.2, "colors": animation.PALETTES["navy"][1],
                             "script_text": "1. Halo.\n2. Gurita berenang.", **over})


def test_prompt_carries_context_palette_and_fixes():
    first = prompt.build_prompt(_input())
    assert "1. Halo." in first and "4.2 detik" in first and "#FCA311" in first
    assert "Versi sebelumnya" not in first
    fix = prompt.build_prompt(_input(previous=OK, errors=("page_error: x",), note="teks ketutup"))
    assert "Versi sebelumnya" in fix and "page_error: x" in fix and "teks ketutup" in fix


@pytest.mark.parametrize("bad", ["bukan json", "[]", '{"css":"","html":"<p/>"}',
                                 '{"css":"","html":" ","js":"a"}', '{"css":1,"html":"a","js":"a"}'])
def test_parse_rejects_incomplete(bad):
    assert prompt.parse(bad)[0] is None
