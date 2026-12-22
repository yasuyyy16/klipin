import { expect, test, type Page } from "@playwright/test";

/** F-21 Klip 16:9: pilih rasio, atur & simpan Area tampil, kembali ke 9:16 tanpa kehilangan preset. */

async function apiCall<T>(page: Page, path: string, method = "GET", body?: unknown): Promise<T> {
  return page.evaluate(
    async ({ path, method, body }) => {
      const token = document.querySelector('meta[name="klipin-token"]')?.getAttribute("content") ?? "";
      const res = await fetch(`/api/v1${path}`, {
        method,
        headers: { "X-Klipin-Token": token, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`${method} ${path} -> ${res.status} ${await res.text()}`);
      return res.json();
    },
    { path, method, body },
  ) as Promise<T>;
}

type Detail = { aspect_ratio: string; frame_crop: { x: number; y: number; w: number; h: number } | null;
                layout_preset: { id: number } };

test("F-21: klip 16:9 dengan area tampil yang diatur sendiri", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  await page.goto("/#/streams");
  await page.getByLabel("Impor stream baru").fill("https://www.youtube.com/watch?v=e2eWide1609");
  await page.getByRole("button", { name: "Impor VOD" }).click();
  await expect(page).toHaveURL(/#\/streams\/\d+$/);
  await expect(page.getByText("Skor (selesai)")).toBeVisible({ timeout: 45_000 });
  const streamId = Number(/#\/streams\/(\d+)/.exec(page.url())![1]);
  const list = await apiCall<{ items: { id: number }[] }>(page, `/streams/${streamId}/clips?sort=start`);
  const clipId = list.items[0].id;
  const before = await apiCall<Detail>(page, `/clips/${clipId}`);
  const presets = await apiCall<{ items: { id: number; name: string }[] }>(page, "/layout-presets");
  const presetName = presets.items.find((p) => p.id === before.layout_preset.id)!.name;

  await page.goto(`/#/streams/${streamId}/editor?clip=${clipId}&tab=layout`);
  await page.reload(); // `clip` & `tab` dibaca saat halaman dimuat
  await expect(page.getByRole("heading", { name: "Preset Layout" })).toBeVisible();

  await page.getByLabel("Rasio").selectOption("16:9");
  await expect(page.getByLabel("Pratinjau horizontal 16:9")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Area tampil (16:9)" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Preset Layout" })).toHaveCount(0);
  await expect.poll(async () => (await apiCall<Detail>(page, `/clips/${clipId}`)).aspect_ratio).toBe("16:9");

  // Perkecil 10% lalu geser 1% ke kanan dengan keyboard, simpan.
  const box = page.getByRole("group", { name: /^Area tampil:/ });
  await box.focus();
  for (let i = 0; i < 10; i++) await box.press("-");
  await box.press("ArrowRight");
  const label = await box.getAttribute("aria-label");
  expect(label).toBe("Area tampil: X 6%, Y 5%, lebar 90%, tinggi 90%");
  await page.getByRole("button", { name: "Simpan area" }).click();
  await expect.poll(async () => (await apiCall<Detail>(page, `/clips/${clipId}`)).frame_crop?.w).toBeCloseTo(0.9);

  await page.reload();
  await expect(page.getByRole("group", { name: /^Area tampil:/ })).toHaveAttribute("aria-label", label!);

  // Area yang digeser tapi belum disimpan ikut tersimpan sebelum render (pratinjau = hasil).
  await page.getByRole("group", { name: /^Area tampil:/ }).press("-");
  await page.getByRole("button", { name: "Pratinjau render 5 dtk" }).click();
  await expect.poll(async () => (await apiCall<Detail>(page, `/clips/${clipId}`)).frame_crop?.w).toBeCloseTo(0.89);
  await expect(page.getByText("Pratinjau render 5 detik siap diputar.")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Tutup hasil pratinjau" }).click();

  await page.getByRole("button", { name: "Seluruh frame" }).click();
  await expect.poll(async () => (await apiCall<Detail>(page, `/clips/${clipId}`)).frame_crop).toBeNull();

  // Kembali ke 9:16: preset yang dipilih sebelumnya masih aktif.
  await page.getByLabel("Rasio").selectOption("9:16");
  await expect(page.getByLabel("Pratinjau vertikal 9:16")).toBeVisible();
  await expect(page.getByRole("button", { name: presetName, pressed: true })).toBeVisible();

  // Server E2E dipakai bersama spec lain: hapus data tes ini.
  await apiCall(page, `/streams/${streamId}?confirm=true`, "DELETE");
  expect(pageErrors).toEqual([]);
});
