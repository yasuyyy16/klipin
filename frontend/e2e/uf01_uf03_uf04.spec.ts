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

  // ── UF-01: P-02 Stream -> inspect -> Impor VOD -> P-04 pipeline selesai ──
  await page.goto("/#/streams");
  await expect(page.getByRole("heading", { name: "Stream", exact: true })).toBeVisible();

  const urlInput = page.getByLabel("Impor stream baru");
  await urlInput.fill("https://www.youtube.com/watch?v=e2eVodDemo01");

  const importBtn = page.getByRole("button", { name: "Impor VOD" });
  await expect(importBtn).toBeEnabled();
  await importBtn.click();

  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("Unduh (selesai)")).toBeVisible();
  await expect(page.getByText("Layout (selesai)")).toBeVisible();
  await expect(page.getByText("Transkripsi (selesai)")).toBeVisible();
  await expect(page.getByText("Skor (selesai)")).toBeVisible();

  // ── UF-03: editor (posisi subtitle) -> kembali ke Pilih klip -> judul -> Setujui ──
  const pilihUrl = page.url();
  await page.getByRole("link", { name: "Buka di editor" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+\/editor\?clip=\d+/);
  await page.getByRole("radio", { name: "Subtitle" }).click();
  await expect(page.getByText("halo").first()).toBeVisible();
  const posXSlider = page.getByLabel("Posisi horizontal (X)");
  await expect(posXSlider).toBeVisible();
  await posXSlider.fill("35");
  await posXSlider.dispatchEvent("pointerup");
  await expect(page.getByText("Tersimpan")).toBeVisible();

  await page.goto(pilihUrl);
  const titleInput = page.getByLabel("Judul klip");
  await titleInput.fill("Momen E2E Terbaik");
  await titleInput.blur();
  await expect(page.getByText("Tersimpan")).toBeVisible();

  const firstClip = page.getByRole("listitem").filter({ hasText: "Momen E2E Terbaik" });
  await expect(firstClip).toBeVisible();
  await page.getByRole("button", { name: /^Setujui/ }).click();
  await expect(page.getByText("Klip disetujui.")).toBeVisible();
  // setelah memutuskan, kandidat berikutnya terbuka otomatis; kembali ke klip yang disetujui
  await firstClip.getByRole("button").click();

  // ── UF-04 (manual): Render MP4 9:16 -> Dialog Unggah P-08 -> Paket -> Tandai diposting ──
  const renderBtn = page.getByRole("button", { name: "Render R", exact: true });
  await expect(renderBtn).toBeVisible();
  await renderBtn.click();

  const uploadBtn = page.getByRole("button", { name: /^Unggah/ });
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

  // Ringkasan membaca riwayat unggahan (GET /uploads): klip yang ditandai terposting ada di kolom Terbit.
  const pilihUrlAfterUpload = page.url();
  await page.goto("/#/");
  const terbit = page.getByRole("region", { name: "Terbit", exact: true });
  await expect(terbit.getByText("Momen E2E Terbaik")).toBeVisible();
  await expect(terbit.getByRole("link", { name: "Lihat" })).toHaveAttribute("href", /tiktok\.com/);

  // Jeda antrean: tombol berganti label, kartu Worker lokal menampilkan Dijeda, lalu dilanjutkan.
  await page.goto("/#/jobs");
  await page.getByRole("button", { name: "Jeda antrean" }).click();
  await expect(page.getByRole("button", { name: "Lanjutkan antrean" })).toBeVisible();
  await expect(page.getByText("Dijeda", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Lanjutkan antrean" }).click();
  await expect(page.getByRole("button", { name: "Jeda antrean" })).toBeVisible();
  await page.goto(pilihUrlAfterUpload);

  // Rute lama #/clips/:id/edit mengalihkan ke editor klip.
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
  await expect(page).toHaveURL(new RegExp(`#/streams/${streamMatch![1]}/editor\\?clip=${clipId}&tab=layout$`));

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
