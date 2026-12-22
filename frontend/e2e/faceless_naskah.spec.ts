import { expect, test } from "@playwright/test";

/** Faceless (keputusan #98): ide disimpan, ditulis LLM palsu, dicek, disetujui, lalu dibuka lagi. */
test("Faceless: ide menjadi naskah, dicek, dan disetujui", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  // kosong
  await page.goto("/#/naskah");
  await expect(page.getByText("Belum ada naskah untuk dicek.")).toBeVisible();
  await page.getByRole("link", { name: "Buka Ide & naskah" }).click();
  await expect(page.getByText("Belum ada ide.")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Menu utama" }).getByText("Segera")).toHaveCount(0);

  // topik kosong ditolak di form, lalu ide tersimpan dan bisa diubah
  await page.getByRole("button", { name: "Simpan ide" }).click();
  await expect(page.getByText("Isi topiknya dulu.")).toBeVisible();
  await page.getByLabel("Topik").fill("Kenapa langit biru");
  await page.getByRole("button", { name: "Simpan ide" }).click();
  const row = page.getByRole("listitem").filter({ hasText: "Kenapa langit" });
  await expect(row).toContainText("60 detik");
  await row.getByRole("button", { name: "Ubah" }).click();
  await page.getByLabel("Target durasi").selectOption("30");
  await page.getByRole("button", { name: "Simpan perubahan" }).click();
  await expect(row).toContainText("30 detik");

  // penyedia LLM gagal: sebabnya terbaca dan bisa dicoba lagi
  await page.route("**/api/v1/scripts/*/write", (route) => route.fulfill({
    status: 502, contentType: "application/json",
    body: JSON.stringify({ error: { code: "UPSTREAM_ERROR", message: "Penyedia LLM sedang tidak bisa melayani (HTTP 503)." } }),
  }));
  await row.getByRole("button", { name: "Tulis naskah" }).click();
  await expect(page.getByText("HTTP 503").first()).toBeVisible();
  await page.unroute("**/api/v1/scripts/*/write");
  await row.getByRole("button", { name: "Tulis naskah" }).click();
  await row.getByRole("link", { name: "Cek naskah" }).click();

  // setujui tertahan sampai tanda cek fakta selesai
  const approve = page.getByRole("button", { name: "Setujui naskah" });
  await expect(approve).toBeDisabled();
  await page.getByRole("button", { name: "Pakai saran" }).click();
  await expect(page.getByLabel("Narasi adegan 2")).toHaveValue("Banyak orang salah menjawabnya.");
  await expect(approve).toBeEnabled();

  // edit yang belum disimpan tidak hilang saat pindah halaman
  await page.getByLabel("Visual adegan 1").fill("Langit sore");
  await page.getByRole("link", { name: /^Ringkasan/ }).click();
  await expect(page.getByRole("heading", { name: "Ringkasan" })).toBeVisible();
  await page.getByRole("link", { name: /^Cek naskah/ }).click();
  await expect(page.getByLabel("Visual adegan 1")).toHaveValue("Langit sore");

  // tulis ulang dengan catatan, lalu setujui dengan edit yang belum disimpan
  await page.getByLabel("Catatan untuk AI").fill("lebih singkat");
  await page.getByRole("button", { name: "Tulis ulang" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Tulis ulang" }).click();
  await expect(page.getByLabel("Judul naskah")).toHaveValue("Kenapa langit biru (lebih singkat)");
  await page.getByRole("button", { name: "Biarkan" }).click();
  await page.getByLabel("Judul naskah").fill("Langit biru");
  await approve.click();
  await expect(page.getByRole("link", { name: "Lanjut buat video" })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Judul naskah")).toHaveValue("Langit biru");
  await expect(page.getByLabel("Judul naskah")).not.toBeEditable();

  // buka lagi, tolak, hapus
  await page.getByRole("button", { name: "Buka lagi" }).click();
  await page.getByRole("button", { name: "Tolak" }).click();
  await expect(page.getByRole("button", { name: "Buka lagi" })).toBeVisible();
  await page.goto("/#/ide");
  await row.getByRole("button", { name: "Hapus" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Hapus" }).click();
  await expect(page.getByText("Belum ada ide.")).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test("Faceless: daftar gagal dimuat bisa dicoba lagi", async ({ page }) => {
  await page.route("**/api/v1/scripts", (route) => route.fulfill({ status: 500, body: "{}" }));
  for (const path of ["ide", "naskah"]) {
    await page.goto(`/#/${path}`);
    await expect(page.getByRole("alert").getByRole("button", { name: "Coba lagi" })).toBeVisible();
  }
  await page.unroute("**/api/v1/scripts");
  await page.getByRole("alert").getByRole("button", { name: "Coba lagi" }).click();
  await expect(page.getByText("Belum ada naskah untuk dicek.")).toBeVisible();
});
