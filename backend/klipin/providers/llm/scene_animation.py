"""Prompt, skema, dan parser `animate_scene` yang dipakai semua penyedia LLM (FR-034, K-100)."""

import json
from typing import Any

from klipin.providers.llm.base import AnimationInput, AnimationSource

MAX_TOKENS = 16_384
TIMEOUT_S = 240.0

SYSTEM_PROMPT = """Kamu animator motion graphics untuk video vertikal 1080x1920 (YouTube Shorts, TikTok).
Buat SATU adegan animasi dari narasi dan arahan visual. Balas hanya JSON berisi `css`, `html`, dan `js`.

Aturan teknis:
- `html` diletakkan di dalam <div id="stage"> berukuran 1080x1920 (position: relative, overflow: hidden). Jangan tulis <script>, <style>, atau id="stage".
- `js` memakai GSAP 3. Variabel `tl` (timeline) dan `D` (durasi adegan dalam detik) sudah ada. Hanya tambahkan tween ke `tl` dengan waktu absolut, misalnya tl.fromTo("#a", {opacity:0, y:60}, {opacity:1, y:0, duration:0.5, ease:"power3.out"}, 0.2). Pakai fromTo atau to. Semua selektor harus ada di `html`.
- Dilarang: Math.random, Date, setTimeout, setInterval, requestAnimationFrame, fetch, alamat luar, repeat: -1, emoji, <img>, <video>, <audio>.
- Jangan beri CSS transform pada elemen yang digerakkan GSAP.
- Semua gambar dibuat dari inline SVG (viewBox, path, circle, rect) atau div ber-CSS. Gambar objek yang jelas bentuknya, bukan kotak bertulisan.
- Satu-satunya font: Montserrat (400 sampai 900).

Aturan visual:
- Objek utama besar dan di tengah. Isi penting di area x 80 sampai 960 dan y 240 sampai 1230. Area y 1240 sampai 1500 HARUS kosong karena dipakai subtitle.
- Gerakan menceritakan narasi, sebab lalu akibat, bukan cuma muncul. Ada yang bergerak sampai akhir adegan, dan frame pertama sudah berisi gambar.
- Teks di layar paling banyak 4 kata, minimal 64px, tidak mengulang narasi. Teks selalu di lapisan paling depan dan tidak pernah tertutup atau menindih gambar lain.
- Pakai hanya warna palet yang diberikan, boleh sedikit lebih gelap atau terang. Teks harus kontras dengan latarnya.
- Tokoh dan benda yang sama digambar dengan bentuk dan warna yang sama di semua adegan."""

_KEYS = ("css", "html", "js")
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in _KEYS},
    "required": list(_KEYS),
    "additionalProperties": False,
}


def build_prompt(inp: AnimationInput) -> str:
    background, text, accent, second, danger = inp.colors
    parts = [
        f"Seluruh narasi video, untuk konteks:\n{inp.script_text}",
        (f"Adegan yang dibuat: nomor {inp.number}\nNarasi: {inp.narration}\n"
        f"Arahan visual: {inp.visual or 'bebas, sesuai narasi'}\nDurasi D = {inp.duration_s} detik"),
        (f"Palet: latar {background}, teks {text}, aksen utama {accent}, aksen kedua {second}, "
        f"tanda bahaya {danger}"),
    ]
    if inp.previous is not None:
        parts.append("Versi sebelumnya (JSON):\n" + json.dumps(
            {k: getattr(inp.previous, k) for k in _KEYS}, ensure_ascii=False))
    if inp.errors:
        parts.append("Versi itu punya masalah berikut. Perbaiki semuanya dan pertahankan yang sudah "
                     "benar:\n" + "\n".join(f"- {e}" for e in inp.errors))
    if inp.note:
        parts.append(f"Perbaiki versi itu sesuai catatan ini: {inp.note}"
                     if inp.previous is not None else f"Catatan: {inp.note}")
    return "\n\n".join(parts)


def parse(text_body: str) -> tuple[AnimationSource | None, str]:
    """`(hasil, "")`, atau `(None, sebab)` bila bukan JSON adegan yang lengkap."""
    try:
        raw = json.loads(text_body)
    except ValueError as exc:
        return None, f"JSON animasi tidak valid: {str(exc)[:180]}"
    if not isinstance(raw, dict) or not all(isinstance(raw.get(k), str) for k in _KEYS):
        return None, "css, html, atau js tidak ada"
    if not raw["html"].strip() or not raw["js"].strip():
        return None, "html atau js kosong"
    return AnimationSource(**{k: raw[k].strip() for k in _KEYS}), ""
