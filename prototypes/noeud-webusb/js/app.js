import { Client } from "./client.js";
import { Moteur, REGLAGES_PAR_DEFAUT } from "./moteur.js";
import { ouvrirRtlUsb, ouvrirSimule } from "./sources.js";

const CLE_STOCKAGE = "noeud-webusb";
const DETECTIONS_AFFICHEES = 8;
const LIGNES_JOURNAL = 40;
const ECHELLE_DB = { bas: -90, haut: -20 };

const $ = (selecteur) => document.querySelector(selecteur);

function lireStockage() {
  try {
    return JSON.parse(localStorage.getItem(CLE_STOCKAGE) ?? "{}");
  } catch {
    return {};
  }
}

function ecrireStockage(valeurs) {
  try {
    localStorage.setItem(CLE_STOCKAGE, JSON.stringify(valeurs));
  } catch {
    return;
  }
}

function identifiantAleatoire() {
  const octets = crypto.getRandomValues(new Uint8Array(2));
  return `n-${[...octets].map((o) => o.toString(16).padStart(2, "0")).join("")}`;
}

function urlServeurParDefaut() {
  const schema = location.protocol === "https:" ? "wss" : "ws";
  return `${schema}://${location.hostname || "127.0.0.1"}:8765/ws`;
}

function remplirFormulaire() {
  const parametres = new URLSearchParams(location.search);
  const memoire = lireStockage();
  const valeur = (cle, defaut) => parametres.get(cle) ?? memoire[cle] ?? defaut;
  $("#serveur").value = valeur("serveur", urlServeurParDefaut());
  $("#nom").value = valeur("nom", "Alpha");
  $("#noeud").value = valeur("noeud", identifiantAleatoire());
  $("#apparie").value = valeur("apparie", "");
  $("#gain").value = valeur("gain", REGLAGES_PAR_DEFAUT.gainDb);
  $("#ppm").value = valeur("ppm", REGLAGES_PAR_DEFAUT.ppm);
  return parametres;
}

function lireFormulaire() {
  const valeurs = {
    serveur: $("#serveur").value.trim(),
    nom: $("#nom").value.trim() || "Noeud",
    noeud: $("#noeud").value.trim() || identifiantAleatoire(),
    apparie: $("#apparie").value.trim(),
    gain: Number($("#gain").value),
    ppm: Math.round(Number($("#ppm").value) || 0),
  };
  ecrireStockage(valeurs);
  return valeurs;
}

function journaliser(texte) {
  const ligne = document.createElement("li");
  ligne.textContent = `${new Date().toLocaleTimeString("fr-FR")}  ${texte}`;
  const liste = $("#journal");
  liste.prepend(ligne);
  while (liste.children.length > LIGNES_JOURNAL) liste.lastChild.remove();
}

function couleur(nom) {
  return getComputedStyle(document.documentElement).getPropertyValue(nom).trim();
}

function tracerSpectre({ moyenneDb, maxiDb, plancherDb, centreHz, largeurHz }) {
  const toile = $("#spectre");
  const ratio = window.devicePixelRatio || 1;
  const largeur = toile.clientWidth;
  const hauteur = toile.clientHeight;
  toile.width = largeur * ratio;
  toile.height = hauteur * ratio;
  const ctx = toile.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.clearRect(0, 0, largeur, hauteur);
  const y = (db) => hauteur - ((db - ECHELLE_DB.bas) / (ECHELLE_DB.haut - ECHELLE_DB.bas)) * hauteur;
  ctx.strokeStyle = couleur("--trait");
  ctx.lineWidth = 1;
  ctx.font = '11px "B612 Mono", monospace';
  ctx.fillStyle = couleur("--encre-2");
  for (let db = ECHELLE_DB.bas; db <= ECHELLE_DB.haut; db += 10) {
    ctx.beginPath();
    ctx.moveTo(0, y(db));
    ctx.lineTo(largeur, y(db));
    ctx.stroke();
    ctx.fillText(`${db}`, 4, y(db) - 3);
  }
  const tracer = (valeurs, style, epaisseur) => {
    ctx.strokeStyle = style;
    ctx.lineWidth = epaisseur;
    ctx.beginPath();
    valeurs.forEach((v, i) => {
      const x = (i / (valeurs.length - 1)) * largeur;
      if (i === 0) ctx.moveTo(x, y(v));
      else ctx.lineTo(x, y(v));
    });
    ctx.stroke();
  };
  tracer(maxiDb, couleur("--courbe"), 1);
  tracer(moyenneDb, couleur("--encre"), 1.5);
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = couleur("--hydro");
  ctx.beginPath();
  ctx.moveTo(0, y(plancherDb));
  ctx.lineTo(largeur, y(plancherDb));
  ctx.stroke();
  ctx.setLineDash([]);
  $("#axe-bas").textContent = `${((centreHz - largeurHz / 2) / 1e6).toFixed(3)} MHz`;
  $("#axe-haut").textContent = `${((centreHz + largeurHz / 2) / 1e6).toFixed(3)} MHz`;
  $("#plancher").textContent = `${plancherDb.toFixed(1)} dBFS`;
}

