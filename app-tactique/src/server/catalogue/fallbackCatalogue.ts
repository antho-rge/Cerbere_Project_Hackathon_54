import { parseCatalogue, type Catalogue } from "./catalogue.ts";

const DJI_OUIS = ["04:A8:5A", "0C:9A:E6", "34:D2:62", "48:1C:B9", "4C:43:F6", "58:B8:58", "60:60:1F", "88:29:85", "8C:58:23", "E4:7A:2C"];
const PARROT_OUIS = ["00:12:1C", "00:26:7E", "90:03:B7", "90:3A:E6", "A0:14:3D"];
const NO_WIFI = { ouis: [], ssidMotifs: [], elementsVendeur: [], description: "" };
const NO_BLE = { uuidsService: [], description: "" };
const NO_REMOTE_ID = { transports: [], description: "" };

function sdrPrint(role: string, bandesMHz: [number, number][], largeurMHz: [number, number]) {
  return { role, emetteur: "drone", bandesMHz, largeurMHz, forme: "inconnue", description: "catalogue de secours" };
}

const FALLBACK_DOCUMENT = {
  version: 1,
  miseAJour: "2026-12-12",
  cadre: "Catalogue de secours embarqué dans le serveur, utilisé quand catalogue-drones/catalogue.json est absent ou invalide. Quatre fiches, sans faiblesses détaillées.",
  fiches: [
    {
      id: "dji-ocusync",
      nom: "DJI OcuSync",
      constructeur: "DJI",
      famille: "liaison-proprietaire",
      signature: "dji",
      modeles: ["Mavic", "Mini", "Air", "Avata"],
      bandes: [{ basMHz: 2400, hautMHz: 2483.5 }, { basMHz: 5725, hautMHz: 5850 }],
      empreintes: {
        sdr: [sdrPrint("video", [[2400, 2483.5], [5725, 5850]], [9, 40])],
        wifi: { ...NO_WIFI, ouis: DJI_OUIS },
        ble: NO_BLE,
        remoteId: { transports: ["ble4", "wifi-beacon"], description: "" },
      },
      faiblesses: [],
    },
    {
      id: "parrot-wifi",
      nom: "Parrot en Wi-Fi",
      constructeur: "Parrot",
      famille: "wifi",
      signature: "wifi",
      modeles: ["Anafi", "Bebop", "Disco"],
      bandes: [{ basMHz: 2400, hautMHz: 2483.5 }, { basMHz: 5150, hautMHz: 5850 }],
      empreintes: {
        sdr: [sdrPrint("wifi", [[2400, 2483.5], [5150, 5850]], [16.6, 20])],
        wifi: { ...NO_WIFI, ouis: PARROT_OUIS, ssidMotifs: ["^ANAFI-", "^Bebop2?-", "^DISCO-"] },
        ble: NO_BLE,
        remoteId: { transports: ["wifi-beacon"], description: "" },
      },
      faiblesses: [],
    },
    {
      id: "remote-id",
      nom: "Remote ID",
      constructeur: "",
      famille: "remote-id",
      modeles: [],
      bandes: [{ basMHz: 2400, hautMHz: 2483.5 }],
      empreintes: {
        sdr: [sdrPrint("remote-id", [[2400, 2483.5]], [1, 20])],
        wifi: NO_WIFI,
        ble: NO_BLE,
        remoteId: { transports: ["ble4", "ble5-lr", "wifi-beacon", "wifi-nan"], description: "" },
      },
      faiblesses: [],
    },
    {
      id: "inconnu",
      nom: "Protocole inconnu",
      constructeur: "",
      famille: "liaison-proprietaire",
      modeles: [],
      bandes: [{ basMHz: 2400, hautMHz: 2483.5 }, { basMHz: 5725, hautMHz: 5850 }],
      empreintes: { sdr: [], wifi: NO_WIFI, ble: NO_BLE, remoteId: NO_REMOTE_ID },
      faiblesses: [],
    },
  ],
};

export function fallbackCatalogue(): Catalogue {
  return parseCatalogue(structuredClone(FALLBACK_DOCUMENT), "secours", null)!;
}
