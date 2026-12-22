import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

async function headersOf(page: Page) {
  await page.goto("/");
  const token = await page.evaluate(() => document.querySelector<HTMLMetaElement>('meta[name="klipin-token"]')!.content);
  return { "X-Klipin-Token": token };
}

/** Hubungkan akun lewat alur OAuth palsu, seperti tombol Hubungkan di Pengaturan. */
async function connect(page: Page, request: APIRequestContext, headers: Record<string, string>, platform: string) {
  const { authorize_url } = await (await request.get(`/api/v1/oauth/${platform}/start`, { headers })).json();
  await page.goto(authorize_url);
}

test("Alur otomatis: belum siap, lalu satu putaran sampai terunggah", async ({ page, request }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));
  const headers = await headersOf(page);
  for (const s of (await (await request.get("/api/v1/scripts", { headers })).json()).items) {
    await request.delete(`/api/v1/scripts/${s.id}`, { headers });
  }

  await page.goto("/#/otomatis");
  await expect(page.getByText("Bereskan ini dulu")).toBeVisible();
  await expect(page.getByText("Hubungkan akun YouTube dulu di Pengaturan.")).toBeVisible();
  const start = page.getByRole("button", { name: "Jalankan sekarang" });
  await expect(start).toBeDisabled();

  await connect(page, request, headers, "youtube");
  await connect(page, request, headers, "tiktok");
  await request.post("/api/v1/scripts", { headers, data: { topic: "Kenapa kopi bikin melek", target_seconds: 30 } });
  await page.goto("/");
  await page.getByRole("navigation", { name: "Menu utama" }).getByRole("link", { name: /^Alur otomatis/ }).click();
  await expect(page.getByText("1 ide menunggu dipakai.")).toBeVisible();
  await start.click();

  // berhenti di persetujuan, belum ada yang terunggah
  const steps = page.getByRole("list", { name: /Langkah putaran/ });
  await expect(steps.getByRole("listitem").filter({ hasText: "Persetujuan" })).toContainText("menunggu kamu", { timeout: 90_000 });
  await expect(steps.getByRole("listitem").filter({ hasText: "Render" })).toContainText("selesai");
  await expect(page.getByLabel("1 putaran menunggu kamu")).toBeVisible();
  await expect(page.getByLabel(/^Video Kenapa kopi/)).toBeVisible();

  await page.getByRole("button", { name: "Unggah video ini" }).focus();
  await page.keyboard.press("Enter");
  await expect(steps.getByRole("listitem").filter({ hasText: "YouTube" })).toContainText("Terunggah", { timeout: 60_000 });
  await expect(steps.getByRole("listitem").filter({ hasText: "TikTok" })).toContainText("Draf terkirim");
  await page.getByRole("button", { name: "Tandai sudah diposting" }).click();
  await expect(page.getByText("Draf, belum diposting")).toHaveCount(0);
  await expect(page.getByLabel("1 putaran menunggu kamu")).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test("Alur otomatis: gagal menyebut sebab, lalu dilanjutkan setelah diperbaiki", async ({ page, request }) => {
  const headers = await headersOf(page);
  await page.goto("/#/otomatis");
  await page.getByRole("button", { name: "Jalankan sekarang" }).click();
  // daftar Ide sudah habis dan tema belum diisi
  await expect(page.getByRole("alert")).toContainText("Tema kanal", { timeout: 60_000 });
  await page.getByLabel("Tema kanal").fill("fakta kopi");
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await expect(page.getByText("Semua perubahan tersimpan")).toBeVisible();
  await page.getByRole("button", { name: "Lanjutkan dari langkah ini" }).click();
  await page.getByRole("button", { name: "Hentikan" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Hentikan" }).click();
  await expect(page.getByRole("heading", { level: 2 }).filter({ hasText: /./ }).first()).toBeVisible();
  await expect.poll(async () =>
    (await (await request.get("/api/v1/automation", { headers })).json()).runs[0].status).toBe("cancelled");
});

test("Alur otomatis: jadwal tersimpan, tampil di kalender, dan aturan publik dikonfirmasi", async ({ page }) => {
  await page.goto("/#/otomatis");
  await page.reload();
  await page.getByLabel("Jalankan sesuai jadwal").check();
  for (const day of ["Senin", "Rabu", "Jumat"]) await page.getByLabel(day).uncheck();
  await expect(page.getByText("Pilih minimal satu hari.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Simpan", exact: true })).toBeDisabled();
  await page.getByLabel("Selasa").check();
  await page.getByLabel("Jam ke-1").fill("07:30");
  await page.getByLabel("Yang bisa menonton di YouTube").selectOption("public");
  await page.getByLabel("Tunggu persetujuanku sebelum mengunggah").uncheck();
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await expect(page.getByRole("alertdialog")).toContainText("Unggah ke publik tanpa ditonton dulu?");
  await page.getByRole("alertdialog").getByRole("button", { name: "Batal" }).click();
  await page.getByLabel("Tunggu persetujuanku sebelum mengunggah").check();
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await expect(page.getByText(/Berikutnya Selasa/)).toBeVisible();
  await page.goto("/#/kalender");
  await expect(page.getByRole("link", { name: "07:30 alur otomatis" })).toBeVisible();
  // dimatikan lagi supaya tidak berjalan di tes lain
  await page.goto("/#/otomatis");
  await page.getByLabel("Jalankan sesuai jadwal").uncheck();
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await expect(page.getByText("Jadwal sedang mati.")).toBeVisible();
});

test("Alur otomatis: muat di 390 px dan pulih dari galat", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/v1/automation", (route) => route.fulfill({ status: 500, body: "{}" }));
  await page.goto("/#/otomatis");
  const retry = page.getByRole("alert").getByRole("button", { name: "Coba lagi" });
  await expect(retry).toBeVisible();
  await page.unroute("**/api/v1/automation");
  await retry.click();
  await expect(page.getByRole("heading", { name: "Jadwal dan aturan" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});
