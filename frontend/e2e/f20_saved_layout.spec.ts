import { expect, test, type Page } from "@playwright/test";

/** FR-030 Layout Tersimpan: simpan susunan Klip A dari tab Layout, terapkan ke Klip B. */

async function apiCall<T>(page: Page, path: string, method = "GET", body?: unknown): Promise<T> {
  return page.evaluate(
    async ({ path, method, body }) => {
      const token = document.querySelector('meta[name="klipin-token"]')?.getAttribute("content") ?? "";
      const res = await fetch(`/api/v1${path}`, {
        method,
        headers: { "X-Klipin-Token": token, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`${method} ${path} -> ${res.status} ${await res.text()}`);
      return res.json();
    },
    { path, method, body },
  ) as Promise<T>;
}

test("FR-030: simpan layout dari satu klip lalu terapkan ke klip lain", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill("https://www.youtube.com/watch?v=e2eLayout01");
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  const streamId = Number(/#\/streams\/(\d+)/.exec(page.url())![1]);

  // Klip A: preset Gaming + teks bebas; Klip B: klip manual baru tanpa susunan.
  const list = await apiCall<{ items: { id: number; start_ms: number; end_ms: number }[] }>(
    page, `/streams/${streamId}/clips?sort=start`);
  const clipA = list.items[0];
  const clipB = await apiCall<{ id: number }>(page, `/streams/${streamId}/clips`, "POST", {
    start_ms: clipA.start_ms, end_ms: clipA.start_ms + 20_000,
  });
  const presets = await apiCall<{ items: { id: number; code: string }[] }>(page, "/layout-presets");
  const gaming = presets.items.find((p) => p.code === "gaming")!.id;
  await apiCall(page, `/clips/${clipA.id}`, "PATCH", { layout_preset_id: gaming });
  await apiCall(page, `/clips/${clipA.id}/edit`, "PUT", {
    layers: [], source_volume_pct: 90,
    texts: [{ text: "JUDUL E2E", start_ms: 0, duration_ms: 2_000, x_pct: 50, y_pct: 20, font_size: 80,
              color: "#FFFFFF", outline_color: "#000000", outline_width: 4 }],
  });

  // Simpan dari tab Layout Klip A.
  await page.goto(`/#/streams/${streamId}/editor?clip=${clipA.id}&tab=layout`);
  await page.reload(); // `clip` & `tab` dibaca saat halaman dimuat
  await expect(page.getByText("Belum ada layout tersimpan.", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Simpan layout ini…" }).click();
  const saveDialog = page.getByRole("dialog", { name: "Simpan layout" });
  await saveDialog.getByLabel("Nama layout").fill("Gaming E2E");
  await saveDialog.getByRole("button", { name: "Simpan layout" }).click();
  await expect(page.getByText('Layout "Gaming E2E" disimpan.')).toBeVisible();
  await expect(page.getByLabel("Pilih layout")).toHaveValue(/\d+/);

  // Nama ganda ditolak dengan pesan server, dialog tetap terbuka.
  await page.getByRole("button", { name: "Simpan layout ini…" }).click();
  await saveDialog.getByLabel("Nama layout").fill("gaming e2e");
  await saveDialog.getByRole("button", { name: "Simpan layout" }).click();
  await expect(saveDialog.getByText("Nama layout sudah dipakai.")).toBeVisible();
  await saveDialog.getByRole("button", { name: "Batal" }).click();

  // Terapkan ke Klip B (belum punya lapisan/teks: tanpa konfirmasi).
  await page.goto(`/#/streams/${streamId}/editor?clip=${clipB.id}&tab=layout`);
  await page.reload(); // `clip` & `tab` dibaca saat halaman dimuat
  await expect(page.getByLabel("Pilih layout")).toBeVisible();
  await page.getByRole("button", { name: "Terapkan", exact: true }).click();
  await expect(page.getByText('Layout "Gaming E2E" diterapkan ke 1 klip.')).toBeVisible();

  const b = await apiCall<{ layout_preset: { code: string }; texts: { text: string }[]; source_volume_pct: number }>(
    page, `/clips/${clipB.id}`);
  expect(b.layout_preset.code).toBe("gaming");
  expect(b.texts.map((t) => t.text)).toEqual(["JUDUL E2E"]);
  expect(b.source_volume_pct).toBe(90);

  // Klip B kini punya teks: menerapkan lagi meminta konfirmasi.
  await page.getByRole("button", { name: "Terapkan", exact: true }).click();
  const confirm = page.getByRole("alertdialog", { name: "Terapkan layout" });
  await expect(confirm.getByText(/akan diganti dengan layout "Gaming E2E"/)).toBeVisible();
  await confirm.getByRole("button", { name: "Batal" }).click();

  // Pratinjau dua panel: panel konten ikut ke awal klip walau selesai dimuat lebih dulu dari cam.
  const clipC = await apiCall<{ id: number }>(page, `/streams/${streamId}/clips`, "POST", {
    start_ms: 4_000, end_ms: 19_000,
  });
  await apiCall(page, `/clips/${clipC.id}`, "PATCH", { layout_preset_id: gaming });
  await apiCall(page, `/clips/${clipC.id}/regions`, "PUT", {
    regions: [{ role: "cam", x: 0.7, y: 0, w: 0.3, h: 0.3 }, { role: "content", x: 0.1, y: 0, w: 0.6, h: 1 }],
  });
  await page.addInitScript(() => {
    window.addEventListener("loadedmetadata", (e) => {
      const video = e.target as HTMLVideoElement;
      if (video.muted || video.dataset.tertunda) return;
      video.dataset.tertunda = "1";
      e.stopImmediatePropagation();
      setTimeout(() => video.dispatchEvent(new Event("loadedmetadata")), 1_000);
    }, true);
  });
  await page.goto(`/#/streams/${streamId}/editor?clip=${clipC.id}`);
  await page.reload();
  await expect(page.locator("video")).toHaveCount(2);
  await expect.poll(() => page.locator("video").evaluateAll(
    (els) => els.map((v) => Math.round((v as HTMLVideoElement).currentTime)))).toEqual([4, 4]);

  // Server E2E dipakai bersama spec lain: hapus data tes ini.
  const saved = await apiCall<{ items: { id: number }[] }>(page, "/saved-layouts");
  for (const item of saved.items) await apiCall(page, `/saved-layouts/${item.id}`, "DELETE");
  await apiCall(page, `/streams/${streamId}?confirm=true`, "DELETE");

  expect(pageErrors).toEqual([]);
});
