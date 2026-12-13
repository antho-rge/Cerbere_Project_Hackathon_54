import { ModeTache, amplitude, detection, iq, spectre } from "./protocole.js";

const FRACTION_UTILE = 0.8;
const MARGE_DECALAGE = 0.45;
const SURECHANTILLONNAGE_IQ = 1.25;

export const REGLAGES_PAR_DEFAUT = Object.freeze({
  debitHz: 2.4e6,
  gainDb: 30,
  ppm: 0,
  scanCentreHz: 866.5e6,
  scanLargeurHz: 7e6,
  tailleFft: 1024,
  palierMs: 100,
  stabilisationMs: 10,
  seuilDb: 8,
  canalHz: 25e3,
  pointsSpectre: 512,
  spectresParS: 3,
  detectionsParS: 1,
  fenetreSignatureMs: 3000,
  amplitudeDtMs: 20,
  amplitudeEnvoiMs: 250,
  iqBudgetOctetsS: 250000,
  iqBlocMs: 50,
});

export function planAccords(centreHz, largeurHz, debitHz) {
  const utile = debitHz * FRACTION_UTILE;
  if (largeurHz <= utile) return [centreHz];
  const nombre = Math.ceil(largeurHz / utile);
  const pas = (largeurHz - utile) / (nombre - 1);
  const premier = centreHz - (largeurHz - utile) / 2;
  return Array.from({ length: nombre }, (_, i) => premier + i * pas);
}

class Calculateur {
  constructor() {
    this.worker = new Worker(new URL("./traitement.worker.js", import.meta.url));
    this.attentes = new Map();
    this.suivant = 0;
    this.worker.onmessage = ({ data }) => {
      const attente = this.attentes.get(data.id);
      this.attentes.delete(data.id);
      if (data.erreur) attente.rejeter(new Error(data.erreur));
      else attente.resoudre(data.resultat);
    };
  }

  executer(operation, parametres, transferts = []) {
    const id = this.suivant++;
    return new Promise((resoudre, rejeter) => {
      this.attentes.set(id, { resoudre, rejeter });
      this.worker.postMessage({ id, operation, parametres }, transferts);
    });
  }
}

const tacheScan = (reglages) => ({
  taskId: "defaut", mode: ModeTache.SCAN, centerHz: reglages.scanCentreHz, spanHz: reglages.scanLargeurHz,
  durationMs: 0, recueMs: performance.now(),
});

const estExpiree = (tache) => tache.durationMs > 0 && performance.now() - tache.recueMs >= tache.durationMs;

export class Moteur extends EventTarget {
  constructor({ appareil, client, nodeId, reglages }) {
    super();
    this.appareil = appareil;
    this.client = client;
    this.nodeId = nodeId;
    this.reglages = { ...REGLAGES_PAR_DEFAUT, ...reglages };
    this.calculateur = new Calculateur();
    this.tacheScan = tacheScan(this.reglages);
    this.tache = this.tacheScan;
    this.accordHz = null;
    this.actif = false;
    this.indexPalier = 0;
    this.dernierSpectreMs = -Infinity;
    this.iqEtat = null;
    this.traitements = {
      [ModeTache.SCAN]: (t) => this.balayer(t),
      [ModeTache.AMPLITUDE]: (t) => this.mesurerAmplitude(t),
      [ModeTache.IQ]: (t) => this.diffuserIq(t),
    };
  }

  async preparer() {
    const { appareil, reglages } = this;
    await appareil.setSampleRate(reglages.debitHz);
    if (reglages.ppm) await appareil.setFrequencyCorrection(reglages.ppm);
    await appareil.setGain(reglages.gainDb);
    await this.accorder(reglages.scanCentreHz);
    await appareil.resetBuffer();
  }

  definirTache(message) {
    const tache = { ...message, recueMs: performance.now() };
    this.tache = tache;
    if (tache.mode === ModeTache.SCAN) this.tacheScan = tache;
    this.signaler("tache", tache);
  }

  tacheCourante() {
    if (estExpiree(this.tache)) {
      this.tache = this.tacheScan;
      this.signaler("tache", this.tache);
    }
    return this.tache;
  }

  async tourner() {
    this.actif = true;
    while (this.actif) {
      const tache = this.tacheCourante();
      try {
        await this.traitements[tache.mode](tache);
      } catch (erreur) {
        this.signaler("erreur", erreur);
        this.actif = false;
      }
    }
  }

  arreter() {
    this.actif = false;
  }

  async accorder(frequenceHz) {
    if (frequenceHz === this.accordHz) return false;
    await this.appareil.setCenterFrequency(frequenceHz);
    this.accordHz = frequenceHz;
    return true;
  }

  async lire(accordHz, dureeMs) {
    const { debitHz, tailleFft, stabilisationMs } = this.reglages;
    if (await this.accorder(accordHz)) {
      await this.appareil.readSamples(Math.max(Math.round((debitHz * stabilisationMs) / 1000 / 512) * 512, 512));
    }
    const nombre = Math.max(Math.floor((debitHz * dureeMs) / 1000 / tailleFft), 1) * tailleFft;
    const bloc = await this.appareil.readSamples(nombre);
    const tDebutMs = this.client.horloge.maintenantMs() - (nombre / debitHz) * 1000;
    return { octets: bloc.data, tDebutMs };
  }

