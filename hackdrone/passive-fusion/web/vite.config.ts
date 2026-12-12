import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built into the Python package (src/pf/ui/static), served by pf-fusion: "/" -> index.html, "/static/*" -> files.
// Fixed file names (no hash): the server sends Cache-Control: no-cache on static files.
// Dev: `npm run dev` proxies the API and WebSockets to a running pf-fusion on :8000.
const FUSION = process.env.PF_FUSION ?? "127.0.0.1:8000";

export default defineConfig({
  base: "/static/",
  plugins: [react()],
  build: {
    outDir: "../src/pf/ui/static",
    emptyOutDir: true,
    assetsDir: "assets",
    chunkSizeWarningLimit: 1024,
    rollupOptions: {
      output: {
        entryFileNames: "assets/app.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: (info) =>
          (info.names?.[0] ?? info.name ?? "").endsWith(".css") ? "assets/app.css" : "assets/[name][extname]",
      },
    },
  },
  server: {
    proxy: {
      "/api": `http://${FUSION}`,
      "/ws": { target: `ws://${FUSION}`, ws: true },
    },
  },
});
