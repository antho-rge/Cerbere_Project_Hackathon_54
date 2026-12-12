const HEAD_LINKS: Record<string, string>[] = [
  { rel: "manifest", href: "/manifest.webmanifest" },
  { rel: "icon", href: "/icons/icone.svg", type: "image/svg+xml" },
  { rel: "apple-touch-icon", href: "/icons/icone-180.png" },
];

export function installHeadLinks(): void {
  for (const attributes of HEAD_LINKS) {
    const link = document.createElement("link");
    for (const [name, value] of Object.entries(attributes)) link.setAttribute(name, value);
    document.head.append(link);
  }
}

export function registerServiceWorker(): void {
  if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
  if (new URLSearchParams(location.search).get("sw") === "0") return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
  });
}
