const PLANCHER_LINEAIRE = 1e-20;
const PERCENTILE_PLANCHER = 0.25;
const VITESSE_DESCENTE = 0.5;
const VITESSE_MONTEE = 0.05;
const MARGE_SUR_MEDIANE_DB = 3;
const CANAUX_FERMETURE = 5;
const LARGEUR_SOUS_CRETE_DB = 10;
const AIRE_MIN_RAFALE = 3;
const FRACTION_UTILE = 0.8;
const DUREE_MAX_RAFALE_COURTE_MS = 35;
const DUREE_MIN_RAFALE_MS = 1;
const RAFALES_MIN_SIGNATURE = 3;
const CANAUX_MIN_SAUT = 3;
const LARGEUR_MIN_ELRS_HZ = 300e3;
const FRACTION_LARGEUR_ENTRE_CANAUX = 0.4;
const PAS_FREQ_HZ = 100e3;
const PAS_REGROUPEMENT_SAUT_HZ = 20e6;
const ECART_MAX_PERIODE_MS = 60;
const LORAWAN_CANAUX_HZ = [868.1e6, 868.3e6, 868.5e6];
const TOLERANCE_LORAWAN_HZ = 60e3;

const enDb = (x) => 10 * Math.log10(Math.max(x, PLANCHER_LINEAIRE));

class Fft {
  constructor(taille) {
    this.taille = taille;
    this.niveaux = Math.log2(taille);
    this.cos = new Float64Array(taille / 2);
    this.sin = new Float64Array(taille / 2);
    for (let i = 0; i < taille / 2; i++) {
      this.cos[i] = Math.cos((2 * Math.PI * i) / taille);
      this.sin[i] = Math.sin((2 * Math.PI * i) / taille);
    }
    this.inverse = new Uint32Array(taille);
    for (let i = 0; i < taille; i++) {
      let r = 0;
      for (let b = 0; b < this.niveaux; b++) r = (r << 1) | ((i >>> b) & 1);
      this.inverse[i] = r;
    }
    this.fenetre = new Float64Array(taille);
    let somme = 0;
    for (let i = 0; i < taille; i++) {
      this.fenetre[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (taille - 1));
      somme += this.fenetre[i] ** 2;
    }
    this.normalisation = taille * somme;
    this.re = new Float64Array(taille);
    this.im = new Float64Array(taille);
  }

  puissance(iq, decalage, moyenneI, moyenneQ, sortie) {
    const { taille, re, im, fenetre, inverse } = this;
    for (let i = 0; i < taille; i++) {
      const j = inverse[i];
      const k = 2 * (decalage + i);
      re[j] = (iq[k] - moyenneI) * fenetre[i];
      im[j] = (iq[k + 1] - moyenneQ) * fenetre[i];
    }
    for (let longueur = 2; longueur <= taille; longueur <<= 1) {
      const moitie = longueur >> 1;
      const pas = taille / longueur;
      for (let debut = 0; debut < taille; debut += longueur) {
        for (let k = 0; k < moitie; k++) {
          const c = this.cos[k * pas];
          const s = -this.sin[k * pas];
          const a = debut + k;
          const b = a + moitie;
          const tr = re[b] * c - im[b] * s;
          const ti = re[b] * s + im[b] * c;
          re[b] = re[a] - tr;
          im[b] = im[a] - ti;
          re[a] += tr;
          im[a] += ti;
        }
      }
    }
    const moitieTaille = taille / 2;
    for (let i = 0; i < taille; i++) {
      const source = (i + moitieTaille) % taille;
      sortie[i] = (re[source] ** 2 + im[source] ** 2) / this.normalisation;
    }
    const centre = moitieTaille;
    const remplacement = 0.5 * (sortie[centre - 2] + sortie[centre + 2]);
    for (let i = centre - 1; i <= centre + 1; i++) sortie[i] = remplacement;
  }
}

const etat = {
  ffts: new Map(),
  planchers: new Map(),
  plancherBande: new Map(),
  historique: [],
  dernieresDetections: new Map(),
  grille: null,
  decimateur: null,
};

