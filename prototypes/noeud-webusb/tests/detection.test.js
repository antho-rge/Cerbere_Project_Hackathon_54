import { expect, test } from "bun:test";
import { planAccords, REGLAGES_PAR_DEFAUT } from "../js/moteur.js";
import { ouvrirSimule } from "../js/sources.js";

function appelerWorker(worker) {
  let suivant = 0;
  const attentes = new Map();
  worker.onmessage = ({ data }) => {
    const { resoudre, rejeter } = attentes.get(data.id);
    attentes.delete(data.id);
    if (data.erreur) rejeter(new Error(data.erreur));
    else resoudre(data.resultat);
  };
  return (operation, parametres) => new Promise((resoudre, rejeter) => {
    const id = suivant++;
    attentes.set(id, { resoudre, rejeter });
    worker.postMessage({ id, operation, parametres });
  });
}

test("le worker reconnaît l'ELRS simulé comme saut de fréquence", async () => {
  const r = REGLAGES_PAR_DEFAUT;
  const { appareil } = ouvrirSimule(7);
  appareil.readSamples = async function (nombre) {
    const debutS = this.lus / this.debitHz;
    this.lus += nombre;
    return { data: this.genererBloc(debutS, nombre).buffer };
  };
  const worker = new Worker(new URL("../js/traitement.worker.js", import.meta.url));
  const appeler = appelerWorker(worker);
  const toutes = [];
  let tMs = 0;
  for (let tour = 0; tour < 12; tour++) {
    await appeler("debutBalayage", { centreHz: r.scanCentreHz, largeurHz: r.scanLargeurHz, binHz: r.debitHz / r.tailleFft });
    for (const accord of planAccords(r.scanCentreHz, r.scanLargeurHz, r.debitHz)) {
      await appareil.setCenterFrequency(accord);
      const nombre = Math.floor((r.debitHz * r.palierMs) / 1000 / r.tailleFft) * r.tailleFft;
      const { data } = await appareil.readSamples(nombre);
      await appeler("palier", {
        octets: data, accordHz: accord, debitHz: r.debitHz, tDebutMs: tMs, tailleFft: r.tailleFft,
        canalHz: r.canalHz, seuilDb: r.seuilDb, tache: { centreHz: r.scanCentreHz, largeurHz: r.scanLargeurHz },
        fenetreMs: r.fenetreSignatureMs,
      });
      tMs += (nombre / r.debitHz) * 1000;
    }
    const bilan = await appeler("finBalayage", { points: r.pointsSpectre, detectionsParS: r.detectionsParS });
    expect(bilan.moyenneDb.length).toBeGreaterThan(400);
    toutes.push(...bilan.detections);
  }
  worker.terminate();
  const elrs = toutes.filter((d) => d.signature === "elrs");
  expect(elrs.length).toBeGreaterThan(0);
  const meilleure = elrs.reduce((a, b) => (b.canaux > a.canaux ? b : a));
  expect(meilleure.canaux).toBeGreaterThanOrEqual(8);
  expect(meilleure.snrDb).toBeGreaterThan(15);
  expect(meilleure.dureeRafaleMs).toBeGreaterThan(7);
  expect(meilleure.dureeRafaleMs).toBeLessThan(11);
  expect(meilleure.periodeMs).toBeGreaterThan(9);
  expect(meilleure.periodeMs).toBeLessThan(11);
}, 30000);

test("le décimateur et l'amplitude répondent", async () => {
  const worker = new Worker(new URL("../js/traitement.worker.js", import.meta.url));
  const appeler = appelerWorker(worker);
  const { appareil } = ouvrirSimule(3);
  const octets = appareil.genererBloc(0, 120 * 1024).buffer;
  const amplitude = await appeler("amplitude", {
    octets: octets.slice(0), accordHz: 866.5e6, debitHz: 2.4e6, tailleFft: 1024,
    basHz: 865.6e6, hautHz: 867.4e6, dtMs: 20, cle: "t-1",
  });
  expect(amplitude.echantillonsDb.length).toBe(2);
  const iq = await appeler("iq", { octets, tacheId: "t-2", debitHz: 2.4e6, decalageHz: -600e3, facteur: 4 });
  expect(iq.debitSortieHz).toBe(600e3);
  expect(iq.cu8.length).toBe((120 * 1024 / 4) * 2);
  worker.terminate();
});
