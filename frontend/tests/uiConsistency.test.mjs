// Penjaga konsistensi UI (K-111): peran yang sama memakai komponen dan token yang sama di semua halaman.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { test } from "node:test";

const ROOT = join(import.meta.dirname, "..", "src");
const files = readdirSync(ROOT, { recursive: true })
  .filter((f) => /\.tsx?$/.test(f))
  .map((f) => ({
    name: relative(ROOT, join(ROOT, f)).split(sep).join("/"),
    // komentar dibuang supaya hanya kode dan teks UI yang diperiksa
    text: readFileSync(join(ROOT, f), "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, ""))
      .replace(/(^|[\s;{(,])\/\/.*$/gm, "$1"),
  }));

function find(pattern, allowed = []) {
  return files
    .filter((f) => !allowed.includes(f.name))
    .flatMap((f) => f.text.split("\n").flatMap((line, i) => (pattern.test(line) ? [`${f.name}:${i + 1} ${line.trim()}`] : [])));
}

const RULES = [
  ["ikon memakai lucide, bukan emoji atau simbol teks",
    /[\u{1F300}-\u{1FAFF}\u2190-\u21FF\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF]/u,
    ["components/Shortcuts.tsx"]], // nama tombol panah di daftar pintasan
  ["judul halaman memakai PageTitle", /<h1\b/, ["components/ui/page-title.tsx", "pages/P04ReviewKlip.tsx"]], // bar editor layar penuh
  ["dialog memakai Modal atau ConfirmAlert", /<dialog\b/, ["components/Modal.tsx"]],
  ["kolom isian memakai inputClass", /border-input/, ["components/ui/input.tsx"]],
  ["tulisan tidak lebih kecil dari 11 px", /text-\[(\d|10)px\]/],
  ["warna dari token, bukan hex di kelas", /(text|bg|border|ring|fill|stroke)-\[#/],
  ["bayangan dari token", /shadow-\[/],
  ["istilahnya render, bukan ekspor", /\b(Hasil ekspor|Diekspor|Ekspor)\b/],
  ["tombol memakai Button atau buttonVariants", /inline-flex min-h-\d+[^"`]*rounded-input/],
  ["pintasan memakai Kbd", /<kbd\b/, ["components/ui/kbd.tsx"]],
  ["kode halaman P-xx tidak tampil di layar", /\bP-\d\d\b/],
];

for (const [rule, pattern, allowed] of RULES) {
  test(rule, () => assert.deepEqual(find(pattern, allowed), []));
}
