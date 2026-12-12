import { join } from "node:path";
import { scenarioById, scenarioInfos } from "./sim/scenarios.ts";
import { APP_ROOT, startServer } from "./server.ts";
import { ensureSelfSignedCertificate, lanAddress, terminalQr } from "./network.ts";

export const DEFAULT_PORT = 8780;
const DEFAULT_HOST = "0.0.0.0";

type Environment = { port: number; host: string; token: string | null; publicUrl: string | null };

function readEnvironment(env: NodeJS.ProcessEnv): Environment {
  const port = Number(env.PORT);
  const token = env.JETON?.trim() ?? "";
  const publicUrl = env.URL_PUBLIQUE?.trim() ?? "";
  return {
    port: Number.isInteger(port) && port > 0 ? port : DEFAULT_PORT,
    host: env.HOTE?.trim() || DEFAULT_HOST,
    token: token.length > 0 ? token : null,
    publicUrl: publicUrl.startsWith("http") ? publicUrl : null,
  };
}

type CliOptions = {
  scenarioId: string | null;
  replayFile: string | null;
  replaySpeed: number;
  isTls: boolean;
  port: number;
  isQuiet: boolean;
  isRecording: boolean;
};

function parseArguments(argv: string[], defaultPort: number): CliOptions {
  const options: CliOptions = { scenarioId: null, replayFile: null, replaySpeed: 1, isTls: false, port: defaultPort, isQuiet: false, isRecording: false };
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    const next = () => {
      const value = argv[index + 1];
      if (value === undefined) throw new Error(`valeur attendue après ${argument}`);
      index += 1;
      return value;
    };
    switch (argument) {
      case "--scenario":
        options.scenarioId = next();
        break;
      case "--replay":
        options.replayFile = next();
        break;
      case "--speed":
        options.replaySpeed = Number(next());
        break;
      case "--tls":
        options.isTls = true;
        break;
      case "--port":
        options.port = Number(next());
        break;
      case "--quiet":
        options.isQuiet = true;
        break;
      case "--record":
        options.isRecording = true;
        break;
      case "--help":
        printHelp();
        process.exit(0);
        break;
      default:
        throw new Error(`option inconnue : ${argument}`);
    }
  }
  if (options.scenarioId && !scenarioById(options.scenarioId)) {
    throw new Error(`scénario inconnu : ${options.scenarioId} (connus : ${scenarioInfos().map((info) => info.id).join(", ")})`);
  }
  return options;
}

function printHelp(): void {
  console.log(`Serveur tactique
  --scenario <id>    ${scenarioInfos().map((info) => info.id).join(" | ")}
  --replay <fichier> rejoue une session JSONL (dossier sessions/)
  --speed <x>        vitesse du rejeu (défaut 1)
  --tls              HTTPS avec certificat auto-signé (téléphone sur le même Wi-Fi)
  --port <n>         port (défaut : variable PORT, sinon ${DEFAULT_PORT})
  --record           enregistre le direct en continu dans sessions/ (un fichier par demi-heure d'activité)
Variables : PORT, HOTE (interface d'écoute, défaut ${DEFAULT_HOST}), JETON (accès protégé si définie), URL_PUBLIQUE (adresse des liens et QR d'appairage)`);
}

async function main(): Promise<void> {
  const environment = readEnvironment(process.env);
  const options = parseArguments(process.argv.slice(2), environment.port);
  const tls = options.isTls ? ensureSelfSignedCertificate(join(APP_ROOT, ".certs"), lanAddress()) : null;
  const running = await startServer({
    port: options.port,
    hostname: environment.host,
    tls,
    token: environment.token,
    isDevelopment: process.env.NODE_ENV !== "production",
  });
  if (environment.publicUrl) running.hub.publicUrl = environment.publicUrl;
  if (options.scenarioId) running.hub.live.control({ action: "loadScenario", scenarioId: options.scenarioId });
  const recordingFile = options.isRecording ? running.hub.startContinuousRecording() : null;
  if (options.replayFile && !running.hub.startReplay(options.replayFile, options.replaySpeed)) {
    console.error(`Rejeu impossible : ${options.replayFile}`);
  }
  const baseUrl = running.lanUrl ?? running.localUrl;
  const shareUrl = environment.token ? `${baseUrl}/?jeton=${encodeURIComponent(environment.token)}` : baseUrl;
  console.log(`\nServeur tactique prêt`);
  console.log(`  sur cette machine : ${running.localUrl}`);
  if (running.lanUrl) console.log(`  sur le réseau     : ${running.lanUrl}`);
  console.log(`  WebSocket nœuds   : ${baseUrl.replace(/^http/, "ws")}/ws`);
  console.log(`  jeton             : ${environment.token ? "actif (hello.token, en-tête x-jeton ou ?jeton=)" : "aucun"}`);
  if (options.scenarioId) console.log(`  scénario          : ${options.scenarioId}`);
  if (options.replayFile) console.log(`  rejeu             : ${options.replayFile}`);
  if (recordingFile) console.log(`  enregistrement    : continu, ${recordingFile.split("/").pop()}`);
  if (!options.isTls) console.log(`  HTTPS téléphone   : bun run tunnel, bun run usb ou bun run lan`);
  if (options.isTls) console.log(`  certificat auto-signé : accepter l'avertissement du navigateur une fois`);
  if (!options.isQuiet) console.log(`\n${await terminalQr(shareUrl)}`);
  const shutdown = async () => {
    await running.stop();
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}

main().catch((error: unknown) => {
  console.error(`Erreur : ${(error as Error).message}`);
  process.exit(1);
});
