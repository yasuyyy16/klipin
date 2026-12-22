import { expect, test } from "@playwright/test";

/** TC-108: saran kata salah dengar baru mengubah subtitle setelah diterima (FR-016, K-108). */

test("FR-016: cek subtitle dengan AI, tolak, terima, dan edit manual", async ({ page }) => {
  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill("https://www.youtube.com/watch?v=e2eCekSubtl1");
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  await page.getByRole("link", { name: "Buka di editor" }).click();
  await page.getByRole("radio", { name: "Subtitle" }).click();

  const panel = page.getByRole("region", { name: "Cek salah dengar" });
  const lines = page.getByRole("list", { name: "Baris subtitle" });
  const items = panel.getByRole("listitem");
  await expect(lines.getByRole("button").first()).toBeVisible();

  // penyedia gagal: sebabnya terlihat dan bisa dicoba lagi
  await page.route("**/check-subtitles", (route) =>
    route.fulfill({ status: 502, json: { error: { code: "UPSTREAM_ERROR", message: "Penyedia LLM sibuk (uji)." } } }),
  );
  await panel.getByRole("button", { name: "Cek dengan AI" }).click();
  await expect(panel.getByRole("alert")).toContainText("Penyedia LLM sibuk (uji).");
  await page.unroute("**/check-subtitles");

  // saran belum mengubah apa pun; menolak satu memindahkan fokus ke saran yang tersisa
  await panel.getByRole("button", { name: "Cek dengan AI" }).click();
  await expect(items).toHaveCount(2);
  await expect(panel.getByRole("alert")).toHaveCount(0);
  await expect(lines.getByText("Contoh", { exact: true })).toHaveCount(0);
  await panel.getByRole("button", { name: /^Tolak .* menjadi Gabungan$/ }).press("Enter");
  await expect(items).toHaveCount(1);
  await expect(items.getByRole("button", { name: /^Dengar/ })).toBeFocused();

  // mengedit kata itu sendiri menghapus sarannya
  await lines.getByRole("button").nth(1).click();
  await page.getByLabel("Teks kata pengganti").fill("manual");
  await page.getByRole("button", { name: "Simpan kata" }).click();
  await expect(panel.getByText("Semua saran sudah diputuskan.")).toBeVisible();

  // cek ulang memakai teks yang tampil; dua saran diterima berturut-turut, keduanya tersimpan
  await panel.getByRole("button", { name: "Cek ulang" }).click();
  await expect(items).toHaveCount(2);
  await expect(items.first()).toContainText("manual");
  await panel.getByRole("button", { name: /^Terima .* menjadi Contoh$/ }).click();
  await panel.getByRole("button", { name: /^Terima .* menjadi Gabungan$/ }).click();
  await expect(items).toHaveCount(0);

  // saran tetap ada setelah pindah tab, perubahan tetap ada setelah halaman dimuat ulang
  await page.getByRole("radio", { name: "Layout" }).click();
  await page.getByRole("radio", { name: "Subtitle" }).click();
  await expect(panel.getByText("Semua saran sudah diputuskan.")).toBeVisible();
  await page.reload();
  await page.getByRole("radio", { name: "Subtitle" }).click();
  await expect(lines.getByText("Contoh", { exact: true })).toBeVisible();
  await expect(lines.getByText("Gabungan", { exact: true })).toBeVisible();
  await expect(page.getByText("Kata disembunyikan (1)")).toBeVisible();
});