  async balayer(tache) {
    const r = this.reglages;
    await this.calculateur.executer("debutBalayage", {
      centreHz: tache.centerHz, largeurHz: tache.spanHz, binHz: r.debitHz / r.tailleFft,
    });
    for (const accord of planAccords(tache.centerHz, tache.spanHz, r.debitHz)) {
      if (this.tache !== tache || !this.actif) return;
      const { octets, tDebutMs } = await this.lire(accord, r.palierMs);
      await this.calculateur.executer("palier", {
        octets, accordHz: accord, debitHz: r.debitHz, tDebutMs, tailleFft: r.tailleFft, canalHz: r.canalHz,
        seuilDb: r.seuilDb, tache: { centreHz: tache.centerHz, largeurHz: tache.spanHz },
        fenetreMs: r.fenetreSignatureMs,
      }, [octets]);
    }
    const bilan = await this.calculateur.executer("finBalayage", {
      points: r.pointsSpectre, detectionsParS: r.detectionsParS,
    });
    const t = this.client.horloge.maintenantMs();
    if (performance.now() - this.dernierSpectreMs >= 1000 / r.spectresParS) {
      this.dernierSpectreMs = performance.now();
      this.client.envoyer(spectre(this.nodeId, t, tache.centerHz, tache.spanHz, bilan.moyenneDb, bilan.plancherDb,
        bilan.maxiDb, bilan.binHz));
    }
    this.signaler("spectre", { ...bilan, centreHz: tache.centerHz, largeurHz: tache.spanHz });
    for (const candidat of bilan.detections) {
      this.client.envoyer(detection(this.nodeId, t, candidat));
      this.signaler("detection", candidat);
    }
  }

  async mesurerAmplitude(tache) {
    const r = this.reglages;
    const accords = planAccords(tache.centerHz, tache.spanHz, r.debitHz);
    this.indexPalier = (this.indexPalier + 1) % accords.length;
    const accord = accords[this.indexPalier];
    const { octets, tDebutMs } = await this.lire(accord, r.amplitudeEnvoiMs);
    const demiUtile = (r.debitHz * FRACTION_UTILE) / 2;
    const basHz = Math.max(tache.centerHz - tache.spanHz / 2, accord - demiUtile);
    const hautHz = Math.min(tache.centerHz + tache.spanHz / 2, accord + demiUtile);
    const resultat = await this.calculateur.executer("amplitude", {
      octets, accordHz: accord, debitHz: r.debitHz, tailleFft: r.tailleFft, basHz, hautHz, dtMs: r.amplitudeDtMs,
      cle: tache.taskId,
    }, [octets]);
    this.client.envoyer(amplitude(this.nodeId, tDebutMs, resultat.dtMs, tache.centerHz, tache.spanHz,
      resultat.echantillonsDb, resultat.plancherDb, [basHz, hautHz]));
    this.signaler("amplitude", resultat);
  }

  preparerIq(tache) {
    const { debitHz, iqBudgetOctetsS } = this.reglages;
    const facteur = Math.max(Math.floor(debitHz / (tache.spanHz * SURECHANTILLONNAGE_IQ)), 1);
    const decale = facteur >= 2 && debitHz / 4 + tache.spanHz / 2 <= MARGE_DECALAGE * debitHz;
    const accordHz = decale ? tache.centerHz + debitHz / 4 : tache.centerHz;
    return {
      tacheId: tache.taskId, accordHz, facteur, decalageHz: tache.centerHz - accordHz,
      jetons: iqBudgetOctetsS, dernierMs: performance.now(), sequence: 0,
    };
  }

  async diffuserIq(tache) {
    const r = this.reglages;
    if (!this.iqEtat || this.iqEtat.tacheId !== tache.taskId) this.iqEtat = this.preparerIq(tache);
    const etat = this.iqEtat;
    const { octets, tDebutMs } = await this.lire(etat.accordHz, r.iqBlocMs);
    const { cu8, debitSortieHz } = await this.calculateur.executer("iq", {
      octets, tacheId: etat.tacheId, debitHz: r.debitHz, decalageHz: etat.decalageHz, facteur: etat.facteur,
    }, [octets]);
    const maintenant = performance.now();
    etat.jetons = Math.min(etat.jetons + (r.iqBudgetOctetsS * (maintenant - etat.dernierMs)) / 1000,
      Math.max(r.iqBudgetOctetsS, cu8.length));
    etat.dernierMs = maintenant;
    if (etat.jetons < cu8.length) return;
    etat.jetons -= cu8.length;
    this.client.envoyer(iq(this.nodeId, tDebutMs, tache.centerHz, debitSortieHz, cu8, etat.sequence));
    etat.sequence += 1;
    this.signaler("iq", { sequence: etat.sequence, octets: cu8.length });
  }

  signaler(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
