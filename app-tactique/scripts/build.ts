import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { chromium, type Browser } from "playwright";

const ROOT = resolve(import.meta.dir, "..");
const PUBLIC_DIR = join(ROOT, "public");
const DIST_DIR = join(ROOT, "dist");
const ICON_SOURCE = join(PUBLIC_DIR, "icons/icone.svg");
const ICON_SIZES = [180, 192, 512];
const WORKER_SOURCE = join(ROOT, "node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs");
const WORKER_TARGET = join(PUBLIC_DIR, "vendor/maplibre-gl-worker.mjs");

const CACHED_BROWSERS = [
  join(homedir(), "Library/Caches/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-mac-arm64/chrome-headless-shell"),
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];

function copyMaplibreWorker(): void {
  mkdirSync(join(PUBLIC_DIR, "vendor"), { recursive: true });
  cpSync(WORKER_SOURCE, WORKER_TARGET);
  console.log("Worker MapLibre copié dans public/vendor/");
}

async function launchBrowser(): Promise<Browser> {
  try {
    return await chromium.launch();
  } catch (error) {
    const fallback = CACHED_BROWSERS.find((path) => existsSync(path));
    if (!fallback) throw error;
    return chromium.launch({ executablePath: fallback });
  }
}

async function renderIcons(): Promise<void> {
  const svg = await Bun.file(ICON_SOURCE).text();
  const browser = await launchBrowser();
  try {
    for (const size of ICON_SIZES) {
      const page = await browser.newPage({ viewport: { width: size, height: size } });
      await page.setContent(`<html><body style="margin:0">${svg.replace("<svg", `<svg width="${size}" height="${size}"`)}</body></html>`);
      await page.screenshot({ path: join(PUBLIC_DIR, `icons/icone-${size}.png`), omitBackground: false });
      await page.close();
      console.log(`Icône ${size} px écrite`);
    }
  } finally {
    await browser.close();
  }
}

async function bundleClient(): Promise<void> {
  rmSync(DIST_DIR, { recursive: true, force: true });
  const result = await Bun.build({
    entrypoints: [join(ROOT, "src/client/index.html")],
    outdir: DIST_DIR,
    minify: true,
    sourcemap: "linked",
    target: "browser",
  });
  if (!result.success) {
    for (const log of result.logs) console.error(log);
    throw new Error("Échec du bundle client");
  }
  cpSync(PUBLIC_DIR, DIST_DIR, { recursive: true });
  const totalKb = result.outputs.reduce((sum, output) => sum + output.size, 0) / 1024;
  console.log(`Bundle écrit dans dist/ : ${result.outputs.length} fichiers, ${Math.round(totalKb)} ko`);
}

const isSkippingIcons = process.argv.includes("--sans-icones");
copyMaplibreWorker();
if (!isSkippingIcons) await renderIcons();
await bundleClient();
