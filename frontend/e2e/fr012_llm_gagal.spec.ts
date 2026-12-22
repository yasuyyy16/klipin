import { expect, test } from "@playwright/test";

/** #107: penilaian LLM yang gagal terlihat di Pilih klip, dengan sebab dan cara memperbaikinya. */

test("FR-012: penilaian LLM gagal tampil sampai dinilai ulang", async ({ page }) => {
  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill("https://www.youtube.com/watch?v=e2eLlmGagal1");
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  const notice = page.getByRole("status").filter({ hasText: "AI gagal menilai" });
  await expect(notice).toHaveCount(0);

  // penilai palsu server uji selalu berhasil, jadi kegagalannya disisipkan ke rincian stream
  let failures: { failed: number; total: number; reason: string } | null = {
    failed: 30, total: 30, reason: "Penyedia LLM sedang tidak bisa melayani (HTTP 503).",
  };
  await page.route(/\/api\/v1\/streams\/\d+$/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), llm_failures: failures } });
  });
  await page.reload();
  await expect(notice).toContainText("AI gagal menilai 30 dari 30 bagian stream ini");
  await expect(notice).toContainText("HTTP 503");
  await expect(notice).toContainText("dari suara dan chat saja");

  failures = { ...failures, failed: 2 };
  await page.reload();
  await expect(notice).toContainText("AI gagal menilai 2 dari 30 bagian stream ini");
  await expect(notice).toContainText("mungkin belum masuk daftar");
  await expect(notice.getByRole("link", { name: "Pengaturan AI" })).toHaveAttribute("href", "#/settings?tab=ai");

  failures = null;
  const rescore = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/rescore"));
  await notice.getByRole("button", { name: "Nilai ulang dengan AI" }).click();
  await rescore;
  await expect(notice).toHaveCount(0);
});
