import { expect, test } from "@playwright/test";

/**
 * T-057: Tes E2E Playwright untuk UF-01 (Impor VOD), UF-03 (Review & Edit Klip),
 * dan UF-04 cabang manual (Render, Dialog Unggah P-08, Paket Unggah, Tandai sudah diposting).
 */
test("UF-01 -> UF-03 -> UF-04 (manual) end-to-end dengan KLIPIN_PROVIDERS=fake", async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => {
    pageErrors.push(String(err));
  });

  // ── UF-01: P-01 Beranda -> inspect -> Impor VOD -> P-04 pipeline selesai ──
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Beranda" })).toBeVisible();

  const urlInput = page.getByLabel("Tempel link VOD atau live YouTube/Kick");
  await urlInput.fill("https://www.youtube.com/watch?v=e2eVodDemo01");

  const importBtn = page.getByRole("button", { name: "Impor VOD" });
  await expect(importBtn).toBeEnabled();
  await importBtn.click();

  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Siap direview")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("Unduh ✓")).toBeVisible();
  await expect(page.getByText("Layout ✓")).toBeVisible();
  await expect(page.getByText("Transkripsi ✓")).toBeVisible();
  await expect(page.getByText("Skor ✓")).toBeVisible();

  // ── UF-03: Review & Editor terpadu di P-04 -> geser posisi subtitle -> judul -> Setujui ──
  await page.getByRole("tab", { name: "Subtitle" }).click();
  await expect(page.getByText("halo").first()).toBeVisible();
  const posXSlider = page.getByLabel("Posisi horizontal (X)");
  await expect(posXSlider).toBeVisible();
  await posXSlider.fill("35");
  await posXSlider.dispatchEvent("pointerup");
  await expect(page.getByText("Tersimpan")).toBeVisible();

  await page.getByRole("tab", { name: "Skor" }).click();
  const titleInput = page.getByLabel(/Judul Klip/i);
  await titleInput.fill("Momen E2E Terbaik");
  await titleInput.blur();
  await expect(page.getByText("Tersimpan")).toBeVisible();

  await page.getByRole("button", { name: "Setujui (A)" }).click();
  await expect(page.getByText("Momen E2E Terbaik").first()).toBeVisible();

  // ── UF-04 (manual): Render MP4 9:16 -> Dialog Unggah P-08 -> Paket -> Tandai diposting ──
  const renderBtn = page.getByRole("button", { name: "Render (R)" });
  await expect(renderBtn).toBeVisible();
  await renderBtn.click();

  const uploadBtn = page.getByRole("button", { name: "Unggah (U)" });
  await expect(uploadBtn).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("link", { name: "Unduh MP4" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Unduh .srt" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Buka folder" })).toBeVisible();

  await uploadBtn.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();

  // Centang TikTok dan YouTube; draf caption otomatis terisi (FR-027) & mode Otomatis nonaktif.
  await dialog.getByRole("checkbox", { name: "TikTok" }).check();
  await dialog.getByRole("checkbox", { name: "YouTube" }).check();
  await expect(dialog.getByRole("button", { name: "Buat ulang draf" }).first()).toBeVisible();
  await expect(dialog.getByText("Hubungkan akun TikTok dulu untuk unggah otomatis.")).toBeVisible();

  // Tunggu draf otomatis selesai dimuat jika sedang berjalan, lalu siapkan paket.
  await expect(dialog.getByText("Menyiapkan caption…")).toHaveCount(0);
  const prepareBtn = dialog.getByRole("button", { name: "Siapkan paket" });
  await expect(prepareBtn).toBeEnabled();
  await prepareBtn.click();

  await expect(dialog.getByText(/Paket siap\. Unduh video, salin caption, lalu posting di TikTok/i)).toBeVisible();
  await expect(dialog.getByText(/Paket siap\. Unduh video, salin caption, lalu posting di YouTube/i)).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Buka halaman upload TikTok" })).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Buka halaman upload YouTube" })).toBeVisible();

  // Tandai TikTok sudah diposting dengan URL valid (FR-026).
  const tiktokCard = dialog.locator("div.space-y-2.rounded-card").filter({ hasText: "TikTok" }).first();
  await tiktokCard.getByLabel("URL postingan (opsional)").fill("https://www.tiktok.com/@e2euser/video/1234567890");
  await tiktokCard.getByRole("button", { name: "Tandai sudah diposting" }).click();

  await expect(tiktokCard.getByText("Terposting ke TikTok")).toBeVisible();
  await expect(tiktokCard.getByRole("link", { name: "Lihat postingan" })).toBeVisible();

  await dialog.getByRole("button", { name: "Tutup", exact: true }).click();
  await expect(dialog).not.toBeVisible();

  // Badge unggahan TikTok tampil di daftar Klip P-04.
  await expect(page.getByText("TT").first()).toBeVisible();

  // Rute lama #/clips/:id/edit tetap mengalihkan ke halaman terpadu.
  const streamUrl = page.url();
  const streamMatch = /#\/streams\/(\d+)/.exec(streamUrl);
  expect(streamMatch).toBeTruthy();
  const clipId = await page.evaluate(async (sid) => {
    const token = document.querySelector('meta[name="klipin-token"]')?.getAttribute("content") ?? "";
    const res = await fetch(`/api/v1/streams/${sid}/clips`, { headers: { "X-Klipin-Token": token } });
    const data = await res.json();
    return data.items[0]?.id as number;
  }, streamMatch![1]);
  await page.goto(`/#/clips/${clipId}/edit`);
  await expect(page).toHaveURL(new RegExp(`#/streams/${streamMatch![1]}\\?clip=${clipId}&tab=layout$`));

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
