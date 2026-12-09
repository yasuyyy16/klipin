import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": "/src" } },
  server: {
    proxy: { "/api": "http://127.0.0.1:8765" },
    // font subtitle diambil dari folder `fonts/` di akar repo (satu berkas untuk render & pratinjau)
    fs: { allow: [".", "../fonts"] },
  },
});
