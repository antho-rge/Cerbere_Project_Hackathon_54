import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { networkInterfaces } from "node:os";
import { join } from "node:path";
import QRCode from "qrcode";

export type TlsFiles = { cert: string; key: string };

export function lanAddress(): string | null {
  const interfaces = networkInterfaces();
  const preferred = ["en0", "en1", "wlan0", "eth0"];
  const names = [...preferred.filter((name) => interfaces[name]), ...Object.keys(interfaces).filter((name) => !preferred.includes(name))];
  for (const name of names) {
    for (const entry of interfaces[name] ?? []) {
      if (entry.family === "IPv4" && !entry.internal && !entry.address.startsWith("169.254.")) return entry.address;
    }
  }
  return null;
}

export function ensureSelfSignedCertificate(directory: string, address: string | null): TlsFiles {
  mkdirSync(directory, { recursive: true });
  const cert = join(directory, "cert.pem");
  const key = join(directory, "key.pem");
  const stamp = join(directory, "san.txt");
  const san = ["DNS:localhost", "IP:127.0.0.1", ...(address ? [`IP:${address}`] : [])].join(",");
  const isFresh = existsSync(cert) && existsSync(key) && existsSync(stamp) && readFileSync(stamp, "utf8") === san;
  if (isFresh) return { cert, key };
  const result = Bun.spawnSync([
    "openssl",
    "req",
    "-x509",
    "-newkey",
    "rsa:2048",
    "-nodes",
    "-keyout",
    key,
    "-out",
    cert,
    "-days",
    "30",
    "-subj",
    "/CN=app-tactique",
    "-addext",
    `subjectAltName=${san}`,
  ]);
  if (result.exitCode !== 0) throw new Error(`openssl a échoué : ${result.stderr.toString()}`);
  writeFileSync(stamp, san);
  return { cert, key };
}

export async function terminalQr(url: string): Promise<string> {
  return QRCode.toString(url, { type: "terminal", small: true });
}

export async function svgQr(url: string): Promise<string> {
  return QRCode.toString(url, { type: "svg", margin: 1 });
}
