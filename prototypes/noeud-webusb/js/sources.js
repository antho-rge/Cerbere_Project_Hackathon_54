import { RTL2832U_Provider } from "../vendor/webrtlsdr-3.0.7.js";

const ELRS_PREMIER_CANAL_HZ = 863.275e6;
const ELRS_DERNIER_CANAL_HZ = 869.575e6;
const ELRS_CANAUX = 13;
const ELRS_PERIODE_S = 0.01;
const ELRS_RAFALE_S = 0.00877;
const ELRS_PAQUETS_PAR_SAUT = 4;
const LORA_LARGEUR_HZ = 500e3;
const LORA_SF = 7;
const LORAWAN_CANAUX_HZ = [868.1e6, 868.3e6, 868.5e6];
const BRUIT_DB = -45;
const PUISSANCE_ELRS_DB = -30;
const PERIODE_EVANOUISSEMENT_S = 20;
const EVANOUISSEMENT_DB = 6;

export async function ouvrirRtlUsb() {
  const appareil = await new RTL2832U_Provider().get();
  return { appareil, nom: "rtlsdr-webusb" };
}

function generateurPseudoAleatoire(graine) {
  let x = graine >>> 0 || 1;
  return () => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return (x >>> 0) / 4294967296;
  };
}

function melanger(tableau, aleatoire) {
  const copie = [...tableau];
  for (let i = copie.length - 1; i > 0; i--) {
    const j = Math.floor(aleatoire() * (i + 1));
    [copie[i], copie[j]] = [copie[j], copie[i]];
  }
  return copie;
}

function construireMonde(graine) {
  const aleatoire = generateurPseudoAleatoire(graine);
  const canaux = Array.from({ length: ELRS_CANAUX },
    (_, i) => ELRS_PREMIER_CANAL_HZ + (i * (ELRS_DERNIER_CANAL_HZ - ELRS_PREMIER_CANAL_HZ)) / (ELRS_CANAUX - 1));
  const sequence = Array.from({ length: 16 }, () => melanger([...canaux.keys()], aleatoire)).flat();
  const lorawan = [];
  let instant = 2;
  while (instant < 3600) {
    const duree = 0.06 + aleatoire() * 0.34;
    lorawan.push({
      debutS: instant,
      dureeS: duree,
      freqHz: LORAWAN_CANAUX_HZ[Math.floor(aleatoire() * 3)],
      largeurHz: 125e3,
      puissanceDb: -45 + aleatoire() * 15,
      sf: 9,
    });
    instant += duree + -Math.log(1 - aleatoire()) * 4;
  }
  return { canaux, sequence, lorawan, aleatoire };
}

function rafalesElrs(monde, debutS, finS) {
  const rafales = [];
  const premier = Math.max(Math.floor((debutS - ELRS_RAFALE_S) / ELRS_PERIODE_S), 0);
  const dernier = Math.ceil(finS / ELRS_PERIODE_S);
  for (let numero = premier; numero <= dernier; numero++) {
    const depart = numero * ELRS_PERIODE_S;
    if (depart + ELRS_RAFALE_S <= debutS || depart >= finS) continue;
    const canal = monde.sequence[Math.floor(numero / ELRS_PAQUETS_PAR_SAUT) % monde.sequence.length];
    const evanouissement = EVANOUISSEMENT_DB * Math.sin((2 * Math.PI * depart) / PERIODE_EVANOUISSEMENT_S);
    rafales.push({
      debutS: depart,
      dureeS: ELRS_RAFALE_S,
      freqHz: monde.canaux[canal],
      largeurHz: LORA_LARGEUR_HZ,
      puissanceDb: PUISSANCE_ELRS_DB + evanouissement,
      sf: LORA_SF,
    });
  }
  return rafales;
}

class AppareilSimule {
  constructor(graine) {
    this.monde = construireMonde(graine);
    this.debitHz = 2.4e6;
    this.centreHz = 866.5e6;
    this.gain = null;
    this.ppm = 0;
    this.lus = 0;
    this.depart = performance.now();
  }

  async setSampleRate(debit) {
    this.debitHz = debit;
    return debit;
  }

