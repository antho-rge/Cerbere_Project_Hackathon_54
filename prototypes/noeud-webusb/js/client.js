import { decoder, hello, horloge, ping } from "./protocole.js";

const PINGS_INITIAUX = 5;
const INTERVALLE_PING_INITIAL_MS = 200;
const INTERVALLE_PING_MS = 10000;
const ATTENTE_MIN_MS = 1000;
const ATTENTE_MAX_MS = 10000;
const TAMPON_MAX_OCTETS = 2_000_000;
const TYPES_SACRIFIABLES = new Set(["spectrum", "amplitude", "iq"]);
const MESURES_GARDEES = 8;

export class Horloge {
  constructor() {
    this.mesures = [];
  }

  enregistrer(t0, t1, t2, t3) {
    const mesure = { allerRetourMs: t3 - t0 - (t2 - t1), decalageMs: (t1 - t0 + (t2 - t3)) / 2 };
    this.mesures = [...this.mesures, mesure].slice(-MESURES_GARDEES);
    return mesure;
  }

  get decalageMs() {
    if (!this.mesures.length) return 0;
    return this.mesures.reduce((a, b) => (b.allerRetourMs < a.allerRetourMs ? b : a)).decalageMs;
  }

  get allerRetourMs() {
    return this.mesures.length ? Math.min(...this.mesures.map((m) => m.allerRetourMs)) : null;
  }

  maintenantMs() {
    return Math.round(Date.now() + this.decalageMs);
  }
}

export class Client extends EventTarget {
  constructor({ url, identite }) {
    super();
    this.url = url;
    this.identite = identite;
    this.horloge = new Horloge();
    this.prise = null;
    this.actif = false;
    this.attenteMs = ATTENTE_MIN_MS;
    this.perdus = 0;
    this.envoyes = {};
  }

  demarrer() {
    this.actif = true;
    this.connecter();
  }

  arreter() {
    this.actif = false;
    clearInterval(this.minuteurPing);
    this.prise?.close();
  }

  get estConnecte() {
    return this.prise?.readyState === WebSocket.OPEN;
  }

  connecter() {
    if (!this.actif) return;
    this.signaler("etat", { connecte: false, texte: `connexion à ${this.url}` });
    const prise = new WebSocket(this.url);
    this.prise = prise;
    prise.onopen = () => {
      this.attenteMs = ATTENTE_MIN_MS;
      prise.send(JSON.stringify(hello(this.identite())));
      this.demarrerPings(prise);
      this.signaler("etat", { connecte: true, texte: "connecté" });
    };
    prise.onmessage = ({ data }) => this.recevoir(data);
    prise.onclose = () => {
      clearInterval(this.minuteurPing);
      if (!this.actif) return;
      this.signaler("etat", { connecte: false, texte: `perdu, nouvel essai dans ${this.attenteMs / 1000} s` });
      setTimeout(() => this.connecter(), this.attenteMs);
      this.attenteMs = Math.min(this.attenteMs * 2, ATTENTE_MAX_MS);
    };
  }

  demarrerPings(prise) {
    let restants = PINGS_INITIAUX;
    const envoyerPing = () => prise.readyState === WebSocket.OPEN && prise.send(JSON.stringify(ping(Date.now())));
    const rafale = setInterval(() => {
      envoyerPing();
      restants -= 1;
      if (restants <= 0) clearInterval(rafale);
    }, INTERVALLE_PING_INITIAL_MS);
    this.minuteurPing = setInterval(envoyerPing, INTERVALLE_PING_MS);
  }

  recevoir(texte) {
    let message;
    try {
      message = decoder(texte);
    } catch (erreur) {
      this.signaler("journal", `message serveur ignoré : ${erreur.message}`);
      return;
    }
    if (message.type === "pong") {
      this.horloge.enregistrer(message.t0, message.t1, message.t2, Date.now());
      this.envoyer(horloge(this.identite().nodeId, this.horloge.decalageMs, this.horloge.allerRetourMs));
      this.signaler("horloge", this.horloge);
    } else if (message.type === "task") {
      this.signaler("tache", message);
    }
  }

  envoyer(message) {
    if (!this.estConnecte) {
      this.perdus += 1;
      return false;
    }
    if (TYPES_SACRIFIABLES.has(message.type) && this.prise.bufferedAmount > TAMPON_MAX_OCTETS) {
      this.perdus += 1;
      return false;
    }
    this.prise.send(JSON.stringify(message));
    this.envoyes[message.type] = (this.envoyes[message.type] ?? 0) + 1;
    return true;
  }

  signaler(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
