from __future__ import annotations

import http.client
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlsplit

from largebande.analyse import (analyse_en_protocole, en_mhz, nature_du_signal, nombre_fini,
                                signature_de_l_analyse)
from largebande.entrees import EntreeInvalide, LecteurLignes
from largebande.hackdrone_iq import ERREURS_HTTP, RouteAbsente, SuiviCaptures, est_route_absente
from largebande.flux_spectre import CadenceParBande, cadence_effective
from largebande.hackdrone_flux import FluxFft, Publier
from largebande.protocole import RYTHMES_EMISSION

PREFIXE_HACKDRONE = "hackdrone"
ADRESSE_PAR_DEFAUT = "http://127.0.0.1:8000"
CHEMIN_ETAT = "/api/state"
PERIODE_S = 0.5
DELAI_HTTP_S = 2.0
FRAICHEUR_MAX_S = 3.0
SILENCE_SOURCE_S = 5.0
BUDGET_IQ_PAR_DEFAUT_OCTETS_S = 150_000
ETAT_ARME = "armed"
SIGNATURE_VIDEO_DJI = "dji_video"
GENRE_SALVES = "bursty"
VERDICT_CONFIRME = "confirmed"
SOURCE_PASSIVE = "rsa"
SOURCE_RADAR = "radar"
LONGUEUR_INDICE_MAX = 120

POIDS_DEPASSEMENT = 0.5
DEPASSEMENT_NUL_DB = 6.0
DEPASSEMENT_PLEIN_DB = 20.0
POIDS_CIBLE_SUIVIE = 0.25
POIDS_FORME_DJI = 0.55
POIDS_ANALYSE = 0.85
POIDS_RADAR = 0.6
FACTEUR_SATURATION = 0.6
CONFIANCE_MIN = 0.05
CONFIANCE_MAX = 0.95

INDICE_VIDEO_DJI = "vidéo DJI (forme du spectre)"
INDICE_CONTINU = "émetteur large continu"
INDICE_SALVES = "émetteur large par salves"
NOMS_SOURCES_DISTANCE = {"passive": "passif", "radar": "radar", "fused": "radar + passif"}

journal = logging.getLogger("largebande.hackdrone")

LireEtat = Callable[[], dict[str, Any]]
LireChemin = Callable[[str], Any]


class EtatIllisible(ValueError):
    pass


def est_entree_hackdrone(entree: str) -> bool:
    texte = entree.strip().lower()
    return texte == PREFIXE_HACKDRONE or texte.startswith(PREFIXE_HACKDRONE + ":")


def adresse_etat(entree: str) -> str:
    reste = entree.strip()[len(PREFIXE_HACKDRONE):].lstrip(":").strip()
    if not reste:
        base = ADRESSE_PAR_DEFAUT
    elif reste.isdigit():
        base = f"http://127.0.0.1:{reste}"
    else:
        base = reste
    morceaux = urlsplit(base)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        raise EntreeInvalide(f"adresse du tableau de bord hackdrone illisible : {entree} "
                             f"(attendu « hackdrone », « hackdrone:8000 » ou « hackdrone:http://hote:port »)")
    return f"{morceaux.scheme}://{morceaux.netloc}{CHEMIN_ETAT}"


def nombre(valeur: Any) -> float | None:
    return nombre_fini(valeur)


def dictionnaire(valeur: Any) -> dict[str, Any]:
    return valeur if isinstance(valeur, dict) else {}


def borne(valeur: float, bas: float, haut: float) -> float:
    return min(max(valeur, bas), haut)


def emetteurs_actifs(spectre: dict[str, Any]) -> list[dict[str, Any]]:
    emetteurs = spectre.get("emitters")
    if not isinstance(emetteurs, list):
        return []
    return [emetteur for emetteur in emetteurs
            if isinstance(emetteur, dict) and not emetteur.get("stale") and nombre(emetteur.get("f_center_hz"))]


def fusion_voit_la_cible(fusion: dict[str, Any]) -> bool:
    sources = fusion.get("sources")
    return bool(fusion.get("detected")) and isinstance(sources, list) and SOURCE_PASSIVE in sources


def classer_par_le_spectre(emetteur: dict[str, Any]) -> tuple[str, str]:
    emet_par_salves = emetteur.get("kind") == GENRE_SALVES
    if emetteur.get("signature") == SIGNATURE_VIDEO_DJI:
        return "dji", INDICE_VIDEO_DJI
    if emet_par_salves and not emetteur.get("primary"):
        return "wifi", INDICE_SALVES
    return "unknown", INDICE_SALVES if emet_par_salves else INDICE_CONTINU


