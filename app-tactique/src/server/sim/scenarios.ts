import type { AgentClass, AntennaKind, EmissionKind, ScenarioInfo, SimEmitterKind, SimRemoteId } from "../../shared/protocol.ts";
import type { SdrModel } from "./sdrModels.ts";

export type Offset = [eastM: number, northM: number];

export type AgentPlan = {
  name: string;
  at: Offset;
  sdr: SdrModel;
  antenna: AntennaKind;
  headingDeg: number;
  path?: Offset[];
  agentClass?: AgentClass;
};

export type EmitterPlan = {
  name: string;
  kind: SimEmitterKind;
  emission: EmissionKind;
  at: Offset;
  altM: number;
  path?: Offset[];
  speedMs: number;
  linkedToIndex?: number;
  remoteId?: SimRemoteId | null;
};

export type TimelineStep = { atS: number; agentName: string; isFailed: boolean };

export type ScenarioPlan = {
  info: ScenarioInfo;
  agents: AgentPlan[];
  emitters: EmitterPlan[];
  timeline: TimelineStep[];
};

const SQUARE_TEAM: AgentPlan[] = [
  { name: "Alpha", at: [-260, -210], sdr: "rtlsdr", antenna: "omni", headingDeg: 45 },
  { name: "Bravo", at: [270, -230], sdr: "rtlsdr", antenna: "omni", headingDeg: 315 },
  { name: "Charlie", at: [290, 240], sdr: "rtlsdr", antenna: "directive", headingDeg: 225 },
  { name: "Delta", at: [-240, 260], sdr: "rtlsdr", antenna: "omni", headingDeg: 135, path: [[-240, 260], [-60, 320], [-240, 260]] },
  { name: "Echo", at: [40, 30], sdr: "hackrf", antenna: "omni", headingDeg: 0 },
];

export const DEMO_SCENARIO_ID = "mixte-24-58";

const MIXED_TEAM: AgentPlan[] = [
  { name: "Tel Alpha", at: [-280, -230], sdr: "none", antenna: "omni", headingDeg: 45, agentClass: "phone-wifi" },
  { name: "Tel Bravo", at: [300, -250], sdr: "none", antenna: "omni", headingDeg: 315, agentClass: "phone-wifi" },
  { name: "Tel Charlie", at: [290, 280], sdr: "none", antenna: "omni", headingDeg: 225, agentClass: "phone-wifi", path: [[290, 280], [120, 330], [290, 280]] },
  { name: "Tel Delta", at: [-260, 270], sdr: "none", antenna: "omni", headingDeg: 135, agentClass: "phone-wifi" },
  { name: "PC Wi-Fi", at: [10, -30], sdr: "none", antenna: "omni", headingDeg: 0, agentClass: "pc-wifi" },
  { name: "SDR Ouest", at: [-380, 20], sdr: "hackrf", antenna: "directive", headingDeg: 90, agentClass: "sdr-wide" },
  { name: "SDR Est", at: [380, 40], sdr: "rsa306b", antenna: "directive", headingDeg: 270, agentClass: "sdr-wide" },
];