function fftPour(taille) {
  if (!etat.ffts.has(taille)) etat.ffts.set(taille, new Fft(taille));
  return etat.ffts.get(taille);
}

function decoderCu8(octets) {
  const iq = new Float32Array(octets.length);
  for (let i = 0; i < octets.length; i++) iq[i] = (octets[i] - 127.5) / 127.5;
  return iq;
}

function spectreParTrame(iq, tailleFft) {
  const fft = fftPour(tailleFft);
  const nombreTrames = Math.floor(iq.length / 2 / tailleFft);
  let sommeI = 0;
  let sommeQ = 0;
  for (let i = 0; i < nombreTrames * tailleFft; i++) {
    sommeI += iq[2 * i];
    sommeQ += iq[2 * i + 1];
  }
  const n = Math.max(nombreTrames * tailleFft, 1);
  const trames = [];
  for (let t = 0; t < nombreTrames; t++) {
    const sortie = new Float64Array(tailleFft);
    fft.puissance(iq, t * tailleFft, sommeI / n, sommeQ / n, sortie);
    trames.push(sortie);
  }
  return trames;
}

function quantile(valeurs, q) {
  const tri = Float64Array.from(valeurs).sort();
  return tri[Math.min(Math.floor(q * tri.length), tri.length - 1)];
}

function regrouperCanaux(trames, binsParCanal) {
  const nombreCanaux = Math.floor(trames[0].length / binsParCanal);
  return trames.map((trame) => {
    const canaux = new Float64Array(nombreCanaux);
    for (let c = 0; c < nombreCanaux; c++) {
      let somme = 0;
      for (let b = 0; b < binsParCanal; b++) somme += trame[c * binsParCanal + b];
      canaux[c] = somme;
    }
    return canaux;
  });
}

function mettreAJourPlancher(cle, canaux) {
  const nombre = canaux[0].length;
  const mesure = new Float64Array(nombre);
  for (let c = 0; c < nombre; c++) mesure[c] = quantile(canaux.map((trame) => trame[c]), PERCENTILE_PLANCHER);
  const precedent = etat.planchers.get(cle);
  const nouveau = new Float64Array(nombre);
  for (let c = 0; c < nombre; c++) {
    if (!precedent || precedent.length !== nombre) {
      nouveau[c] = mesure[c];
      continue;
    }
    const vitesse = mesure[c] < precedent[c] ? VITESSE_DESCENTE : VITESSE_MONTEE;
    nouveau[c] = precedent[c] + vitesse * (mesure[c] - precedent[c]);
  }
  const plafond = quantile(nouveau, 0.5) * 10 ** (MARGE_SUR_MEDIANE_DB / 10);
  for (let c = 0; c < nombre; c++) nouveau[c] = Math.min(nouveau[c], plafond);
  etat.planchers.set(cle, nouveau);
  return nouveau;
}

function masqueOccupation(canaux, plancher, seuilDb) {
  const facteur = 10 ** (seuilDb / 10);
  const masque = canaux.map((trame) => trame.map((v, c) => (v > plancher[c] * facteur ? 1 : 0)));
  const demi = Math.floor(CANAUX_FERMETURE / 2);
  return masque.map((ligne) => {
    const dilatee = ligne.map((_, c) => {
      for (let d = -demi; d <= demi; d++) if (ligne[c + d] === 1) return 1;
      return 0;
    });
    return dilatee.map((_, c) => {
      for (let d = -demi; d <= demi; d++) {
        const v = dilatee[c + d];
        if (v === 0) return 0;
      }
      return 1;
    });
  });
}

