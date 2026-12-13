import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR42mOQSzsBRwzEcQARMhTBWAvIBgAAAABJRU5ErkJggg==",
  "base64",
);

async function token(page: Page): Promise<string> {
  await page.goto("/");
  return page.evaluate(() => document.querySelector<HTMLMetaElement>('meta[name="klipin-token"]')!.content);
}

/** Naskah disetujui lewat API; alur tulis dan ceknya sudah diuji di faceless_naskah.spec.ts. */
async function approvedScript(request: APIRequestContext, t: string, topic: string, narrations: string[]): Promise<number> {
  const headers = { "X-Klipin-Token": t };
  const { id } = await (await request.post("/api/v1/scripts", { headers, data: { topic } })).json();
  await request.post(`/api/v1/scripts/${id}/write`, { headers });
  const scenes = narrations.map((narration, i) => ({ narration, visual: `Arahan ${i + 1}` }));
  await request.patch(`/api/v1/scripts/${id}`, { headers, data: { title: topic, scenes } });
  expect((await request.post(`/api/v1/scripts/${id}/approve`, { headers })).ok()).toBe(true);
  return id;
}

test("Faceless: naskah disetujui menjadi video yang bisa diunduh", async ({ page, request }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));
  const t = await token(page);

  await page.goto("/#/video");
  await expect(page.getByText("Belum ada naskah yang disetujui.")).toBeVisible();
  await approvedScript(request, t, "Gurita laut", ["Halo. Ini gurita.", "Sampai jumpa."]);
  await page.goto("/");
  await page.reload();
  await page.getByRole("link", { name: /^Buat video/ }).click();
  await expect(page.getByRole("heading", { name: "Gurita laut" })).toBeVisible();

  // suara dulu, lalu tiap adegan bisa didengar
  await page.getByRole("button", { name: "Buat suara" }).click();
  await expect(page.getByLabel("Suara adegan 1")).toBeVisible();
  await expect(page.getByLabel("Suara adegan 2")).toBeVisible();

  // render tertahan sampai semua adegan punya gambar
  const render = page.getByRole("button", { name: "Render video" });
  await expect(render).toBeDisabled();
  await expect(page.getByText("Pilih gambar untuk adegan 1, 2 dulu.")).toBeVisible();
  await page.getByRole("button", { name: "Pilih gambar adegan 1" }).click();
  const picker = page.getByRole("dialog");
  await expect(picker).toContainText("Arahan 1");
  await picker.getByLabel("File gambar atau video").setInputFiles({ name: "laut.png", mimeType: "image/png", buffer: PNG });
  await expect(picker).toBeHidden();
  await expect(page.getByText("Pilih gambar untuk adegan 2 dulu.")).toBeVisible();

  // gambar yang sama dipakai lagi dari pustaka, hanya dengan keyboard
  await page.getByRole("button", { name: "Pilih gambar adegan 2" }).focus();
  await page.keyboard.press("Enter");
  await page.getByRole("dialog").getByRole("button", { name: /laut\.png/ }).focus();
  await page.keyboard.press("Enter");
  await expect(render).toBeEnabled();
  await render.click();

  await expect(page.getByText("Siap diunggah")).toBeVisible({ timeout: 60_000 });
  const [download] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("link", { name: "Unduh MP4" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/_gurita-laut_\d+\.mp4$/);

  // ganti gambar menandai video lama, tanpa menghapusnya
  await page.getByRole("button", { name: "Lepas gambar adegan 2" }).click();
  await expect(page.getByText("Perlu render ulang")).toBeVisible();
  await expect(page.getByRole("link", { name: "Unduh MP4" })).toBeVisible();

  // Job-nya tampil di antrean dengan judul naskah
  await page.goto("/#/jobs");
  await page.getByRole("radio", { name: "Selesai" }).click();
  await expect(page.getByText("Render video faceless · Gurita laut")).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test("Faceless: suara gagal menyebut sebabnya dan bisa dicoba lagi", async ({ page, request }) => {
  const t = await token(page);
  const id = await approvedScript(request, t, "Naskah gagal", ["Ini [gagal] dibacakan."]);
  await page.goto(`/#/video?id=${id}`);
  await page.reload(); // naskah dibuat lewat API, jadi daftar di halaman yang sudah terbuka belum memuatnya
  await page.getByRole("button", { name: "Buat suara" }).click();
  await expect(page.getByRole("alert")).toContainText("HTTP 502");
  await expect(page.getByRole("button", { name: "Buat suara" })).toBeEnabled();
});

test("Faceless: halaman Buat video muat di layar 390 px dan pulih dari galat", async ({ page, request }) => {
  const t = await token(page);
  const id = await approvedScript(request, t, "Layar sempit", ["Narasi pertama yang cukup panjang untuk dibungkus.", "Dua."]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route(`**/api/v1/scripts/${id}/video`, (route) => route.fulfill({ status: 500, body: "{}" }));
  await page.goto(`/#/video?id=${id}`);
  await page.reload(); // naskah dibuat lewat API, jadi daftar di halaman yang sudah terbuka belum memuatnya
  const retry = page.getByRole("alert").getByRole("button", { name: "Coba lagi" });
  await expect(retry).toBeVisible();
  await page.unroute(`**/api/v1/scripts/${id}/video`);
  await retry.click();
  await expect(page.getByRole("heading", { name: "Adegan 2" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("Faceless: suara narasi bisa diganti di Pengaturan", async ({ page }) => {
  await page.goto("/#/settings?tab=faceless");
  const voice = page.getByLabel("Suara Bahasa Indonesia");
  await expect(voice).toHaveValue("edge-tts/id-ID-ArdiNeural");
  await voice.fill("edge-tts/id-ID-GadisNeural");
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await expect(page.getByText("Semua perubahan tersimpan")).toBeVisible();
  await page.reload();
  await expect(voice).toHaveValue("edge-tts/id-ID-GadisNeural");
});
