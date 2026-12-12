import { chromium, type Browser, type ConsoleMessage, type Page } from "playwright";
import { mkdir, readdir, writeFile } from "node:fs/promises";
import { homedir } from "node:os";

const BASE_URL = process.env.BASE_URL ?? "http://localhost:5173";
const OUTPUT = new URL("../captures/", import.meta.url).pathname;
const VERSIONS = ["jour", "nuit"] as const;
const VIEWS = ["operateur", "commandement"] as const;
const WIDTHS = [
  { name: "390", width: 390, height: 844, scale: 2, isMobile: true },
  { name: "1440", width: 1440, height: 900, scale: 1, isMobile: false },
] as const;
const SETTLE_MS = Number(process.env.SETTLE_MS ?? 10000);
const ONLY = process.env.ONLY ?? "";
const IGNORED_CONSOLE = [/\[Bun\]/, /Hot-module-reloading/, /GL Driver Message/, /Service Worker registration blocked/];

type Problem = { capture: string; kind: string; text: string };
type Prepare = (page: Page) => Promise<void>;

const AGENT_BY_VIEW: Record<string, string> = { operateur: "&agent=telephone", commandement: "&agent=ecran", inscription: "" };

async function capture(browser: Browser, version: string, view: string, size: (typeof WIDTHS)[number], extra: string, suffix: string, problems: Problem[], prepare?: Prepare): Promise<void> {
  const name = `${view}-${version}-${size.name}${suffix}`;
  if (ONLY && !name.includes(ONLY)) return;
  const context = await browser.newContext({
    viewport: { width: size.width, height: size.height },
    deviceScaleFactor: size.scale,
    isMobile: size.isMobile,
    hasTouch: size.isMobile,
    locale: "fr-FR",
    serviceWorkers: "block",
  });
  const page = await context.newPage();
  page.on("console", (message: ConsoleMessage) => {
    if (message.type() !== "error" && message.type() !== "warning") return;
    const text = message.text();
    if (IGNORED_CONSOLE.some((pattern) => pattern.test(text))) return;
    problems.push({ capture: name, kind: message.type(), text: text.split("\n")[0] ?? text });
  });
  page.on("pageerror", (error) => problems.push({ capture: name, kind: "exception", text: error.message }));
  page.on("response", (response) => {
    if (response.status() >= 400) problems.push({ capture: name, kind: `http ${response.status()}`, text: response.url().slice(0, 160) });
  });
  page.on("requestfailed", (request) => {
    const failure = request.failure()?.errorText ?? "";
    if (failure.includes("ERR_ABORTED")) return;
    problems.push({ capture: name, kind: "requête", text: `${request.url().slice(0, 140)} ${failure}` });
  });
  const sensors = view === "operateur" ? `&capteurs=simules&nom=Opérateur&noeud=p-capture-${size.name}` : `&noeud=u-capture-${size.name}`;
  const target = view === "inscription" ? `/?version=${version}&nom=Alpha${extra}` : `/?version=${version}&vue=${view}${AGENT_BY_VIEW[view]}${sensors}${extra}`;
  await page.goto(`${BASE_URL}${target}`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(view === "inscription" ? 1500 : SETTLE_MS);
  if (prepare) await prepare(page);
  await page.screenshot({ path: `${OUTPUT}${name}.png` });
  await context.close();
}

async function cachedHeadlessShells(): Promise<string[]> {
  const root = `${homedir()}/Library/Caches/ms-playwright`;
  try {
    const entries = await readdir(root);
    return entries
      .filter((entry) => entry.startsWith("chromium_headless_shell-"))
      .sort()
      .reverse()
      .flatMap((entry) => [`${root}/${entry}/chrome-headless-shell-mac-arm64/chrome-headless-shell`, `${root}/${entry}/chrome-linux/headless_shell`]);
  } catch {
    return [];
  }
}

async function launchBrowser(): Promise<Browser> {
  const candidates = [process.env.CHROMIUM_PATH, ...(await cachedHeadlessShells()), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];
  try {
    return await chromium.launch();
  } catch (error) {
    for (const executablePath of candidates) {
      if (!executablePath) continue;
      try {
        return await chromium.launch({ executablePath });
      } catch {
        continue;
      }
    }
    throw error;
  }
}

async function main(): Promise<void> {
  await mkdir(OUTPUT, { recursive: true });
  const browser = await launchBrowser();
  const problems: Problem[] = [];
  try {
    for (const view of VIEWS) {
      for (const version of VERSIONS) {
        for (const size of WIDTHS) await capture(browser, version, view, size, "", "", problems);
      }
    }
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=carte&panneau=simulation&verite=1", "-simulation", problems);
    await capture(browser, "nuit", "commandement", WIDTHS[1], "&onglet=carte&panneau=spectre", "-spectre", problems);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&rendu=heatmap&fond=plan-ign", "-planign-chaleur", problems);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&rendu=faisceaux&fond=ortho", "-photo-faisceaux", problems);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=carte&panneau=annonces", "-annonces", problems);
    const openFirstDrone: Prepare = async (page) => {
      await page.locator(".registre tbody tr").first().click();
      await page.waitForTimeout(1500);
    };
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=drones", "-drones", problems, openFirstDrone);
    await capture(browser, "nuit", "commandement", WIDTHS[1], "&onglet=drones", "-drones", problems, openFirstDrone);
    await capture(browser, "jour", "commandement", WIDTHS[0], "&onglet=drones", "-drones", problems);
    await capture(browser, "nuit", "commandement", WIDTHS[0], "&onglet=drones", "-drones-fiche", problems, openFirstDrone);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=agents", "-agents", problems);
    await capture(browser, "nuit", "commandement", WIDTHS[1], "&onglet=agents", "-agents", problems);
    await capture(browser, "jour", "commandement", WIDTHS[0], "&onglet=agents", "-agents", problems);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=taches&demo=registre", "-taches", problems);
    await capture(browser, "nuit", "commandement", WIDTHS[1], "&onglet=taches&demo=registre", "-taches", problems);
    await capture(browser, "jour", "commandement", WIDTHS[0], "&onglet=taches&demo=registre", "-taches", problems);
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=drones", "-carte-drone-en-vue", problems, async (page) => {
      await page.locator(".registre tbody tr").first().click();
      await page.getByRole("button", { name: "Voir sur la carte" }).click();
      await page.waitForTimeout(1500);
    });
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=drones", "-tache-depuis-drone", problems, async (page) => {
      await page.locator(".registre tbody tr").first().click();
      await page.getByRole("button", { name: "Lancer une tâche sur ce drone" }).click();
      await page.waitForTimeout(800);
    });
    await capture(browser, "jour", "commandement", WIDTHS[1], "&onglet=carte&panneau=pistes", "-legende", problems, async (page) => {
      await page.getByRole("button", { name: "Légende" }).click();
      await page.waitForTimeout(300);
    });
    await capture(browser, "jour", "commandement", WIDTHS[1], "&demo=annonces&onglet=carte&panneau=annonces", "-annonces-demo", problems);
    await capture(browser, "jour", "operateur", WIDTHS[0], "", "-reglages", problems, async (page) => {
      await page.getByRole("button", { name: "Réglages" }).click();
      await page.waitForTimeout(500);
    });
    await capture(browser, "jour", "operateur", WIDTHS[0], "", "-releve", problems, async (page) => {
      await page.getByRole("button", { name: "Relèvement" }).click();
      await page.waitForTimeout(500);
    });
    await capture(browser, "nuit", "operateur", WIDTHS[0], "", "-calibration", problems, async (page) => {
      await page.getByRole("button", { name: "Calibrer" }).click();
      await page.waitForTimeout(500);
    });
    await capture(browser, "nuit", "operateur", WIDTHS[0], "&disposition=cadran", "-cadran", problems);
    await capture(browser, "jour", "operateur", WIDTHS[0], "", "-sdr-virtuel", problems, async (page) => {
      await page.getByRole("button", { name: "SDR virtuel" }).click();
      await page.waitForTimeout(4000);
    });
    await capture(browser, "jour", "commandement", WIDTHS[1], "", "-qr", problems, async (page) => {
      await page.getByRole("button", { name: "QR" }).click();
      await page.waitForTimeout(800);
    });
    await capture(browser, "nuit", "commandement", WIDTHS[0], "&onglet=taches&demo=registre", "-taches", problems);
    await capture(browser, "nuit", "commandement", WIDTHS[1], "&demo=annonces&onglet=carte&panneau=annonces", "-annonces-demo", problems);
    await capture(browser, "jour", "inscription", WIDTHS[1], "", "", problems);
    await capture(browser, "nuit", "inscription", WIDTHS[0], "", "", problems);
    await capture(browser, "jour", "inscription", WIDTHS[1], "", "-appairage-sdr", problems, async (page) => {
      await page.getByText("PC avec HackRF ou RSA306B").click();
      await page.waitForTimeout(1500);
    });
    await capture(browser, "jour", "inscription", WIDTHS[0], "", "-appairage-wifi", problems, async (page) => {
      await page.getByText("PC avec carte Wi-Fi").click();
      await page.waitForTimeout(1500);
    });
  } finally {
    await browser.close();
  }
  const report = problems.length === 0 ? "Aucune erreur de console.\n" : problems.map((problem) => `${problem.capture}\t${problem.kind}\t${problem.text}`).join("\n") + "\n";
  await writeFile(`${OUTPUT}console.txt`, report);
  console.log(`Captures dans ${OUTPUT}`);
  console.log(report);
}

await main();