def classer(emetteur: dict[str, Any], analyse: dict[str, Any] | None) -> tuple[str, str]:
    signature, indice = classer_par_le_spectre(emetteur)
    signature_analyse = signature_de_l_analyse(analyse)
    if signature_analyse is not None and signature_analyse != "unknown":
        signature = signature_analyse
    return signature, nature_du_signal(analyse) or indice


def etiquette_de(emetteur: dict[str, Any]) -> str:
    return classer(emetteur, analyse_en_protocole(emetteur.get("analysis")))[0]


def preuves_de(emetteur: dict[str, Any], signature: str, analyse: dict[str, Any] | None,
               confirme_par_radar: bool) -> list[float]:
    depassement = nombre(emetteur.get("excess_db"))
    preuves = []
    if depassement is not None:
        part = (depassement - DEPASSEMENT_NUL_DB) / (DEPASSEMENT_PLEIN_DB - DEPASSEMENT_NUL_DB)
        preuves.append(POIDS_DEPASSEMENT * borne(part, 0.0, 1.0))
    if emetteur.get("primary"):
        preuves.append(POIDS_CIBLE_SUIVIE)
    if signature == "dji" and emetteur.get("signature") == SIGNATURE_VIDEO_DJI:
        preuves.append(POIDS_FORME_DJI)
    if analyse is not None and signature_de_l_analyse(analyse) == signature:
        preuves.append(POIDS_ANALYSE * analyse["confidence"])
    if confirme_par_radar:
        preuves.append(POIDS_RADAR)
    return preuves


def confiance_mesuree(preuves: list[float], sature: bool) -> float:
    doute = math.prod(1.0 - preuve for preuve in preuves)
    confiance = (1.0 - doute) * (FACTEUR_SATURATION if sature else 1.0)
    return round(borne(confiance, CONFIANCE_MIN, CONFIANCE_MAX), 2)


def en_metres(valeur_m: float) -> str:
    return f"{valeur_m:.0f} m" if valeur_m >= 10 else f"{valeur_m:.1f} m".replace(".", ",")


def texte_distance(portee_m: float, sigma_m: float | None, source: str | None = None) -> str:
    marge = f" ± {en_metres(sigma_m)}" if sigma_m is not None else ""
    origine = f" ({NOMS_SOURCES_DISTANCE[source]})" if source in NOMS_SOURCES_DISTANCE else ""
    return f"≈ {en_metres(portee_m)}{marge}{origine}"


def source_de_la_distance(fusion: dict[str, Any]) -> str:
    sources = fusion.get("sources") if isinstance(fusion.get("sources"), list) else []
    radar = SOURCE_RADAR in sources and nombre(fusion.get("radar_range_m")) is not None
    passif = SOURCE_PASSIVE in sources and nombre(fusion.get("passive_range_m")) is not None
    if radar and passif:
        return "fused"
    return "radar" if radar else "passive"


def texte_mouvement(fusion: dict[str, Any]) -> str | None:
    vitesse = nombre(fusion.get("v_radial_mps"))
    approche = fusion.get("approaching")
    if vitesse is None or approche is None:
        return None
    if approche is False:
        return f"s'éloigne à {abs(vitesse):.0f} m/s"
    arrivee = nombre(fusion.get("eta_s"))
    return f"s'approche à {abs(vitesse):.0f} m/s" + (f", arrivée dans {arrivee:.0f} s" if arrivee is not None else "")


def indice_borne(morceaux: list[str]) -> str:
    while len(morceaux) > 1 and len(" · ".join(morceaux)) > LONGUEUR_INDICE_MAX:
        morceaux = morceaux[:-1]
    return " · ".join(morceaux)[:LONGUEUR_INDICE_MAX]