function composantes(masque) {
  const lignes = masque.length;
  const colonnes = lignes ? masque[0].length : 0;
  const etiquettes = masque.map((ligne) => new Int32Array(ligne.length));
  const zones = [];
  for (let t = 0; t < lignes; t++) {
    for (let c = 0; c < colonnes; c++) {
      if (!masque[t][c] || etiquettes[t][c]) continue;
      const zone = { cellules: [], tMin: t, tMax: t, cMin: c, cMax: c };
      const pile = [[t, c]];
      etiquettes[t][c] = zones.length + 1;
      while (pile.length) {
        const [ti, ci] = pile.pop();
        zone.cellules.push([ti, ci]);
        zone.tMin = Math.min(zone.tMin, ti);
        zone.tMax = Math.max(zone.tMax, ti);
        zone.cMin = Math.min(zone.cMin, ci);
        zone.cMax = Math.max(zone.cMax, ci);
        for (const [dt, dc] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const tn = ti + dt;
          const cn = ci + dc;
          if (tn < 0 || tn >= lignes || cn < 0 || cn >= colonnes) continue;
          if (!masque[tn][cn] || etiquettes[tn][cn]) continue;
          etiquettes[tn][cn] = zones.length + 1;
          pile.push([tn, cn]);
        }
      }
      zones.push(zone);
    }
  }
  return zones;
}

function extraireRafales(canaux, plancher, seuilDb, frequencesCanaux, canalHz, dureeTrameMs, tDebutMs) {
  const derniere = canaux.length - 1;
  return composantes(masqueOccupation(canaux, plancher, seuilDb))
    .filter((zone) => zone.cellules.length >= AIRE_MIN_RAFALE)
    .map((zone) => {
      const largeurCanaux = zone.cMax - zone.cMin + 1;
      const parTrame = new Float64Array(zone.tMax - zone.tMin + 1);
      const profil = new Float64Array(largeurCanaux);
      for (const [t, c] of zone.cellules) {
        parTrame[t - zone.tMin] += canaux[t][c];
        profil[c - zone.cMin] += canaux[t][c] / parTrame.length;
      }
      let plancherZone = 0;
      for (let c = zone.cMin; c <= zone.cMax; c++) plancherZone += plancher[c];
      const crete = Math.max(...parTrame);
      const maxProfil = Math.max(...profil);
      let poids = 0;
      let centre = 0;
      let occupes = 0;
      profil.forEach((p, i) => {
        if (p < maxProfil * 10 ** (-LARGEUR_SOUS_CRETE_DB / 10)) return;
        occupes += 1;
        poids += p;
        centre += p * frequencesCanaux[zone.cMin + i];
      });
      return {
        tMs: tDebutMs + zone.tMin * dureeTrameMs,
        dureeMs: parTrame.length * dureeTrameMs,
        freqHz: centre / poids,
        largeurHz: occupes * canalHz,
        puissanceDb: enDb(crete),
        snrDb: enDb(crete) - enDb(plancherZone),
        tronquee: zone.tMin === 0 || zone.tMax === derniere,
      };
    });
}

const mediane = (valeurs) => {
  const tri = [...valeurs].sort((a, b) => a - b);
  return tri.length ? tri[Math.floor(tri.length / 2)] : null;
};

function canauxDistincts(rafales, largeurHz) {
  const ecartMin = Math.max(largeurHz * FRACTION_LARGEUR_ENTRE_CANAUX, PAS_FREQ_HZ);
  const frequences = rafales.map((r) => r.freqHz).sort((a, b) => a - b);
  let nombre = frequences.length ? 1 : 0;
  for (let i = 1; i < frequences.length; i++) if (frequences[i] - frequences[i - 1] > ecartMin) nombre += 1;
  return nombre;
}

function estimerPeriode(rafales) {
  const instants = rafales.map((r) => r.tMs).sort((a, b) => a - b);
  const ecarts = [];
  for (let i = 1; i < instants.length; i++) {
    const ecart = instants[i] - instants[i - 1];
    if (ecart > 0.5 && ecart <= ECART_MAX_PERIODE_MS) ecarts.push(ecart);
  }
  return mediane(ecarts);
}

