from __future__ import annotations

import argparse
import base64
import copy
import json
import random
import re
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response
from websockets.sync.server import Server, ServerConnection, serve

FIXTURE_PAR_DEFAUT = Path(__file__).parent / "tests" / "donnees" / "hackdrone-etats-analyse.jsonl"
DEBIT_EXTRAIT_HZ = 20_000_000
OCTETS_EXTRAIT_MAX = 200_000
MOTIF_EXTRAIT = re.compile(r"^/api/iq/([A-Za-z0-9._-]{1,80})/(clip|data|meta)$")
CHEMIN_FLUX = "/ws/fft"
CADENCE_FLUX_HZ = 2.0


def decaler_les_instants(etat: dict, decalage_s: float) -> dict:
    copie = copy.deepcopy(etat)
    fusion = copie.get("state") or {}
    spectre = copie.get("spectrum") or {}
    for objet, cle in ((fusion, "t"), (spectre, "t"), (spectre, "t_rx"), (copie.get("server") or {}, "t"),
                       (copie.get("iq") or {}, "last_t")):
        if isinstance(objet.get(cle), (int, float)):
            objet[cle] = round(objet[cle] + decalage_s, 3)
    for emetteur in spectre.get("emitters") or []:
        analyse = emetteur.get("analysis")
        if isinstance(analyse, dict) and isinstance(analyse.get("t"), (int, float)):
            analyse["t"] = round(analyse["t"] + decalage_s, 3)
    return copie


def sans_analyse_ni_iq(etat: dict) -> dict:
    copie = copy.deepcopy(etat)
    copie.pop("iq", None)
    for emetteur in (copie.get("spectrum") or {}).get("emitters") or []:
        emetteur.pop("analysis", None)
    return copie


class FauxPfFusion:
    def __init__(self, etats: list[dict], periode_s: float, cadence_capture_s: float, ancien: bool,
                 sans_flux: bool = False) -> None:
        self.etats = [sans_analyse_ni_iq(etat) for etat in etats] if ancien else etats
        self.periode_s = periode_s
        self.cadence_capture_s = cadence_capture_s
        self.ancien = ancien
        self.sans_flux = sans_flux
        self.flux_envoyes = 0
        self.depart = time.time()
        self.captures: list[dict] = []
        self.demandes: Counter = Counter()
        self.octets_servis = 0
        self.verrou = threading.Lock()
        self.prochaine_capture = self.depart

    def etat_courant(self) -> dict:
        maintenant = time.time()
        indice = int((maintenant - self.depart) / self.periode_s) % len(self.etats)
        modele = self.etats[indice]
        etat = decaler_les_instants(modele, maintenant - modele["server"]["t"])
        if not self.ancien:
            self.capturer(etat, maintenant)
            with self.verrou:
                etat["iq"] = {**(etat.get("iq") or {}), "enabled": True, "captures": len(self.captures),
                              "last_t": self.captures[0]["t"] if self.captures else None}
        return etat

    def capturer(self, etat: dict, maintenant: float) -> None:
        with self.verrou:
            if maintenant < self.prochaine_capture:
                return
            self.prochaine_capture = maintenant + self.cadence_capture_s
            emetteurs = [emetteur for emetteur in etat["spectrum"].get("emitters") or [] if emetteur.get("analysis")]
            if not emetteurs:
                return
            emetteur = emetteurs[len(self.captures) % len(emetteurs)]
            horodatage = datetime.fromtimestamp(maintenant, timezone.utc).strftime("%Y%m%d-%H%M%S")
            identifiant = f"iq-{horodatage}-{emetteur['f_center_hz'] // 1_000_000}MHz-{len(self.captures)}"
            analyse = {**emetteur["analysis"], "t": round(maintenant, 3), "capture": identifiant}
            self.captures.insert(0, {"id": identifiant, "t": round(maintenant, 3), "center_hz": emetteur["f_center_hz"],
                                     "sample_rate_hz": 56_000_000, "n_samples": 1_120_000, "duration_ms": 20,
                                     "bytes": 4_480_000, "datatype": "ci16_le", "emitter_hz": emetteur["f_center_hz"],
                                     "analysis": analyse})

    def extrait(self, identifiant: str, octets_max: int) -> dict | None:
        with self.verrou:
            capture = next((capture for capture in self.captures if capture["id"] == identifiant), None)
        if capture is None:
            return None
        octets = min(octets_max, OCTETS_EXTRAIT_MAX)
        donnees = random.Random(identifiant).randbytes(octets)
        self.octets_servis += octets
        return {"id": identifiant, "t": capture["t"], "center_hz": capture["emitter_hz"],
                "sample_rate_hz": DEBIT_EXTRAIT_HZ, "format": "cs8",
                "duration_ms": round(octets / 2 / DEBIT_EXTRAIT_HZ * 1000, 3),
                "data_b64": base64.b64encode(donnees).decode("ascii")}

    def repondre(self, chemin: str, requete: dict[str, list[str]]) -> tuple[int, object]:
        self.demandes[re.sub(r"/api/iq/[^/]+/", "/api/iq/{id}/", chemin)] += 1
        if chemin == "/api/state":
            return 200, self.etat_courant()
        if chemin == "/api/fft/snapshot":
            spectre = self.etat_courant()["spectrum"]
            return 200, {cle: spectre.get(cle) for cle in ("t", "backend", "calibrated", "bin_hz", "rbw_hz",
                                                           "emitters", "f_hz", "p_dbm", "ref_dbm")}
        if self.ancien:
            return 404, {"detail": "Not Found"}
        if chemin == "/api/iq":
            with self.verrou:
                return 200, {"captures": list(self.captures)}
        trouve = MOTIF_EXTRAIT.match(chemin)
        if trouve and trouve.group(2) == "clip":
            extrait = self.extrait(trouve.group(1), int(requete.get("max_bytes", ["262144"])[0]))
            return (200, extrait) if extrait else (404, {"detail": "capture inconnue"})
        return 404, {"detail": "Not Found"}

    def bilan(self) -> str:
        lignes = ["=== bilan du faux pf-fusion ==="]
        lignes += [f"  {chemin:<24} {nombre}" for chemin, nombre in sorted(self.demandes.items())]
        lignes.append(f"  captures créées {len(self.captures)}, octets d'extraits servis {self.octets_servis}")
        lignes.append(f"  spectres poussés sur {CHEMIN_FLUX} {self.flux_envoyes}")
        return "\n".join(lignes)


