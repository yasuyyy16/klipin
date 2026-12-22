import { expect, test } from "@playwright/test";

/** TC-110: Job gagal yang sudah digantikan, unggahan gagal, dan Kalender publish (K-110). */

const iso = (d: Date) => d.toISOString().replace(/\.\d+Z$/, "Z");
const daysAgo = (n: number) => iso(new Date(Date.now() - n * 86_400_000));

const job = (over: object) => ({
  id: 1, job_type: "download", status: "failed", source_stream_id: 7, clip_id: null, upload_id: null, script_id: null,
  purpose: "final", scope_start_ms: null, scope_end_ms: null, is_heavy: true, priority: 0, awaiting_confirmation: false,
  progress_pct: 0, stage: null, error_message: null, retry_of_job_id: null, started_at: daysAgo(1), finished_at: daysAgo(1),
  created_at: daysAgo(1), updated_at: daysAgo(1), stream_title: "Stream uji", script_title: null, clip_title: null,
  superseded: false, ...over,
});

test("Antrean: sebab kegagalan terlihat dan Job lama tidak bisa diulang", async ({ page }) => {
  const jobs = [
    job({ id: 3, job_type: "upload", source_stream_id: null, stream_title: null, clip_id: 5, clip_title: "Momen pecah",
      error_message: "Akun harus private." }),
    job({ id: 2, error_message: "Koneksi terputus." }),
    job({ id: 1, error_message: "Situs berubah.", superseded: true }),
  ];
  await page.route(/\/api\/v1\/jobs\?/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    const wanted = params.get("status")?.split(",");
    const items = jobs.filter((j) => (!wanted || wanted.includes(j.status))
      && (params.get("superseded") !== "false" || !j.superseded));
    return route.fulfill({ json: { items, total: items.length } });
  });

  await page.goto("/#/");
  const kpi = page.getByRole("region", { name: "Angka utama" });
  await expect(kpi.getByText("Job gagal").locator("..")).toContainText("2");

  await page.goto("/#/jobs");
  await page.getByRole("radio", { name: "Gagal" }).click();
  await expect(page.getByRole("listitem")).toHaveCount(2);
  const upload = page.getByRole("listitem").filter({ hasText: "Momen pecah" });
  await expect(upload).toContainText("Akun harus private.");
  await expect(upload.getByRole("button", { name: "Coba lagi" })).toHaveCount(0);
  await expect(upload.getByRole("link", { name: "Buka klip" })).toHaveAttribute("href", "#/clips/5/edit");

  await page.getByRole("radio", { name: "Semua" }).click();
  const old = page.getByRole("listitem").filter({ hasText: "Situs berubah." });
  await expect(old).toContainText("sudah diulang");
  await expect(old.getByRole("button", { name: "Coba lagi" })).toHaveCount(0);
  await expect(page.getByRole("listitem").filter({ hasText: "Koneksi terputus." })
    .getByRole("button", { name: "Coba lagi" })).toBeVisible();
});

test("Kalender: video tampil di hari terbitnya dan minggu bisa diganti", async ({ page }) => {
  const upload = (over: object) => ({
    id: 1, clip_id: 5, script_id: null, clip_title: "Terbit hari ini", source_stream_id: 7, stream_title: "Stream uji",
    platform: "youtube", mode: "auto", status: "uploaded", external_url: "https://youtu.be/uji", uploaded_at: iso(new Date()),
    created_at: iso(new Date()), ...over,
  });
  const items = [
    upload({}),
    upload({ id: 2, clip_title: "Terbit pekan lalu", platform: "tiktok", external_url: null, uploaded_at: daysAgo(7) }),
    upload({ id: 3, clip_title: "Belum terbit", status: "pending", uploaded_at: null }),
  ];
  await page.route(/\/api\/v1\/uploads\?/, (route) => route.fulfill({ json: { items, total: items.length } }));

  await page.goto("/#/kalender");
  const today = page.getByRole("listitem").and(page.locator('[aria-current="date"]'));
  await expect(today.getByRole("link", { name: "Terbit hari ini, YouTube" })).toHaveAttribute("href", "https://youtu.be/uji");
  await expect(page.getByText("Terbit pekan lalu")).toHaveCount(0);
  await expect(page.getByText("Belum terbit")).toHaveCount(0);

  await page.getByRole("button", { name: "Minggu sebelumnya" }).click();
  await expect(page.getByText("Terbit pekan lalu")).toBeVisible();
  await expect(page.getByText("Terbit hari ini")).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: "Minggu ini" })).toHaveCount(0);
  await page.getByRole("button", { name: "Minggu ini" }).click();
  await expect(page.getByText("Terbit hari ini")).toBeVisible();

  await page.setViewportSize({ width: 390, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});
