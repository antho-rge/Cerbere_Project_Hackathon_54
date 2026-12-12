export type PcClass = "pc-wifi" | "sdr-wide";

export type PairingTarget = {
  agentClass: PcClass;
  serverUrl: string;
  pcNodeId: string;
  phoneNodeId: string;
  name: string;
  token?: string | null;
};

export type AgentCommand = { title: string; directory: string; lines: string[]; note: string };

export function socketUrlOf(pageUrl: string): string {
  const url = new URL(pageUrl);
  const scheme = url.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${url.host}/ws`;
}

export function isLocalOnly(pageUrl: string): boolean {
  const host = new URL(pageUrl).hostname;
  return host === "localhost" || host === "127.0.0.1" || host === "::1" || host === "[::1]";
}

function quoted(value: string): string {
  return /^[\w.-]+$/.test(value) ? value : `"${value.replaceAll('"', "")}"`;
}

function commonFlags(target: PairingTarget, idFlag: "--node-id" | "--id"): string[] {
  const socket = socketUrlOf(target.serverUrl);
  const flags = [`--serveur ${socket}`, `${idFlag} ${target.pcNodeId}`, `--nom ${quoted(target.name)}`, `--apparie ${target.phoneNodeId}`];
  if (socket.startsWith("wss://") && idFlag === "--id") flags.push("--tls-non-verifie");
  if (target.token && idFlag === "--node-id") flags.push(`--jeton ${quoted(target.token)}`);
  return flags;
}

export function commandsFor(target: PairingTarget): AgentCommand[] {
  if (target.agentClass === "pc-wifi") {
    const flags = commonFlags(target, "--node-id").join(" ");
    return [
      {
        title: "Windows, Remote ID par Bluetooth du PC",
        directory: "Recherche\\Pocs\\noeud-wifi-ble",
        lines: [`uv run noeud-rid ${flags} ble`],
        note: "Fonctionne avec la puce Bluetooth du PC. Le mode Wi-Fi de noeud-rid n'existe que sous macOS pour l'instant.",
      },
      {
        title: "macOS, scan Wi-Fi",
        directory: "Recherche/Pocs/noeud-wifi-ble",
        lines: [`uv run noeud-rid ${flags} wifi --periode 5`],
        note: "Autoriser la localisation pour le Terminal, sinon les BSSID restent vides.",
      },
    ];
  }
  const flags = commonFlags(target, "--id").join(" ");
  return [
    {
      title: "Windows, HackRF One sur 2,4 GHz",
      directory: "Recherche\\Pocs\\noeud-rtlsdr",
      lines: [`.venv\\Scripts\\python -m noeud.cli --source hackrf --centre 2437e6 --largeur 20e6 ${flags}`],
      note: "Il faut hackrf_transfer dans le PATH. Le RSA306B n'a pas encore de source dans le nœud.",
    },
    {
      title: "Essai sans matériel",
      directory: "Recherche/Pocs/noeud-rtlsdr",
      lines: [`.venv/bin/python -m noeud.cli --source synthetique ${flags}`],
      note: "Vérifie le branchement au serveur avant le terrain.",
    },
  ];
}

export function pairingPhoneUrl(serverUrl: string, phoneNodeId: string, name: string, token: string | null = null): string {
  const url = new URL(serverUrl);
  url.pathname = "/";
  url.search = "";
  url.searchParams.set("vue", "operateur");
  url.searchParams.set("agent", "pose");
  url.searchParams.set("noeud", phoneNodeId);
  url.searchParams.set("nom", name);
  if (token) url.searchParams.set("jeton", token);
  return url.toString();
}
