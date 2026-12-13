import { lazy, Suspense, type ComponentType } from "react";
import { useServerEvents } from "./api/events";
import { AppSidebar } from "./components/app/AppSidebar";
import { ShortcutsDialog } from "./components/Shortcuts";
import { PagePlaceholder } from "./components/PagePlaceholder";
import { match, useLocation } from "./router";
import { EditorEntry, ReviewEntry } from "./pages/Pintasan";
import { FACELESS_ENABLED } from "./lib/flags";
import { CalendarPanel } from "./components/summary/CalendarPanel";

// Tiap halaman jadi chunk sendiri (keputusan #82): hls.js hanya dimuat P-03, editor hanya P-04.
const P01Ringkasan = lazy(() => import("./pages/P01Ringkasan"));
const P02Stream = lazy(() => import("./pages/P02Stream"));
const P03MonitorLive = lazy(() => import("./pages/P03MonitorLive"));
const P04ReviewKlip = lazy(() => import("./pages/P04ReviewKlip"));
// Pilih klip dan editor berbagi logika P04; mode menentukan tampilan.
const P04PilihKlip = lazy(() =>
  import("./pages/P04ReviewKlip").then((m) => ({
    default: (props: { params: Record<string, string> }) => <m.default {...props} mode="pilih" />,
  })),
);
const P05EditorKlip = lazy(() => import("./pages/P05EditorKlip"));
const P06AntreanJob = lazy(() => import("./pages/P06AntreanJob"));
const P07Pengaturan = lazy(() => import("./pages/P07Pengaturan"));
const P10IdeNaskah = lazy(() => import("./pages/P10IdeNaskah"));
const P11CekNaskah = lazy(() => import("./pages/P11CekNaskah"));
const P12BuatVideo = lazy(() => import("./pages/P12BuatVideo"));
const P13AlurOtomatis = lazy(() => import("./pages/P13AlurOtomatis"));

// Rute 08-ui-ux.md §2; urutan penting (pola spesifik dulu).
const ROUTES: [string, ComponentType<{ params: Record<string, string> }>][] = [
  ["/", P01Ringkasan],
  ["/streams", P02Stream],
  ["/streams/:id/live", P03MonitorLive],
  ["/streams/:id/editor", P04ReviewKlip],
  ["/streams/:id", P04PilihKlip],
  ["/clips/:id/edit", P05EditorKlip],
  ["/jobs", P06AntreanJob],
  ["/settings", P07Pengaturan],
  ["/review", ReviewEntry],
  ["/editor", EditorEntry],
  ["/kalender", () => (
    <div className="px-8 pt-6 pb-10 max-sm:px-4">
      <CalendarPanel headingLevel={1} />
    </div>
  )],
  ...(FACELESS_ENABLED
    ? ([
        ["/ide", P10IdeNaskah],
        ["/naskah", P11CekNaskah],
        ["/video", P12BuatVideo],
        ["/otomatis", P13AlurOtomatis],
      ] as typeof ROUTES)
    : []),
];

function Routes() {
  const { path } = useLocation();
  for (const [pattern, Page] of ROUTES) {
    const params = match(pattern, path);
    if (params) return <Page key={path} params={params} />;
  }
  return (
    <PagePlaceholder
      title="Halaman tidak ditemukan"
      purpose={`Tidak ada halaman di alamat ${path}.`}
      note={<a href="#/" className="text-text underline">Kembali ke Ringkasan</a>}
    />
  );
}

export default function App() {
  useServerEvents();
  const { path } = useLocation();
  // editor tampil layar penuh tanpa sidebar (mockup 05)
  const fullscreen = /^\/streams\/[^/]+\/editor$/.test(path);
  return (
    <>
      {/* Tombol, bukan <a href="#main">, karena hash dipakai router. */}
      <button
        type="button"
        onClick={() => document.getElementById("main")?.focus()}
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-input focus:bg-card focus:shadow-card focus:px-3 focus:py-2"
      >
        Langsung ke konten
      </button>
      {/* Sidebar turun ke atas konten di layar sempit lewat flex-wrap, tanpa sticky/100vh (README §2). */}
      <div className="flex min-h-screen flex-wrap">
        {!fullscreen && <AppSidebar />}
        <main id="main" tabIndex={-1} className="min-w-0 flex-[999_1_560px] outline-none">
          <Suspense
            fallback={<p role="status" className="px-8 py-6 text-muted-foreground">Memuat halaman…</p>}
          >
            <Routes />
          </Suspense>
        </main>
      </div>
      <ShortcutsDialog />
    </>
  );
}