export const SCENARIOS: ScenarioPlan[] = [
  {
    info: {
      id: DEMO_SCENARIO_ID,
      title: "Mixte 2,4 et 5,8 GHz",
      summary:
        "Un DJI 5,8 GHz avec Remote ID honnête, un Parrot en Wi-Fi sans Remote ID, un drone qui annonce une position décalée de 400 m. Quatre téléphones, un PC Wi-Fi, deux stations SDR directives.",
    },
    agents: MIXED_TEAM,
    emitters: [
      {
        name: "DJI Mavic",
        kind: "drone",
        emission: "dji58",
        at: [120, 150],
        altM: 80,
        path: [[120, 150], [220, 60], [60, -40], [-40, 120], [120, 150]],
        speedMs: 6,
        remoteId: { isEnabled: true, transport: "ble4", spoofOffsetM: 0 },
      },
      {
        name: "Parrot Anafi",
        kind: "drone",
        emission: "wifi-parrot",
        at: [-160, -90],
        altM: 50,
        path: [[-160, -90], [-60, -160], [-200, -10], [-160, -90]],
        speedMs: 4,
        remoteId: null,
      },
      {
        name: "Usurpateur",
        kind: "drone",
        emission: "dji24",
        at: [40, -140],
        altM: 40,
        path: [[40, -140], [100, -110], [40, -140]],
        speedMs: 2,
        remoteId: { isEnabled: true, transport: "ble4", spoofOffsetM: 400 },
      },
    ],
    timeline: [],
  },
  {
    info: {
      id: "traversee",
      title: "Traversée",
      summary: "Un drone ELRS 868 MHz traverse la zone d'ouest en est à 60 m, cinq opérateurs au sol.",
    },
    agents: SQUARE_TEAM,
    emitters: [
      { name: "Drone 1", kind: "drone", emission: "elrs868", at: [-650, -120], altM: 60, path: [[-650, -120], [650, 160]], speedMs: 9 },
    ],
    timeline: [],
  },
  {
    info: {
      id: "stationnaire-pilote",
      title: "Stationnaire et pilote",
      summary: "Un drone ELRS en vol stationnaire à 40 m et son pilote au sol qui émet plus fort que lui.",
    },
    agents: SQUARE_TEAM,
    emitters: [
      { name: "Drone 1", kind: "drone", emission: "elrs868", at: [130, 170], altM: 40, speedMs: 0 },
      { name: "Pilote", kind: "pilot", emission: "elrs868", at: [-160, -70], altM: 1.5, speedMs: 0, linkedToIndex: 0 },
    ],
    timeline: [],
  },
  {
    info: {
      id: "deux-drones",
      title: "Deux drones",
      summary: "Un drone ELRS 868 MHz et un drone DJI 2,4 GHz. Seuls les HackRF et le PC central voient le 2,4 GHz.",
    },
    agents: [
      { name: "Alpha", at: [-260, -210], sdr: "rtlsdr", antenna: "omni", headingDeg: 45 },
      { name: "Bravo", at: [270, -230], sdr: "rtlsdr", antenna: "omni", headingDeg: 315 },
      { name: "Charlie", at: [290, 240], sdr: "hackrf", antenna: "omni", headingDeg: 225 },
      { name: "Delta", at: [-240, 260], sdr: "hackrf", antenna: "omni", headingDeg: 135 },
      { name: "PC central", at: [-30, 20], sdr: "rsa306b", antenna: "omni", headingDeg: 0 },
    ],
    emitters: [
      { name: "Drone ELRS", kind: "drone", emission: "elrs868", at: [-600, 200], altM: 70, path: [[-600, 200], [500, -150]], speedMs: 8 },
      { name: "Drone DJI", kind: "drone", emission: "dji24", at: [150, 80], altM: 50, path: [[150, 80], [220, 180], [60, 220], [150, 80]], speedMs: 3 },
    ],
    timeline: [],
  },
  {
    info: {
      id: "noeud-tombe",
      title: "Nœud qui tombe",
      summary: "Un drone tourne au-dessus de la zone. Bravo tombe à 20 s et revient à 60 s : la piste doit tenir.",
    },
    agents: SQUARE_TEAM,
    emitters: [
      {
        name: "Drone 1",
        kind: "drone",
        emission: "elrs868",
        at: [0, 0],
        altM: 50,
        path: [[0, 0], [150, 100], [0, 200], [-150, 100], [0, 0]],
        speedMs: 6,
      },
    ],
    timeline: [
      { atS: 20, agentName: "Bravo", isFailed: true },
      { atS: 60, agentName: "Bravo", isFailed: false },
    ],
  },
];

export function scenarioById(scenarioId: string): ScenarioPlan | undefined {
  return SCENARIOS.find((scenario) => scenario.info.id === scenarioId);
}

export function scenarioInfos(): ScenarioInfo[] {
  return SCENARIOS.map((scenario) => scenario.info);
}