function candidatSaut(groupe) {
  if (groupe.length < RAFALES_MIN_SIGNATURE) return null;
  const largeur = mediane(groupe.map((r) => r.largeurHz));
  const canaux = canauxDistincts(groupe, largeur);
  if (canaux < CANAUX_MIN_SAUT) return null;
  const bas = Math.min(...groupe.map((r) => r.freqHz - r.largeurHz / 2));
  const haut = Math.max(...groupe.map((r) => r.freqHz + r.largeurHz / 2));
  const estLarge = largeur >= LARGEUR_MIN_ELRS_HZ;
  return {
    signature: estLarge ? "elrs" : "crossfire",
    indice: estLarge ? "saut-large" : "saut-etroit",
    confiance: Math.round(((estLarge ? 0.55 : 0.35) + 0.3 * Math.min(canaux / 8, 1)) * 100) / 100,
    freqHz: (bas + haut) / 2,
    largeurHz: haut - bas,
    rssiDb: Math.max(...groupe.map((r) => r.puissanceDb)),
    snrDb: Math.max(...groupe.map((r) => r.snrDb)),
    saut: true,
    canaux,
    dureeRafaleMs: mediane(groupe.map((r) => r.dureeMs)),
    periodeMs: estimerPeriode(groupe),
    nombre: groupe.length,
  };
}

function candidatFixe(groupe) {
  const freq = mediane(groupe.map((r) => r.freqHz));
  const largeur = mediane(groupe.map((r) => r.largeurHz));
  const porteuse = groupe.every((r) => r.tronquee) && largeur <= 50e3;
  const lorawan = largeur <= 250e3 && LORAWAN_CANAUX_HZ.some((c) => Math.abs(freq - c) <= TOLERANCE_LORAWAN_HZ);
  const indice = porteuse ? "porteuse" : lorawan ? "lorawan" : "fixe";
  return {
    signature: "unknown",
    indice,
    confiance: indice === "lorawan" ? 0.5 : 0.3,
    freqHz: freq,
    largeurHz: largeur,
    rssiDb: Math.max(...groupe.map((r) => r.puissanceDb)),
    snrDb: Math.max(...groupe.map((r) => r.snrDb)),
    saut: false,
    canaux: 1,
    dureeRafaleMs: mediane(groupe.map((r) => r.dureeMs)),
    periodeMs: null,
    nombre: groupe.length,
  };
}

function grouper(rafales, cle) {
  const groupes = new Map();
  for (const r of rafales) {
    const k = cle(r);
    if (!groupes.has(k)) groupes.set(k, []);
    groupes.get(k).push(r);
  }
  return [...groupes.values()];
}

function classer(rafales) {
  const utiles = rafales.filter((r) => r.dureeMs >= DUREE_MIN_RAFALE_MS || r.tronquee);
  const courtes = utiles.filter((r) => r.dureeMs <= DUREE_MAX_RAFALE_COURTE_MS && !r.tronquee);
  const longues = utiles.filter((r) => r.dureeMs > DUREE_MAX_RAFALE_COURTE_MS);
  const sauts = grouper(courtes, (r) => Math.round(Math.log2(Math.max(r.largeurHz, 1) / 25e3)))
    .map(candidatSaut)
    .filter(Boolean);
  const fixes = grouper(longues, (r) => Math.round(r.freqHz / PAS_FREQ_HZ)).map(candidatFixe);
  return [...sauts, ...fixes];
}

function debutBalayage({ centreHz, largeurHz, binHz }) {
  const taille = Math.max(Math.floor(largeurHz / binHz), 1);
  etat.grille = {
    debutHz: centreHz - largeurHz / 2,
    binHz,
    somme: new Float64Array(taille),
    compte: new Float64Array(taille),
    maxi: new Float64Array(taille),
  };
}

