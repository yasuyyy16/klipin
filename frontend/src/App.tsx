import { lazy, Suspense, type ComponentType } from "react";
import { useServerEvents } from "./api/events";
import { Header } from "./components/Header";
import { ShortcutsDialog } from "./components/Shortcuts";
import { PagePlaceholder } from "./components/PagePlaceholder";
import { match, useLocation } from "./router";

// Tiap halaman jadi chunk sendiri (keputusan #82): hls.js hanya dimuat P-03, editor hanya P-04.
const P01Beranda = lazy(() => import("./pages/P01Beranda"));
const P02DaftarStream = lazy(() => import("./pages/P02DaftarStream"));
const P03MonitorLive = lazy(() => import("./pages/P03MonitorLive"));
const P04ReviewKlip = lazy(() => import("./pages/P04ReviewKlip"));
const P05EditorKlip = lazy(() => import("./pages/P05EditorKlip"));
const P06AntreanJob = lazy(() => import("./pages/P06AntreanJob"));
const P07Pengaturan = lazy(() => import("./pages/P07Pengaturan"));

// Rute 08-ui-ux.md §2; urutan penting (pola spesifik dulu).
const ROUTES: [string, ComponentType<{ params: Record<string, string> }>][] = [
  ["/", P01Beranda],
  ["/streams", P02DaftarStream],
  ["/streams/:id/live", P03MonitorLive],
  ["/streams/:id", P04ReviewKlip],
  ["/clips/:id/edit", P05EditorKlip],
  ["/jobs", P06AntreanJob],
  ["/settings", P07Pengaturan],
];

function Routes() {
  const { path } = useLocation();
  for (const [pattern, Page] of ROUTES) {
    const params = match(pattern, path);
    if (params) return <Page params={params} />;
  }
  return (
    <PagePlaceholder
      title="Halaman tidak ditemukan"
      purpose={`Tidak ada halaman di alamat ${path}.`}
      note={<a href="#/" className="text-text underline">Kembali ke Beranda</a>}
    />
  );
}

export default function App() {
  useServerEvents();
  return (
    <>
      {/* Tombol, bukan <a href="#main">, karena hash dipakai router. */}
      <button
        type="button"
        onClick={() => document.getElementById("main")?.focus()}
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-input focus:bg-surface-2 focus:px-3 focus:py-2"
      >
        Langsung ke konten
      </button>
      <Header />
      <main id="main" tabIndex={-1} className="outline-none">
        <Suspense
          fallback={<p role="status" className="px-6 py-8 text-muted">Memuat halaman…</p>}
        >
          <Routes />
        </Suspense>
      </main>
      <ShortcutsDialog />
    </>
  );
}
