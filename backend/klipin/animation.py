"""Animasi adegan yang ditulis LLM: palet, pemeriksaan, dan halaman HyperFrames (FR-034, K-100).

Isi adegan dianggap tidak tepercaya: Klipin yang menulis kerangka halamannya, CSP menutup
jaringan, dan `problems` menolak pola yang dilarang sebelum Chrome membukanya.
"""

import re
import shutil
from pathlib import Path

from klipin.config import ROOT_DIR
from klipin.providers.llm.base import AnimationSource

FPS = 30
MAX_SOURCE_CHARS = 60_000
GSAP = ROOT_DIR / "frontend" / "node_modules" / "gsap" / "dist" / "gsap.min.js"
FONT = ROOT_DIR / "fonts" / "Montserrat.ttf"

# Urutan warna: latar, terang/teks, aksen utama, aksen kedua, bahaya.
PALETTES: dict[str, tuple[str, tuple[str, str, str, str, str]]] = {
    "navy": ("Biru tua dan oranye", ("#14213D", "#F4F1DE", "#FCA311", "#2A9D8F", "#E63946")),
    "forest": ("Hijau tua dan kuning", ("#12372A", "#FBFADA", "#F2C14E", "#7FB069", "#E4572E")),
    "maroon": ("Merah marun dan krem", ("#3D1017", "#F7EDE2", "#F5CB5C", "#84A59D", "#F28482")),
    "paper": ("Kertas terang dan merah", ("#F7F3E9", "#1F2421", "#E4572E", "#2E86AB", "#C1121F")),
}
DEFAULT_PALETTE = "navy"

CSP = ("default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-src 'none'; "
       "object-src 'none'; form-action 'none'")

# (pola, penjelasan untuk LLM). Dicek di gabungan css + html + js.
_BANNED = [
    (r"<\s*(script|style|iframe|object|embed|link|meta|base|img|video|audio|form)\b",
     "elemen {0} dilarang"),
    (r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|importScripts|Worker|eval)\b\s*\(?",
     "{0} dilarang"),
    (r"\bimport\s*\(|@import\b", "import dilarang"),
    (r"\bnew\s+Function\b", "new Function dilarang"),
    (r"\b(setTimeout|setInterval|requestAnimationFrame)\b", "{0} dilarang, pakai timeline tl"),
    (r"\bMath\s*\.\s*random\b", "Math.random dilarang"),
    (r"\bDate\b\s*[.(]|\bperformance\s*\.\s*now\b", "waktu nyata dilarang"),
    (r"\brepeat\s*:\s*-\s*1\b", "repeat: -1 dilarang, pakai jumlah ulangan tertentu"),
    (r"\b(?:window|document|self|top|parent)\s*\.\s*(?:location|cookie|open)\b|\blocation\s*[.=]",
     "akses location, cookie, dan open dilarang"),
    (r"(?<!xmlns=[\"'])(?<!xmlns:xlink=[\"'])\bhttps?://(?!www\.w3\.org/)", "alamat luar dilarang"),
    (r"url\(\s*[\"']?(?!#|data:)", "url() ke file dilarang"),
    ("[\U0001F300-\U0001FAFF☀-➿]", "emoji dilarang"),
]


def problems(source: AnimationSource) -> list[str]:
    """Pelanggaran yang membuat adegan tidak boleh dirender; kosong = aman dibuka."""
    text = f"{source.css}\n{source.html}\n{source.js}"
    found = []
    if len(text) > MAX_SOURCE_CHARS:
        found.append(f"isi adegan terlalu panjang (maksimal {MAX_SOURCE_CHARS} karakter)")
    if "</" in source.css or "</script" in source.js.lower():
        found.append("css dan js tidak boleh memuat tag HTML penutup")
    for pattern, message in _BANNED:
        if m := re.search(pattern, text, re.IGNORECASE if "<" in pattern else 0):
            found.append(message.format(m[1] if m.re.groups else ""))
    return found


def page(source: AnimationSource, frames: int, palette: str) -> str:
    """Dokumen HyperFrames lengkap untuk satu adegan 1080x1920."""
    duration = round(frames / FPS, 4)
    background, text, *_ = PALETTES[palette][1]
    return f"""<!doctype html>
<html lang="id"><head><meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="viewport" content="width=1080, height=1920">
<title>Adegan</title>
<script src="gsap.min.js"></script>
<style>
@font-face{{font-family:Montserrat;src:url('Montserrat.ttf');font-weight:100 900}}
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:1080px;height:1920px;overflow:hidden;background:{background}}}
#root{{position:absolute;inset:0}}
#stage{{position:absolute;inset:0;overflow:hidden;background:{background};color:{text};font-family:Montserrat}}
{source.css}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{duration}" data-width="1080" data-height="1920">
<div id="stage" class="clip" data-start="0" data-duration="{duration}" data-track-index="0">
{source.html}
</div></div>
<script>
window.__timelines = window.__timelines || {{}};
const D = {duration};
const tl = gsap.timeline({{ paused: true }});
{source.js}
tl.set({{}}, {{}}, D);
window.__timelines["main"] = tl;
</script></body></html>
"""


def write_project(folder: Path, source: AnimationSource, frames: int, palette: str) -> None:
    """Folder kerja HyperFrames; semua yang dibutuhkan halamannya ada di dalamnya."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(page(source, frames, palette), encoding="utf-8")
    for asset in (GSAP, FONT):
        if asset.is_file():
            shutil.copyfile(asset, folder / asset.name)