function traiterPalier({ octets, accordHz, debitHz, tDebutMs, tailleFft, canalHz, seuilDb, tache, fenetreMs }) {
  const iq = decoderCu8(new Uint8Array(octets));
  const trames = spectreParTrame(iq, tailleFft);
  if (!trames.length) return;
  const binHz = debitHz / tailleFft;
  const demiUtile = (debitHz * FRACTION_UTILE) / 2;
  const frequences = Float64Array.from({ length: tailleFft }, (_, i) => accordHz + (i - tailleFft / 2) * binHz);
  cumulerGrille(trames, frequences, accordHz, demiUtile);
  const binsParCanal = Math.max(Math.round(canalHz / binHz), 1);
  const canaux = regrouperCanaux(trames, binsParCanal);
  const frequencesCanaux = Float64Array.from({ length: canaux[0].length },
    (_, c) => frequences[c * binsParCanal] + ((binsParCanal - 1) * binHz) / 2);
  const plancher = mettreAJourPlancher(accordHz, canaux);
  const dureeTrameMs = (tailleFft / debitHz) * 1000;
  const bas = tache.centreHz - tache.largeurHz / 2;
  const haut = tache.centreHz + tache.largeurHz / 2;
  const rafales = extraireRafales(canaux, plancher, seuilDb, frequencesCanaux, binsParCanal * binHz, dureeTrameMs, tDebutMs)
    .filter((r) => Math.abs(r.freqHz - accordHz) <= demiUtile && r.freqHz >= bas && r.freqHz <= haut);
  const finMs = tDebutMs + trames.length * dureeTrameMs;
  etat.historique.push(...rafales);
  etat.historique = etat.historique.filter((r) => r.tMs >= finMs - fenetreMs);
  etat.finFluxMs = finMs;
}

function cumulerGrille(trames, frequences, accordHz, demiUtile) {
  const grille = etat.grille;
  if (!grille) return;
  for (let i = 0; i < frequences.length; i++) {
    const index = Math.floor((frequences[i] - grille.debutHz) / grille.binHz);
    if (index < 0 || index >= grille.somme.length || Math.abs(frequences[i] - accordHz) > demiUtile) continue;
    let somme = 0;
    let maxi = 0;
    for (const trame of trames) {
      somme += trame[i];
      if (trame[i] > maxi) maxi = trame[i];
    }
    grille.somme[index] += somme / trames.length;
    grille.compte[index] += 1;
    grille.maxi[index] = Math.max(grille.maxi[index], maxi);
  }
}

function finBalayage({ points, detectionsParS }) {
  const grille = etat.grille;
  const couverts = [];
  for (let i = 0; i < grille.somme.length; i++) if (grille.compte[i]) couverts.push(grille.somme[i] / grille.compte[i]);
  const plancher = couverts.length ? mediane(couverts) : 1e-12;
  const groupe = Math.max(Math.floor(grille.somme.length / points), 1);
  const nombre = Math.floor(grille.somme.length / groupe);
  const moyenneDb = new Float32Array(nombre);
  const maxiDb = new Float32Array(nombre);
  for (let p = 0; p < nombre; p++) {
    let somme = 0;
    let maxi = 0;
    for (let k = 0; k < groupe; k++) {
      const i = p * groupe + k;
      somme += grille.compte[i] ? grille.somme[i] / grille.compte[i] : plancher;
      maxi = Math.max(maxi, grille.compte[i] ? grille.maxi[i] : plancher);
    }
    moyenneDb[p] = enDb(somme / groupe);
    maxiDb[p] = enDb(maxi);
  }
  const maintenant = etat.finFluxMs ?? 0;
  const detections = classer(etat.historique).filter((candidat) => {
    const pas = candidat.saut ? PAS_REGROUPEMENT_SAUT_HZ : PAS_FREQ_HZ;
    const cle = `${candidat.indice}:${Math.round(candidat.freqHz / pas)}`;
    if (maintenant - (etat.dernieresDetections.get(cle) ?? -Infinity) < 1000 / detectionsParS) return false;
    etat.dernieresDetections.set(cle, maintenant);
    return true;
  });
  return { moyenneDb, maxiDb, plancherDb: enDb(plancher), binHz: grille.binHz, detections };
}

function mesurerAmplitude({ octets, accordHz, debitHz, tailleFft, basHz, hautHz, dtMs, cle }) {
  const trames = spectreParTrame(decoderCu8(new Uint8Array(octets)), tailleFft);
  const binHz = debitHz / tailleFft;
  const parTrame = trames.map((trame) => {
    let somme = 0;
    for (let i = 0; i < trame.length; i++) {
      const f = accordHz + (i - tailleFft / 2) * binHz;
      if (f >= basHz && f <= hautHz) somme += trame[i];
    }
    return Math.max(somme, PLANCHER_LINEAIRE);
  });
  const dureeTrameMs = (tailleFft / debitHz) * 1000;
  const parPas = Math.max(Math.round(dtMs / dureeTrameMs), 1);
  const echantillonsDb = [];
  for (let debut = 0; debut + parPas <= parTrame.length; debut += parPas) {
    echantillonsDb.push(enDb(Math.max(...parTrame.slice(debut, debut + parPas))));
  }
  const mesure = enDb(quantile(parTrame, PERCENTILE_PLANCHER));
  const precedent = etat.plancherBande.get(cle) ?? mesure;
  const plancherDb = Math.min(mesure, precedent + 0.1 * (mesure - precedent));
  etat.plancherBande.set(cle, plancherDb);
  return { echantillonsDb, dtMs: parPas * dureeTrameMs, plancherDb };
}