  async setFrequencyCorrection(ppm) {
    this.ppm = ppm;
  }

  getFrequencyCorrection() {
    return this.ppm;
  }

  async setGain(gain) {
    this.gain = gain;
  }

  getGain() {
    return this.gain;
  }

  async setCenterFrequency(frequence) {
    this.centreHz = frequence;
    return frequence;
  }

  async setDirectSamplingMethod() {}

  getDirectSamplingMethod() {
    return 0;
  }

  async enableBiasTee() {}

  isBiasTeeEnabled() {
    return false;
  }

  async resetBuffer() {
    this.lus = 0;
    this.depart = performance.now();
  }

  async readSamples(nombre) {
    const debutS = this.lus / this.debitHz;
    const iq = this.genererBloc(debutS, nombre);
    this.lus += nombre;
    const avanceMs = (this.lus / this.debitHz) * 1000 - (performance.now() - this.depart);
    if (avanceMs > 0) await new Promise((resoudre) => setTimeout(resoudre, avanceMs));
    return { frequency: this.centreHz, directSampling: false, data: iq.buffer };
  }

  async close() {}

  genererBloc(debutS, nombre) {
    const re = new Float32Array(nombre);
    const im = new Float32Array(nombre);
    const ecartType = Math.sqrt(10 ** (BRUIT_DB / 10) / 2);
    const aleatoire = this.monde.aleatoire;
    for (let n = 0; n < nombre; n += 2) {
      const u = Math.max(aleatoire(), 1e-12);
      const v = aleatoire();
      const rayon = ecartType * Math.sqrt(-2 * Math.log(u));
      re[n] = rayon * Math.cos(2 * Math.PI * v);
      im[n] = rayon * Math.sin(2 * Math.PI * v);
      if (n + 1 < nombre) {
        const u2 = Math.max(aleatoire(), 1e-12);
        const v2 = aleatoire();
        const rayon2 = ecartType * Math.sqrt(-2 * Math.log(u2));
        re[n + 1] = rayon2 * Math.cos(2 * Math.PI * v2);
        im[n + 1] = rayon2 * Math.sin(2 * Math.PI * v2);
      }
    }
    const finS = debutS + nombre / this.debitHz;
    const actives = [
      ...rafalesElrs(this.monde, debutS, finS),
      ...this.monde.lorawan.filter((r) => r.debutS < finS && r.debutS + r.dureeS > debutS),
    ];
    for (const rafale of actives) this.ajouterChirp(re, im, rafale, debutS);
    const octets = new Uint8Array(2 * nombre);
    for (let n = 0; n < nombre; n++) {
      octets[2 * n] = Math.max(0, Math.min(255, Math.round(re[n] * 127.5 + 127.5)));
      octets[2 * n + 1] = Math.max(0, Math.min(255, Math.round(im[n] * 127.5 + 127.5)));
    }
    return octets;
  }

  ajouterChirp(re, im, rafale, debutS) {
    const ecartHz = rafale.freqHz - this.centreHz;
    if (Math.abs(ecartHz) + rafale.largeurHz / 2 > this.debitHz / 2) return;
    const premier = Math.max(Math.ceil((rafale.debutS - debutS) * this.debitHz), 0);
    const dernier = Math.min(Math.floor((rafale.debutS + rafale.dureeS - debutS) * this.debitHz), re.length);
    const amplitude = Math.sqrt(10 ** (rafale.puissanceDb / 10));
    const dureeSymbole = 2 ** rafale.sf / rafale.largeurHz;
    const pente = rafale.largeurHz / dureeSymbole;
    for (let n = premier; n < dernier; n++) {
      const t = debutS + n / this.debitHz;
      const tau = (t - rafale.debutS) % dureeSymbole;
      const phase = 2 * Math.PI * (ecartHz * t - (rafale.largeurHz / 2) * tau + (pente * tau * tau) / 2);
      re[n] += amplitude * Math.cos(phase);
      im[n] += amplitude * Math.sin(phase);
    }
  }
}

export function ouvrirSimule(graine = Date.now()) {
  return { appareil: new AppareilSimule(graine), nom: "simule" };
}
