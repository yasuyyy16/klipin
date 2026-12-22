import { expect, test, type Page } from "@playwright/test";

/** TC-109: perapian Editor, Pilih klip, Pengaturan, dan Ringkasan (K-109). */

async function apiCall<T>(page: Page, path: string, method = "GET", body?: unknown): Promise<T> {
  return page.evaluate(async ([url, verb, payload]) => {
    const token = document.querySelector<HTMLMetaElement>('meta[name="klipin-token"]')!.content;
    const res = await fetch(`/api/v1${url}`, {
      method: verb as string,
      headers: { "X-Klipin-Token": token, "Content-Type": "application/json" },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`${verb} ${url}: ${res.status}`);
    return res.json();
  }, [path, method, body] as const) as Promise<T>;
}

test("Editor, Pilih klip, dan Ringkasan setelah satu stream selesai", async ({ page }) => {
  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill("https://www.youtube.com/watch?v=e2ePerapian");
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  const streamId = Number(/#\/streams\/(\d+)/.exec(page.url())![1]);

  await test.step("tanda Skor menunggu sampai stream siap", async () => {
    await page.route(/\/api\/v1\/streams\/\d+$/, async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), status: "processing" } });
    });
    await page.reload();
    await expect(page.getByText("Skor (menunggu)")).toBeVisible();
    await expect(page.getByText("Transkripsi (selesai)")).toBeVisible();
    await expect(page.getByText("Skor (selesai)")).toHaveCount(0);
    await page.unroute(/\/api\/v1\/streams\/\d+$/);
    await page.reload();
    await expect(page.getByText("Skor (selesai)")).toBeVisible();
  });

  await test.step("Pilih klip membuka kandidat yang belum diputuskan", async () => {
    const list = await apiCall<{ items: { id: number; start_ms: number; end_ms: number }[] }>(
      page, `/streams/${streamId}/clips?sort=score`);
    const top = list.items[0];
    await apiCall(page, `/streams/${streamId}/clips`, "POST", { start_ms: top.start_ms, end_ms: top.end_ms });
    await apiCall(page, `/clips/${top.id}/reject`, "POST");
    await page.reload();
    await expect(page.getByText("Kandidat 2 dari 2")).toBeVisible();
  });

  await test.step("Editor: pratinjau dan timeline tetap terlihat di tab Subtitle", async () => {
    await page.getByRole("link", { name: "Buka di editor" }).click();
    await page.getByRole("radio", { name: "Subtitle" }).click();
    const words = page.getByRole("list", { name: "Baris subtitle" }).getByRole("button");
    await words.last().scrollIntoViewIfNeeded();
    await expect(words.last()).toBeInViewport();
    await expect(page.getByRole("radio", { name: "Hasil render" })).toBeInViewport();
    await expect(page.getByRole("radio", { name: "Timeline klip" })).toBeInViewport();
    await expect(page.getByRole("radio", { name: "Caption" })).toBeInViewport();

    // form edit muncul di dekat katanya, bukan di atas daftar yang sudah tergulung
    await words.last().click();
    await expect(page.getByLabel("Teks kata pengganti")).toBeInViewport();
    await page.getByRole("button", { name: "Tutup", exact: true }).click();

    // video besar secara bawaan; pilihan kecil diingat setelah halaman dimuat ulang
    const video = page.getByLabel("Pratinjau vertikal 9:16");
    const height = async () => (await video.boundingBox())!.height;
    expect(await height()).toBeGreaterThan(600);
    await page.getByRole("button", { name: "Kecilkan video" }).click();
    await expect.poll(height).toBeLessThan(400);
    await page.reload();
    await expect.poll(height).toBeLessThan(400);
    await page.getByRole("button", { name: "Perbesar video" }).click();
    await expect.poll(height).toBeGreaterThan(600);
    await page.getByRole("radio", { name: "Subtitle" }).click();

    // tab lain mulai dari atas, bukan dari posisi scroll tab Subtitle
    await page.getByRole("radio", { name: "Layout" }).click();
    await expect(page.getByRole("heading", { name: "Preset Layout" })).toBeInViewport();
    const cut = await page.getByRole("complementary", { name: "Properti" }).getByRole("button")
      .evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth).map((e) => e.textContent));
    expect(cut).toEqual([]);

    // kolom bertumpuk di layar sempit: panelnya tetap punya tinggi sendiri dan tidak meluber
    for (const width of [960, 390]) {
      await page.setViewportSize({ width, height: 800 });
      await page.getByRole("radio", { name: "Subtitle" }).click();
      await words.last().scrollIntoViewIfNeeded();
      await expect(words.last()).toBeInViewport();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      await page.getByRole("radio", { name: "Layout" }).click();
    }
    await page.setViewportSize({ width: 1400, height: 900 });
  });

  await test.step("Ringkasan menampilkan audio yang sudah ditranskripsi", async () => {
    await page.goto("/#/");
    const kpi = page.getByRole("region", { name: "Angka utama" });
    await expect(kpi.getByText("Audio ditranskripsi")).toBeVisible();
    await expect(kpi.getByText(/\d+ (detik|menit)/)).toBeVisible();
    await expect(kpi.getByText("Belum ada data")).toHaveCount(0);
  });
});

test("Pengaturan: mode unggah default bisa diganti ke otomatis", async ({ page }) => {
  await page.goto("/#/settings");
  const mode = page.getByLabel("Mode unggah default");
  await expect(mode).toHaveValue("manual");
  await mode.selectOption("auto");
  await page.getByRole("button", { name: "Simpan" }).click();
  await expect(page.getByText("Pengaturan tersimpan.")).toBeVisible();
  await page.reload();
  await expect(mode).toHaveValue("auto");

  // server E2E dipakai bersama spec lain: kembalikan nilai semula
  await mode.selectOption("manual");
  await page.getByRole("button", { name: "Simpan" }).click();
  await expect(page.getByText("Semua perubahan tersimpan")).toBeVisible();
});