class Decimateur {
  constructor(debitHz, decalageHz, facteur) {
    this.facteur = facteur;
    this.debitSortieHz = debitHz / facteur;
    this.pasPhase = (-2 * Math.PI * decalageHz) / debitHz;
    this.phase = 0;
    const taps = 8 * facteur + 1;
    const coupure = 0.8 / facteur / 2;
    this.filtre = Float64Array.from({ length: taps }, (_, n) => {
      const m = n - (taps - 1) / 2;
      const sinc = m === 0 ? 2 * coupure : Math.sin(2 * Math.PI * coupure * m) / (Math.PI * m);
      return sinc * (0.54 - 0.46 * Math.cos((2 * Math.PI * n) / (taps - 1)));
    });
    const gain = this.filtre.reduce((a, b) => a + b, 0);
    this.filtre = this.filtre.map((v) => v / gain);
    this.historiqueI = new Float64Array(taps);
    this.historiqueQ = new Float64Array(taps);
    this.position = 0;
    this.compteur = 0;
  }

  traiter(iq) {
    const nombre = iq.length / 2;
    const sortie = new Uint8Array(2 * Math.ceil(nombre / this.facteur) + 2);
    let ecrits = 0;
    const taps = this.filtre.length;
    for (let n = 0; n < nombre; n++) {
      const c = Math.cos(this.phase);
      const s = Math.sin(this.phase);
      this.phase = (this.phase + this.pasPhase) % (2 * Math.PI);
      const i = iq[2 * n];
      const q = iq[2 * n + 1];
      this.historiqueI[this.position] = i * c - q * s;
      this.historiqueQ[this.position] = i * s + q * c;
      this.position = (this.position + 1) % taps;
      this.compteur = (this.compteur + 1) % this.facteur;
      if (this.compteur !== 0) continue;
      let accI = 0;
      let accQ = 0;
      for (let k = 0; k < taps; k++) {
        const index = (this.position - 1 - k + taps) % taps;
        accI += this.filtre[k] * this.historiqueI[index];
        accQ += this.filtre[k] * this.historiqueQ[index];
      }
      sortie[ecrits++] = Math.max(0, Math.min(255, Math.round(accI * 127.5 + 127.5)));
      sortie[ecrits++] = Math.max(0, Math.min(255, Math.round(accQ * 127.5 + 127.5)));
    }
    return sortie.slice(0, ecrits);
  }
}

function decimerIq({ octets, tacheId, debitHz, decalageHz, facteur }) {
  if (!etat.decimateur || etat.decimateur.tacheId !== tacheId) {
    etat.decimateur = new Decimateur(debitHz, decalageHz, facteur);
    etat.decimateur.tacheId = tacheId;
  }
  const cu8 = etat.decimateur.traiter(decoderCu8(new Uint8Array(octets)));
  return { cu8, debitSortieHz: etat.decimateur.debitSortieHz };
}

const TRAITEMENTS = {
  debutBalayage,
  palier: traiterPalier,
  finBalayage,
  amplitude: mesurerAmplitude,
  iq: decimerIq,
};

self.onmessage = ({ data }) => {
  const { id, operation, parametres } = data;
  try {
    const resultat = TRAITEMENTS[operation](parametres);
    const transferts = resultat?.cu8 ? [resultat.cu8.buffer] : [];
    self.postMessage({ id, resultat }, transferts);
  } catch (erreur) {
    self.postMessage({ id, erreur: String(erreur?.stack ?? erreur) });
  }
};
