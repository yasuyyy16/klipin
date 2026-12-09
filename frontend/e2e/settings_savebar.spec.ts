import { expect, test } from "@playwright/test";

/** Redesign Fase 6: bar simpan sticky Pengaturan (ubah → Batal mengembalikan → Simpan menyimpan). */
test("Pengaturan: bar simpan mendeteksi perubahan, Batal, dan Simpan", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  await page.goto("/#/settings?tab=skor"); // tautan lama diarahkan ke bagian Klip dari stream
  await expect(page.getByRole("heading", { name: "Klip dari stream" })).toBeVisible();
  const threshold = page.getByLabel("Ambang skor minimum");
  const original = await threshold.inputValue();
  const status = page.getByRole("status").filter({ hasText: /perubahan/ });
  await expect(status).toHaveText("Semua perubahan tersimpan");

  await threshold.fill(String(Number(original) === 41 ? 42 : 41));
  await expect(status).toHaveText("Ada perubahan yang belum disimpan");
  await page.getByRole("button", { name: "Batal" }).click();
  await expect(threshold).toHaveValue(original);
  await expect(status).toHaveText("Semua perubahan tersimpan");

  await threshold.fill("41");
  await page.getByRole("button", { name: "Simpan" }).click();
  await expect(page.getByText("Pengaturan tersimpan.")).toBeVisible();
  await expect(status).toHaveText("Semua perubahan tersimpan");
  await page.reload();
  await expect(page.getByLabel("Ambang skor minimum")).toHaveValue("41");

  // Server E2E dipakai bersama spec lain: kembalikan nilai semula.
  await page.getByLabel("Ambang skor minimum").fill(original);
  await page.getByRole("button", { name: "Simpan" }).click();
  await expect(page.getByRole("status").filter({ hasText: /perubahan/ })).toHaveText("Semua perubahan tersimpan");
  expect(pageErrors).toEqual([]);
});