function afficherDetection(candidat) {
  const ligne = document.createElement("li");
  ligne.innerHTML = `<b></b><span></span>`;
  ligne.querySelector("b").textContent = `${candidat.signature} · ${candidat.indice}`;
  ligne.querySelector("span").textContent =
    `${(candidat.freqHz / 1e6).toFixed(3)} MHz · ${(candidat.largeurHz / 1e3).toFixed(0)} kHz · ` +
    `SNR ${candidat.snrDb.toFixed(0)} dB · ${candidat.canaux} canaux · ${candidat.dureeRafaleMs.toFixed(1)} ms`;
  const liste = $("#detections");
  liste.prepend(ligne);
  while (liste.children.length > DETECTIONS_AFFICHEES) liste.lastChild.remove();
}

function afficherEtat(texte, connecte) {
  $("#etat").textContent = texte;
  $("#etat").dataset.connecte = connecte ? "oui" : "non";
}

let session = null;

async function demarrer(typeSource) {
  if (session) return;
  const valeurs = lireFormulaire();
  let source;
  try {
    source = typeSource === "usb" ? await ouvrirRtlUsb() : ouvrirSimule();
  } catch (erreur) {
    journaliser(`RTL-SDR indisponible : ${erreur.message}`);
    return;
  }
  const reglages = { gainDb: valeurs.gain, ppm: valeurs.ppm };
  const client = new Client({
    url: valeurs.serveur,
    identite: () => ({
      nodeId: valeurs.noeud, nom: valeurs.nom, apparie: valeurs.apparie || null,
      caps: {
        sdr: source.nom, fMinHz: 24e6, fMaxHz: 1766e6, maxRateHz: REGLAGES_PAR_DEFAUT.debitHz, iq: true,
        calDbm: null, gainDb: valeurs.gain, ppm: valeurs.ppm,
      },
    }),
  });
  const moteur = new Moteur({ appareil: source.appareil, client, nodeId: valeurs.noeud, reglages });
  session = { client, moteur, source };
  client.addEventListener("etat", ({ detail }) => afficherEtat(detail.texte, detail.connecte));
  client.addEventListener("journal", ({ detail }) => journaliser(detail));
  client.addEventListener("tache", ({ detail }) => moteur.definirTache(detail));
  client.addEventListener("horloge", ({ detail }) => {
    $("#horloge").textContent = `${detail.decalageMs.toFixed(0)} ms (RTT ${detail.allerRetourMs?.toFixed(0)} ms)`;
  });
  moteur.addEventListener("spectre", ({ detail }) => tracerSpectre(detail));
  moteur.addEventListener("detection", ({ detail }) => afficherDetection(detail));
  moteur.addEventListener("tache", ({ detail }) => {
    $("#mode").textContent = detail.mode;
    journaliser(`tâche ${detail.taskId} : ${detail.mode} ${(detail.centerHz / 1e6).toFixed(3)} MHz`);
  });
  moteur.addEventListener("erreur", ({ detail }) => {
    journaliser(`arrêt du récepteur : ${detail.message}`);
    arreter();
  });
  $("#source-nom").textContent = source.nom;
  document.body.dataset.actif = "oui";
  journaliser(`récepteur ${source.nom} prêt, nœud ${valeurs.noeud}`);
  await moteur.preparer();
  session.verrouEcran = await demanderEcranAllume();
  client.demarrer();
  moteur.tourner();
  session.minuteur = setInterval(() => {
    const envoyes = Object.entries(client.envoyes).map(([k, v]) => `${k} ${v}`).join(" · ") || "rien";
    $("#envoyes").textContent = `${envoyes} · perdus ${client.perdus}`;
  }, 1000);
}

async function demanderEcranAllume() {
  try {
    return await navigator.wakeLock?.request("screen");
  } catch {
    journaliser("écran : verrouillage d'activité refusé, garder l'écran allumé à la main");
    return null;
  }
}

async function arreter() {
  if (!session) return;
  const { client, moteur, source, minuteur, verrouEcran } = session;
  session = null;
  clearInterval(minuteur);
  verrouEcran?.release().catch(() => {});
  moteur.arreter();
  client.arreter();
  await source.appareil.close().catch(() => {});
  document.body.dataset.actif = "non";
  afficherEtat("arrêté", false);
}

function initialiser() {
  const parametres = remplirFormulaire();
  const webusbDisponible = "usb" in navigator;
  $("#usb-absent").hidden = webusbDisponible;
  $("#bouton-usb").disabled = !webusbDisponible;
  $("#bouton-usb").addEventListener("click", () => demarrer("usb"));
  $("#bouton-simule").addEventListener("click", () => demarrer("simule"));
  $("#bouton-arret").addEventListener("click", arreter);
  if (parametres.get("auto") === "simule") demarrer("simule");
}

initialiser();
