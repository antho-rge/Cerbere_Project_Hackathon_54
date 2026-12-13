const un = (x) => Math.round(x * 10) / 10;

export const ModeTache = Object.freeze({ SCAN: "scan", AMPLITUDE: "amplitude", IQ: "iq" });

export function hello({ nodeId, nom, apparie, caps }) {
  const message = { type: "hello", nodeId, name: nom, kind: "sdr", caps };
  if (apparie) message.pairedWith = apparie;
  return message;
}

export const ping = (t0) => ({ type: "ping", t0 });

export const horloge = (nodeId, decalageMs, allerRetourMs) => ({
  type: "clock", nodeId, offsetMs: un(decalageMs), delayMs: un(allerRetourMs),
});

export function spectre(nodeId, t, centreHz, largeurHz, binsDb, plancherDb, maxDb, rbwHz) {
  return {
    type: "spectrum", nodeId, t, centerHz: Math.round(centreHz), spanHz: Math.round(largeurHz),
    binsDb: Array.from(binsDb, un), noiseFloorDb: un(plancherDb), maxDb: Array.from(maxDb, un), rbwHz: un(rbwHz),
  };
}

export function detection(nodeId, t, c) {
  return {
    type: "detection", nodeId, t, freqHz: Math.round(c.freqHz), bwHz: Math.round(c.largeurHz),
    rssiDb: un(c.rssiDb), snrDb: un(c.snrDb), signature: c.signature, confidence: c.confiance,
    hint: c.indice, hopping: c.saut, channels: c.canaux, burstMs: Math.round(c.dureeRafaleMs * 100) / 100,
    periodMs: c.periodeMs === null ? null : Math.round(c.periodeMs * 100) / 100, bursts: c.nombre,
  };
}

export function amplitude(nodeId, t0, dtMs, freqHz, largeurHz, echantillonsDb, plancherDb, couvertHz) {
  return {
    type: "amplitude", nodeId, t0: Math.round(t0), dtMs: Math.round(dtMs * 1000) / 1000,
    freqHz: Math.round(freqHz), bwHz: Math.round(largeurHz), samplesDb: echantillonsDb.map(un),
    noiseFloorDb: un(plancherDb), coveredHz: couvertHz.map(Math.round),
  };
}

function base64(octets) {
  let binaire = "";
  const morceau = 0x8000;
  for (let i = 0; i < octets.length; i += morceau) binaire += String.fromCharCode(...octets.subarray(i, i + morceau));
  return btoa(binaire);
}

export function iq(nodeId, t0, centreHz, debitHz, octets, sequence) {
  return {
    type: "iq", nodeId, t0: Math.round(t0), centerHz: Math.round(centreHz), rateHz: Math.round(debitHz),
    format: "cu8", dataB64: base64(octets), seq: sequence,
  };
}

const OBLIGATOIRES = {
  pong: ["t0", "t1", "t2"],
  task: ["taskId", "mode", "centerHz", "spanHz", "durationMs"],
};

export function decoder(texte) {
  const message = JSON.parse(texte);
  if (!message || typeof message !== "object" || typeof message.type !== "string") throw new Error("message sans type");
  for (const champ of OBLIGATOIRES[message.type] ?? []) {
    if (!(champ in message)) throw new Error(`${message.type} : champ ${champ} absent`);
  }
  if (message.type === "task" && !Object.values(ModeTache).includes(message.mode)) {
    throw new Error(`mode de tâche inconnu : ${message.mode}`);
  }
  return message;
}
