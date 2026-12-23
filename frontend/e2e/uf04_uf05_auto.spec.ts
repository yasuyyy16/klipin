import { expect, test, type Page } from "@playwright/test";

/**
 * UF-05 Hubungkan Akun Unggah (OAuth palsu) dan UF-04 cabang otomatis (FR-019, FR-020)
 * dengan FakePublisher: beberapa akun per platform, pilih akun saat mengunggah, gagal lalu
 * "Unggah manual saja", putuskan akun.
 */

async function renderedClip(page: Page, videoId: string, title: string) {
  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill(`https://www.youtube.com/watch?v=${videoId}`);
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });

  const titleInput = page.getByLabel("Judul klip");
  await titleInput.fill(title);
  await titleInput.blur();
  await expect(page.getByText("Tersimpan")).toBeVisible();
  await page.getByRole("button", { name: /^Setujui/ }).click();
  await expect(page.getByText("Klip disetujui.")).toBeVisible();
  await page.getByRole("listitem").filter({ hasText: title }).getByRole("button").click();
  await page.getByRole("button", { name: "Render R", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Unggah/ })).toBeVisible({ timeout: 60_000 });
}

test("UF-05 hubungkan akun, UF-04 unggah otomatis, gagal lalu manual, putuskan", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  // ── UF-05: YouTube langsung terhubung; Facebook minta pilih Halaman ──
  await page.goto("/#/settings?tab=accounts");
  const accounts = page.getByRole("list", { name: "Platform tujuan" });
  const ytRow = accounts.getByRole("listitem").filter({ hasText: "YouTube" });
  await expect(ytRow.getByText("Belum terhubung")).toBeVisible();
  await ytRow.getByRole("button", { name: "Hubungkan YouTube" }).click();
  // TC-112: client Google milik akun ini; isian yang salah dijelaskan di kolomnya.
  const google = page.getByRole("dialog", { name: "Hubungkan YouTube" });
  await google.getByLabel("Client ID").fill("klipin-517514");
  await google.getByRole("button", { name: "Lanjut ke login Google" }).click();
  await expect(google.getByText(/berakhiran \.apps\.googleusercontent\.com/)).toBeVisible();
  await expect(google.getByText("Isi client secret tanpa spasi, maksimal 128 karakter.")).toBeVisible();
  // File JSON dari Google mengisi kedua kolom; file lain ditolak dan mengosongkannya.
  const jsonFile = google.getByLabel("Pilih file JSON dari Google");
  const json = (name: string, body: unknown) =>
    jsonFile.setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(JSON.stringify(body)) });
  await json("lain.json", { web: {} });
  await expect(google.getByRole("alert")).toContainText("Ini bukan file client Desktop dari Google.");
  await expect(google.getByLabel("Client ID")).toHaveValue("");
  await json("client_secret.json", {
    installed: { client_id: "928-e2e.apps.googleusercontent.com", client_secret: "rahasia-e2e" },
  });
  await expect(google.getByText("Client ID dan client secret sudah terisi.")).toBeVisible();
  await expect(google.getByLabel("Client ID")).toHaveValue("928-e2e.apps.googleusercontent.com");
  await expect(google.getByLabel("Client secret")).toHaveValue("rahasia-e2e");
  await google.getByRole("button", { name: "Lanjut ke login Google" }).click();
  await expect(page.getByText("Akun YouTube terhubung.")).toBeVisible();
  await expect(ytRow.getByText("Kanal Palsu", { exact: true })).toBeVisible();

  const fbRow = accounts.getByRole("listitem").filter({ hasText: "Facebook" });
  await fbRow.getByRole("button", { name: "Hubungkan Facebook" }).click();
  await expect(page.getByRole("heading", { name: "Pilih Halaman Facebook tujuan" })).toBeVisible();
  await page.getByRole("radio", { name: "Halaman Palsu B" }).check();
  await page.getByRole("button", { name: "Simpan pilihan" }).click();
  await expect(fbRow.getByText("Halaman Palsu B", { exact: true })).toBeVisible();

  // ── Halaman kedua dari login yang sama ikut terhubung; yang pertama tetap bawaan ──
  await fbRow.getByRole("button", { name: "Tambah akun Facebook" }).click();
  await page.getByRole("radio", { name: "Halaman Palsu A" }).check();
  await page.getByRole("button", { name: "Simpan pilihan" }).click();
  const fbAccounts = page.getByRole("list", { name: "Akun Facebook" }).getByRole("listitem");
  await expect(fbAccounts).toHaveCount(2);
  await expect(fbAccounts.filter({ hasText: "Halaman Palsu B" }).getByText("Bawaan", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Jadikan Halaman Palsu A bawaan" }).click();
  await expect(fbAccounts.filter({ hasText: "Halaman Palsu A" }).getByText("Bawaan", { exact: true })).toBeVisible();

  // ── UF-04 otomatis ──
  await renderedClip(page, "e2eAutoUp01", "Momen Unggah Otomatis");
  const clipPage = page.url();
  await page.getByRole("button", { name: /^Unggah/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();

  await dialog.getByRole("checkbox", { name: "YouTube" }).check();
  await dialog.getByRole("radiogroup", { name: "Mode unggah YouTube" }).getByRole("radio", { name: "Otomatis" }).click();
  await expect(dialog.getByLabel("Visibilitas")).toHaveValue("private");
  await expect(dialog.getByText(/akan memposting sebagai private/)).toHaveCount(0);
  await dialog.getByLabel("Visibilitas").selectOption({ label: "Tidak publik" });

  await dialog.getByRole("checkbox", { name: "Facebook" }).check();
  await dialog.getByRole("radiogroup", { name: "Mode unggah Facebook" }).getByRole("radio", { name: "Otomatis" }).click();
  const fbAccount = dialog.getByLabel("Akun Facebook");
  await expect(fbAccount.locator("option:checked")).toHaveText("Halaman Palsu A (bawaan)");
  await fbAccount.selectOption({ label: "Halaman Palsu B" });
  await expect(dialog.getByText("Akun: Kanal Palsu")).toBeVisible();
  await expect(dialog.getByText("Menyiapkan caption…")).toHaveCount(0);
  const fbCaption = dialog.getByLabel("Caption", { exact: true });
  await fbCaption.fill("Caption Facebook [fake-gagal]");

  // TikTok belum terhubung: Otomatis nonaktif dengan tautan ke Akun Unggah.
  await expect(dialog.getByRole("radiogroup", { name: "Mode unggah TikTok" }).getByRole("radio", { name: "Otomatis" })).toBeDisabled();
  await expect(dialog.getByText("Hubungkan akun TikTok dulu untuk unggah otomatis.")).toBeVisible();

  await dialog.getByRole("button", { name: "Siapkan & Kirim" }).click();
  await expect(dialog.getByText("Terposting ke YouTube")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText("Diposting sebagai private oleh platform.")).toHaveCount(0);

  await expect(dialog.getByText("Unggah otomatis ke Facebook gagal")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText("Unggahan ditolak platform (palsu).")).toBeVisible();
  await expect(dialog.getByText("Akun: Halaman Palsu B")).toBeVisible();
  await dialog.getByRole("button", { name: "Unggah manual saja" }).click();
  await expect(dialog.getByText(/Paket siap\. Unduh video, salin caption, lalu posting di Facebook/)).toBeVisible();

  await dialog.getByRole("button", { name: "Tutup", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  // Label di daftar Klip mengikuti tanpa memuat ulang halaman.
  await expect(page.getByText("YT: Terposting")).toBeVisible();

  // ── TikTok: draf terkirim, caption disalin, lalu ditandai setelah diposting sendiri ──
  await page.goto("/#/settings?tab=accounts");
  await page.getByRole("button", { name: "Hubungkan TikTok" }).click();
  await expect(page.getByText("Akun TikTok terhubung.")).toBeVisible();
  await expect(page.getByText(/dikirim sebagai draf ke Kotak masuk TikTok/)).toBeVisible();
  await page.goto(clipPage);
  await page.getByRole("button", { name: /^Unggah/ }).click();
  await dialog.getByRole("checkbox", { name: "TikTok" }).check();
  await dialog.getByRole("radiogroup", { name: "Mode unggah TikTok" }).getByRole("radio", { name: "Otomatis" }).click();
  await expect(dialog.getByText(/pilih visibilitas dan posting di aplikasi TikTok/)).toBeVisible();
  await expect(dialog.getByLabel("Visibilitas")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Siapkan & Kirim" }).click();
  await expect(dialog.getByText("Draf terkirim ke akun_palsu_tiktok.")).toBeVisible({ timeout: 30_000 });
  const draft = dialog.locator("div").filter({ has: page.getByRole("heading", { name: "TikTok" }) }).last();
  await expect(draft.getByRole("link", { name: "Unduh MP4" })).toHaveCount(0);
  await draft.getByRole("button", { name: "Tandai sudah diposting" }).click();
  await expect(dialog.getByText("Terposting ke TikTok")).toBeVisible();
  await dialog.getByRole("button", { name: "Tutup", exact: true }).click();

  // ── Putuskan YouTube ──
  await page.goto("/#/settings?tab=accounts");
  await ytRow.getByRole("button", { name: "Putuskan Kanal Palsu" }).click();
  await page.getByRole("button", { name: "Putuskan akun", exact: true }).click();
  await expect(ytRow.getByText("Belum terhubung")).toBeVisible();

  expect(pageErrors).toEqual([]);
});
