import { expect, test, type Page } from "@playwright/test";

function linearChannel(c255: number): number {
  const c = c255 / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(rgb: [number, number, number]): number {
  return (
    0.2126 * linearChannel(rgb[0]) +
    0.7152 * linearChannel(rgb[1]) +
    0.0722 * linearChannel(rgb[2])
  );
}

function contrastRatio(fg: [number, number, number], bg: [number, number, number]): number {
  const l1 = luminance(fg);
  const l2 = luminance(bg);
  const hi = Math.max(l1, l2);
  const lo = Math.min(l1, l2);
  return (hi + 0.05) / (lo + 0.05);
}

async function auditContrastOnCurrentPage(page: Page): Promise<{ checked: number; violations: string[] }> {
  const samples = await page.evaluate(() => {
    function parseRgba(str: string): [number, number, number, number] {
      const m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.]+))?\s*\)/i.exec(str);
      if (!m) return [0, 0, 0, 0];
      return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
    }

    function compositeOver(top: [number, number, number, number], bottom: [number, number, number]): [number, number, number] {
      const a = top[3];
      return [
        top[0] * a + bottom[0] * (1 - a),
        top[1] * a + bottom[1] * (1 - a),
        top[2] * a + bottom[2] * (1 - a),
      ];
    }

    function effectiveBg(el: Element | null): [number, number, number] {
      const layers: [number, number, number, number][] = [];
      let cur: Element | null = el;
      while (cur) {
        const bg = getComputedStyle(cur).backgroundColor;
        const rgba = parseRgba(bg);
        if (rgba[3] > 0) layers.push(rgba);
        cur = cur.parentElement;
      }
      let base: [number, number, number] = [15, 17, 21]; // --color-bg
      for (let i = layers.length - 1; i >= 0; i--) {
        base = compositeOver(layers[i], base);
      }
      return base;
    }

    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const results: {
      text: string;
      fg: [number, number, number];
      bg: [number, number, number];
      fontSize: number;
      fontWeight: number;
    }[] = [];

    let node: Node | null = walker.nextNode();
    while (node) {
      const txt = (node.textContent ?? "").trim();
      const el = node.parentElement;
      if (txt && el) {
        const style = getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        const hidden =
          style.display === "none" ||
          style.visibility === "hidden" ||
          rect.width === 0 ||
          rect.height === 0 ||
          el.classList.contains("sr-only");
        if (!hidden) {
          const fgRgba = parseRgba(style.color);
          const bg = effectiveBg(el);
          const fg = fgRgba[3] < 1 ? compositeOver(fgRgba, bg) : ([fgRgba[0], fgRgba[1], fgRgba[2]] as [number, number, number]);
          results.push({
            text: txt.slice(0, 40),
            fg,
            bg,
            fontSize: parseFloat(style.fontSize) || 14,
            fontWeight: Number(style.fontWeight) || 400,
          });
        }
      }
      node = walker.nextNode();
    }
    return results;
  });

  const violations: string[] = [];
  for (const s of samples) {
    const isLarge = s.fontSize >= 18 || (s.fontSize >= 14 && s.fontWeight >= 700);
    const minReq = isLarge ? 3.0 : 4.5;
    const ratio = contrastRatio(s.fg, s.bg);
    if (ratio < minReq) {
      violations.push(`"${s.text}" ratio=${ratio.toFixed(2)} < ${minReq} (fg=${s.fg.map(Math.round).join(",")}, bg=${s.bg.map(Math.round).join(",")})`);
    }
  }
  return { checked: samples.length, violations };
}