def grandeurs_de_la_cible(fusion: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    grandeurs: dict[str, Any] = {}
    morceaux: list[str] = []
    portee = nombre(fusion.get("range_m"))
    if portee is not None and portee > 0:
        source = source_de_la_distance(fusion)
        sigma = nombre(fusion.get("range_sigma_m"))
        grandeurs.update({"rangeM": portee, "rangeSigmaM": sigma, "rangeSource": source})
        morceaux.append(texte_distance(portee, sigma, source))
    vitesse = nombre(fusion.get("v_radial_mps"))
    if vitesse is not None:
        grandeurs["radialSpeedMs"] = round(vitesse, 1)
        sigma_vitesse = nombre(fusion.get("v_sigma_mps"))
        if sigma_vitesse is not None and sigma_vitesse >= 0:
            grandeurs["radialSpeedSigmaMs"] = round(sigma_vitesse, 1)
    mouvement = texte_mouvement(fusion)
    if mouvement:
        morceaux.append(mouvement)
    return grandeurs, morceaux


def ligne_d_emetteur(emetteur: dict[str, Any], fusion: dict[str, Any], instant_s: float | None,
                     spectre: dict[str, Any] | None = None) -> dict[str, Any]:
    spectre = spectre or {}
    analyse = analyse_en_protocole(emetteur.get("analysis"))
    signature, nature = classer(emetteur, analyse)
    largeur = (analyse or {}).get("occupiedBwHz") or nombre(emetteur.get("bw_hz"))
    morceaux = [nature] + ([en_mhz(largeur)] if largeur else [])
    ligne: dict[str, Any] = {"freqHz": emetteur["f_center_hz"], "signature": signature}
    grandeurs: dict[str, Any] = {"bwHz": emetteur.get("bw_hz"), "rssiDb": emetteur.get("p_dbm"),
                                 "snrDb": emetteur.get("excess_db"), "t": instant_s}
    confirme_par_radar = False
    if emetteur.get("primary") and fusion_voit_la_cible(fusion):
        de_la_cible, morceaux_cible = grandeurs_de_la_cible(fusion)
        grandeurs.update(de_la_cible)
        morceaux += morceaux_cible
        confirme_par_radar = fusion.get("verdict") == VERDICT_CONFIRME
        if confirme_par_radar:
            morceaux.append("confirmé par le radar")
    sature = spectre.get("overrange") is True
    if sature:
        morceaux.append("spectre saturé")
    ligne.update({cle: valeur for cle, valeur in grandeurs.items()
                  if nombre(valeur) is not None or (cle == "rangeSource" and "rangeM" in grandeurs)})
    if emetteur.get("kind") in RYTHMES_EMISSION:
        ligne["emission"] = emetteur["kind"]
    if isinstance(spectre.get("calibrated"), bool):
        ligne["isCalibrated"] = spectre["calibrated"]
    if analyse is not None:
        ligne["analysis"] = analyse
    ligne["confidence"] = confiance_mesuree(preuves_de(emetteur, signature, analyse, confirme_par_radar), sature)
    ligne["hint"] = indice_borne(morceaux)
    return ligne


def detections_de_l_etat(etat: dict[str, Any]) -> list[dict[str, Any]]:
    spectre = dictionnaire(etat.get("spectrum"))
    fusion = dictionnaire(etat.get("state"))
    instant = nombre(spectre.get("t"))
    return [ligne_d_emetteur(emetteur, fusion, instant, spectre) for emetteur in emetteurs_actifs(spectre)]


def spectre_frais(etat: dict[str, Any]) -> bool:
    spectre = dictionnaire(etat.get("spectrum"))
    recu = nombre(spectre.get("t_rx"))
    horloge = nombre(dictionnaire(etat.get("server")).get("t"))
    return bool(spectre) and not (recu is not None and horloge is not None and horloge - recu > FRAICHEUR_MAX_S)


def situation_de(etat: dict[str, Any]) -> str:
    spectre = dictionnaire(etat.get("spectrum"))
    if not spectre:
        return "pf-fusion répond, mais pf-detect n'a encore rien publié"
    if not spectre_frais(etat):
        return f"pf-detect ne publie plus (dernier spectre il y a plus de {FRAICHEUR_MAX_S:.0f} s)"
    if spectre.get("state") != ETAT_ARME:
        return "pf-detect apprend sa référence, aucune détection avant la fin"
    return "pf-detect armé, émetteurs relayés"


def est_exploitable(etat: dict[str, Any]) -> bool:
    return situation_de(etat).startswith("pf-detect armé")


def source_muette(sante: dict[str, Any], nom: str) -> bool | None:
    if nom not in sante:
        return None
    age = nombre(dictionnaire(sante[nom]).get("age_s"))
    return age is None or age > SILENCE_SOURCE_S


CONSTATS = {
    ("récepteur", True): f"pf-fusion n'entend plus le récepteur (pf-detect muet depuis plus de {SILENCE_SOURCE_S:.0f} s)",
    ("récepteur", False): "pf-fusion entend le récepteur",
    ("radar", True): f"radar muet (aucun message depuis plus de {SILENCE_SOURCE_S:.0f} s) : distances passives seules",
    ("radar", False): "radar entendu par pf-fusion",
    ("saturation", True): "spectre saturé (overrange) : niveaux faux, confiance minorée ; baisser le gain ou le niveau "
                          "de référence",
    ("saturation", False): "spectre sans saturation",
}


def constats_de_sante(etat: dict[str, Any]) -> dict[str, bool | None]:
    sante = dictionnaire(dictionnaire(etat.get("state")).get("health"))
    spectre = dictionnaire(etat.get("spectrum"))
    return {
        "récepteur": source_muette(sante, SOURCE_PASSIVE),
        "radar": source_muette(sante, SOURCE_RADAR),
        "saturation": spectre["overrange"] if isinstance(spectre.get("overrange"), bool) else None,
    }


class SuiviSante:
    def __init__(self) -> None:
        self._etats: dict[str, bool] = {}

    def noter(self, etat: dict[str, Any]) -> None:
        for cle, valeur in constats_de_sante(etat).items():
            if valeur is None:
                continue
            precedent = self._etats.get(cle)
            self._etats[cle] = valeur
            if valeur == precedent or (precedent is None and not valeur):
                continue
            journal.log(logging.WARNING if valeur else logging.INFO, "%s", CONSTATS[(cle, valeur)])


def ouvreur_sans_proxy() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def lecture_http(adresse: str) -> LireEtat:
    ouvreur = ouvreur_sans_proxy()

    def lire() -> dict[str, Any]:
        with ouvreur.open(adresse, timeout=DELAI_HTTP_S) as reponse:
            contenu = json.loads(reponse.read().decode("utf-8"))
        if not isinstance(contenu, dict):
            raise EtatIllisible("un objet JSON est attendu")
        return contenu

    return lire


def lecture_chemins(adresse: str) -> LireChemin:
    ouvreur = ouvreur_sans_proxy()
    base = adresse[:-len(CHEMIN_ETAT)] if adresse.endswith(CHEMIN_ETAT) else adresse.rstrip("/")

    def lire(chemin: str) -> Any:
        try:
            with ouvreur.open(base + chemin, timeout=DELAI_HTTP_S) as reponse:
                return json.loads(reponse.read().decode("utf-8"))
        except urllib.error.HTTPError as erreur:
            if est_route_absente(erreur):
                raise RouteAbsente(chemin) from erreur
            raise

    return lire


class LecteurHackdrone(LecteurLignes):
    def __init__(self, adresse: str, lire_etat: LireEtat | None = None, periode_s: float = PERIODE_S,
                 lire_chemin: LireChemin | None = None,
                 budget_iq_octets_s: float = BUDGET_IQ_PAR_DEFAUT_OCTETS_S,
                 flux_spectre_hz: float | None = None) -> None:
        self.adresse = adresse
        self.description = f"hackdrone (pf-fusion) {adresse}"
        self._lire_etat = lire_etat or lecture_http(adresse)
        self._periode_s = periode_s
        self._prochaine_lecture = 0.0
        self._dernier_spectre: float | None = None
        self._situation: str | None = None
        self._attente = threading.Event()
        self._annexes: list[dict[str, Any]] = []
        self._lire_chemin = lire_chemin or lecture_chemins(adresse)
        self.sante = SuiviSante()
        self.captures = SuiviCaptures(self._lire_chemin, budget_iq_octets_s)
        self.flux_spectre = CadenceParBande(cadence_effective(flux_spectre_hz))
        self.flux: FluxFft | None = None

    def lire(self, delai_s: float) -> list[str]:
        attente = self._prochaine_lecture - time.monotonic()
        if attente > 0:
            self._attente.wait(attente)
        self._prochaine_lecture = time.monotonic() + self._periode_s
        try:
            etat = self._lire_etat()
        except (OSError, http.client.HTTPException, ValueError) as erreur:
            self._noter(f"pf-fusion injoignable sur {self.adresse} ({erreur}), nouvel essai toutes les "
                        f"{self._periode_s:g} s")
            return []
        self._noter(situation_de(etat))
        self.sante.noter(etat)
        self._suivre_captures(etat)
        if not est_exploitable(etat) or not self._est_nouveau(etat):
            return []
        return [json.dumps(ligne, ensure_ascii=False) for ligne in detections_de_l_etat(etat)]

    def brancher(self, publier: Publier) -> None:
        if self.flux is None:
            self.flux = FluxFft(self.adresse, publier, self.flux_spectre, etiquette_de, self._lire_chemin)
            self.flux.demarrer()

    def fermer(self) -> None:
        if self.flux is not None:
            self.flux.arreter()
            self.flux = None

    def decrire_flux(self) -> str:
        mode = f" par {self.flux.mode}" if self.flux is not None else ""
        return self.flux_spectre.decrire() + mode

    def annexes(self) -> list[dict[str, Any]]:
        messages, self._annexes = self._annexes, []
        return messages

    def _suivre_captures(self, etat: dict[str, Any]) -> None:
        try:
            self._annexes += self.captures.suivre(etat)
        except ERREURS_HTTP as erreur:
            self.captures.signaler_panne(erreur)

    def _est_nouveau(self, etat: dict[str, Any]) -> bool:
        spectre = dictionnaire(etat.get("spectrum"))
        repere = nombre(spectre.get("t_rx")) or nombre(spectre.get("t"))
        if repere is not None and repere == self._dernier_spectre:
            return False
        self._dernier_spectre = repere
        return True

    def _noter(self, situation: str) -> None:
        if situation == self._situation:
            return
        self._situation = situation
        journal.info("%s", situation)