def reponse_json(code: int, contenu: object) -> Response:
    corps = json.dumps(contenu, ensure_ascii=False).encode("utf-8")
    entetes = Headers([("Content-Type", "application/json"), ("Content-Length", str(len(corps))),
                       ("Connection", "close")])
    return Response(code, HTTPStatus(code).phrase, entetes, corps)


def demarrer(faux: FauxPfFusion, port: int) -> Server:
    def traiter_requete(connexion: ServerConnection, requete: Request) -> Response | None:
        morceaux = urlsplit(requete.path)
        if morceaux.path == CHEMIN_FLUX and not faux.sans_flux:
            return None
        return reponse_json(*faux.repondre(morceaux.path, parse_qs(morceaux.query)))

    def diffuser(connexion: ServerConnection) -> None:
        faux.demandes[f"{CHEMIN_FLUX} (abonnements)"] += 1
        try:
            while True:
                etat = faux.etat_courant()
                connexion.send(json.dumps({"type": "fft", "t": time.time(), "spectrum": etat["spectrum"],
                                           "channel": None, "roi": None}, ensure_ascii=False))
                faux.flux_envoyes += 1
                time.sleep(1.0 / CADENCE_FLUX_HZ)
        except ConnectionClosed:
            return

    serveur = serve(diffuser, "127.0.0.1", port, process_request=traiter_requete, compression=None)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    return serveur


def lire_etats(chemin: Path) -> list[dict]:
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Faux tableau de bord pf-fusion (partie A du protocole)")
    analyseur.add_argument("--port", type=int, default=8796)
    analyseur.add_argument("--fichier", type=Path, default=FIXTURE_PAR_DEFAUT)
    analyseur.add_argument("--periode", type=float, default=2.0, help="secondes entre deux états de la fixture")
    analyseur.add_argument("--cadence-capture", type=float, default=5.0, help="secondes entre deux captures I/Q")
    analyseur.add_argument("--ancien", action="store_true", help="hackdrone d'avant l'analyse : ni iq ni analysis")
    analyseur.add_argument("--sans-flux", action="store_true", help="refuse /ws/fft : le relais doit sonder le snapshot")
    analyseur.add_argument("--duree", type=float)
    options = analyseur.parse_args()
    faux = FauxPfFusion(lire_etats(options.fichier), options.periode, options.cadence_capture, options.ancien,
                        options.sans_flux)
    serveur = demarrer(faux, options.port)
    print(f"faux pf-fusion sur http://127.0.0.1:{options.port}/api/state ({'ancien' if options.ancien else 'avec I/Q'}, "
          f"{'sans' if options.sans_flux else 'avec'} {CHEMIN_FLUX})", flush=True)
    try:
        threading.Event().wait(options.duree)
    except KeyboardInterrupt:
        pass
    serveur.shutdown()
    print(faux.bilan(), flush=True)


if __name__ == "__main__":
    principal()