test("NFR-003 (200 Klip <= 2 dtk) & NFR-009 (keyboard + WCAG AA audit)", async ({ page }) => {
  await page.goto("/");
  const token = await page.locator('meta[name="klipin-token"]').getAttribute("content");
  expect(token).toBeTruthy();
  const headers = { "X-Klipin-Token": token! };

  // Buat stream VOD fixture & tunggu hingga ready.
  const created = await page.request.post("/api/v1/streams", {
    headers,
    data: { url: "https://www.youtube.com/watch?v=nfr200demo01", mode: "vod" },
  });
  expect(created.status()).toBe(201);
  const streamId = (await created.json()).stream.id as number;

  await expect
    .poll(
      async () => {
        const res = await page.request.get(`/api/v1/streams/${streamId}`, { headers });
        return (await res.json()).status;
      },
      { timeout: 45_000, intervals: [300, 500, 1000] },
    )
    .toBe("ready");

  // Pastikan ada tepat 200 Klip aktif untuk uji performa NFR-003.
  const listBefore = await page.request.get(`/api/v1/streams/${streamId}/clips?limit=200`, { headers });
  const existing = ((await listBefore.json()).total as number) ?? 0;
  const needed = Math.max(0, 200 - existing);
  const batchSize = 20;
  for (let start = 0; start < needed; start += batchSize) {
    const batch = Array.from({ length: Math.min(batchSize, needed - start) }, (_, idx) => {
      const n = start + idx;
      const sMs = (n % 10) * 1000;
      return page.request.post(`/api/v1/streams/${streamId}/clips`, {
        headers,
        data: { start_ms: sMs, end_ms: sMs + 18_000 },
      });
    });
    const resps = await Promise.all(batch);
    for (const r of resps) expect(r.status()).toBe(201);
  }

  // ── NFR-003: buka P-04 dengan 200 Klip, ukur waktu muat daftar + video siap ──
  const t0 = Date.now();
  await page.goto(`/#/streams/${streamId}`);
  await expect(page.getByText("Klip #").or(page.locator("[data-clip-card], button")).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /^Setujui/ })).toBeVisible();
  await expect(page.locator("video").first()).toBeVisible();
  const uiLoadMs = Date.now() - t0;
  console.log(`[NFR-003 UI] P-04 with 200 clips loaded in ${uiLoadMs} ms`);
  expect(uiLoadMs).toBeLessThanOrEqual(2000);

  // ── NFR-009 (Keyboard): ?, Esc, J, A, K, X tanpa mouse ──
  await page.locator("main").click({ position: { x: 10, y: 10 } });
  await page.keyboard.press("Shift+?");
  const shortcutDialog = page.getByRole("dialog", { name: "Pintasan keyboard" });
  await expect(shortcutDialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(shortcutDialog).not.toBeVisible();

  await page.keyboard.press("j");
  await expect(page.getByRole("button", { name: /^Setujui/ })).toBeEnabled();
  await page.keyboard.press("a");
  await expect(page.getByText(/Klip disetujui/i).first()).toBeVisible();
  // kandidat berikutnya yang belum diputuskan terbuka otomatis
  await expect(page.getByRole("button", { name: /^Setujui/ })).toBeEnabled();
  await page.keyboard.press("k");
  await expect(page.getByRole("button", { name: "Render R", exact: true })).toBeEnabled();
  await page.keyboard.press("x");
  await expect(page.getByText(/Klip ditolak/i).first()).toBeVisible();

  // ── NFR-009 (Audit kontras WCAG AA di halaman kunci) ──
  for (const route of [`/#/streams/${streamId}`, `/#/streams/${streamId}/editor`, "/#/", "/#/streams", "/#/jobs", "/#/settings", "/#/settings?tab=ai", "/#/settings?tab=klip", "/#/settings?tab=subtitle", "/#/settings?tab=sistem", "/#/ide", "/#/naskah", "/#/video", "/#/otomatis", "/#/settings?tab=faceless"]) {
    await page.goto(route);
    await page.waitForLoadState("networkidle");
    // ganti hash tidak memuat ulang halaman: tunggu judul halaman dan semua teks "Memuat…" hilang
    await expect(page.locator("main h1").first()).toBeVisible();
    await expect(page.getByText(/^Memuat/)).toHaveCount(0);
    const audit = await auditContrastOnCurrentPage(page);
    console.log(`[NFR-009 WCAG AA] ${route}: checked=${audit.checked}, violations=${audit.violations.length}`);
    expect(audit.checked).toBeGreaterThan(0);
    expect(audit.violations).toEqual([]);
  }
});
