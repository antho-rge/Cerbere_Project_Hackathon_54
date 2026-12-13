from __future__ import annotations

import http.client
import logging
import math
import time
import urllib.error
from collections import OrderedDict
from typing import Any, Callable
from urllib.parse import quote

from largebande.analyse import analyse_en_protocole, en_mhz, instant_en_ms, nature_du_signal, nombre_fini
from largebande.protocole import FORMATS_IQ, MOTIF_IDENTIFIANT_CAPTURE, OCTETS_MAX_CAPTURE

CHEMIN_LISTE = "/api/iq"
OCTETS_MAX_EXTRAIT = 262_144
INTERVALLE_PAR_EMETTEUR_S = 60.0
AGE_MAX_CAPTURE_S = 120.0
NOUVEL_ESSAI_ROUTES_S = 300.0
NOUVEL_ESSAI_PANNE_S = 10.0
PAS_EMETTEUR_HZ = 5e6
CAPTURES_RETENUES = 512
ERREURS_HTTP = (OSError, http.client.HTTPException, ValueError)

journal = logging.getLogger("largebande.hackdrone")

LireChemin = Callable[[str], Any]


class RouteAbsente(LookupError):
    pass


def chemin_extrait(identifiant: str) -> str:
    return f"{CHEMIN_LISTE}/{quote(identifiant, safe='')}/clip?max_bytes={OCTETS_MAX_EXTRAIT}"


def octets_decodes(donnees_b64: str) -> int:
    return len(donnees_b64) * 3 // 4


def capture_en_message(entree: dict[str, Any], extrait: dict[str, Any]) -> dict[str, Any] | None:
    identifiant = str(extrait.get("id") or entree.get("id") or "")
    donnees = extrait.get("data_b64")
    centre = nombre_fini(extrait.get("center_hz"))
    debit = nombre_fini(extrait.get("sample_rate_hz"))
    format_iq = extrait.get("format")
    if (not MOTIF_IDENTIFIANT_CAPTURE.match(identifiant) or not isinstance(donnees, str) or not donnees
            or centre is None or debit is None or debit <= 0 or format_iq not in FORMATS_IQ
            or octets_decodes(donnees) > OCTETS_MAX_CAPTURE):
        return None
    message: dict[str, Any] = {
        "type": "capture", "t": instant_en_ms(extrait.get("t")) or instant_en_ms(entree.get("t")),
        "captureId": identifiant, "centerHz": int(round(centre)), "rateHz": int(round(debit)),
        "format": format_iq, "dataB64": donnees,
    }
    frequence = nombre_fini(entree.get("emitter_hz"))
    if frequence is not None:
        message["freqHz"] = int(round(frequence))
    duree = nombre_fini(extrait.get("duration_ms"))
    if duree is not None:
        message["durationMs"] = round(duree, 2)
    analyse = analyse_en_protocole(entree.get("analysis"))
    if analyse is not None:
        message["analysis"] = analyse
    return message


def decrire_capture(message: dict[str, Any]) -> str:
    nature = nature_du_signal(message.get("analysis"))
    return (f"extrait I/Q {message['captureId']} à {en_mhz(message['centerHz'])}, {message['rateHz'] / 1e6:g} MS/s "
            f"{message['format']}, {octets_decodes(message['dataB64']) // 1024} Kio"
            + (f" ({nature})" if nature else ""))


class SuiviCaptures:
    def __init__(self, lire_chemin: LireChemin, budget_octets_s: float, horloge: Callable[[], float] = time.monotonic
                 ) -> None:
        self._lire_chemin = lire_chemin
        self._budget_octets_s = max(1.0, float(budget_octets_s))
        self._horloge = horloge
        self._vues: OrderedDict[str, None] = OrderedDict()
        self._dernier_envoi_par_emetteur: dict[int, float] = {}
        self._budget_libre_a = -math.inf
        self._repere: tuple | None = None
        self._routes_reessayees_a = -math.inf
        self._situation: str | None = None
        self._derniere_erreur: str | None = None
        self.envoyees = 0
        self.ecartees_emetteur = 0
        self.ecartees_budget = 0
        self.refusees = 0

    def suivre(self, etat: dict[str, Any]) -> list[dict[str, Any]]:
        iq = etat.get("iq")
        if not isinstance(iq, dict):
            self._noter("hackdrone n'annonce pas de capture I/Q (champ iq absent) : aucun extrait relayé")
            return []
        self._noter_erreur(iq.get("last_error"))
        if not iq.get("enabled"):
            self._noter("capture I/Q désactivée chez hackdrone : aucun extrait relayé")
            return []
        maintenant = self._horloge()
        if maintenant < self._routes_reessayees_a:
            return []
        repere = (iq.get("captures"), iq.get("last_t"))
        if repere == self._repere:
            return []
        try:
            liste = self._lire_chemin(CHEMIN_LISTE)
        except RouteAbsente:
            self._routes_reessayees_a = maintenant + NOUVEL_ESSAI_ROUTES_S
            self._noter(f"hackdrone annonce la capture I/Q mais {CHEMIN_LISTE} est absent : extraits non relayés")
            return []
        self._repere = repere
        self._noter(f"capture I/Q suivie ({iq.get('backend') or 'récepteur inconnu'}), extraits relayés")
        captures = liste.get("captures") if isinstance(liste, dict) else None
        if not isinstance(captures, list):
            return []
        horloge_hackdrone = nombre_fini((etat.get("server") or {}).get("t"))
        return [message for entree in captures if isinstance(entree, dict)
                for message in [self._traiter(entree, horloge_hackdrone, maintenant)] if message is not None]

    def _traiter(self, entree: dict[str, Any], horloge_hackdrone: float | None, maintenant: float
                 ) -> dict[str, Any] | None:
        identifiant = str(entree.get("id") or "")
        if not identifiant or identifiant in self._vues:
            return None
        self._retenir(identifiant)
        instant = nombre_fini(entree.get("t"))
        if horloge_hackdrone is not None and instant is not None and horloge_hackdrone - instant > AGE_MAX_CAPTURE_S:
            return None
        emetteur = round((nombre_fini(entree.get("emitter_hz")) or nombre_fini(entree.get("center_hz")) or 0.0)
                         / PAS_EMETTEUR_HZ)
        if maintenant - self._dernier_envoi_par_emetteur.get(emetteur, -math.inf) < INTERVALLE_PAR_EMETTEUR_S:
            self.ecartees_emetteur += 1
            return None
        if maintenant < self._budget_libre_a:
            self.ecartees_budget += 1
            return None
        try:
            extrait = self._lire_chemin(chemin_extrait(identifiant))
        except (RouteAbsente, *ERREURS_HTTP) as erreur:
            self.refusees += 1
            journal.warning("extrait I/Q %s non récupéré (%s)", identifiant, erreur or type(erreur).__name__)
            return None
        message = capture_en_message(entree, extrait) if isinstance(extrait, dict) else None
        if message is None:
            self.refusees += 1
            journal.warning("extrait I/Q %s illisible ou trop gros, ignoré", identifiant)
            return None
        self._dernier_envoi_par_emetteur[emetteur] = maintenant
        self._budget_libre_a = maintenant + len(message["dataB64"]) / self._budget_octets_s
        self.envoyees += 1
        return message

    def signaler_panne(self, erreur: Exception) -> None:
        self._routes_reessayees_a = self._horloge() + NOUVEL_ESSAI_PANNE_S
        self._noter(f"liste des captures I/Q illisible ({erreur or type(erreur).__name__}), nouvel essai dans "
                    f"{NOUVEL_ESSAI_PANNE_S:.0f} s")

    def _retenir(self, identifiant: str) -> None:
        self._vues[identifiant] = None
        while len(self._vues) > CAPTURES_RETENUES:
            self._vues.popitem(last=False)

    def _noter(self, situation: str) -> None:
        if situation != self._situation:
            self._situation = situation
            journal.info("%s", situation)

    def _noter_erreur(self, erreur: Any) -> None:
        texte = str(erreur) if erreur else None
        if texte != self._derniere_erreur:
            self._derniere_erreur = texte
            if texte:
                journal.warning("capture I/Q en erreur chez hackdrone : %s", texte)


def est_route_absente(erreur: Exception) -> bool:
    return isinstance(erreur, urllib.error.HTTPError) and erreur.code in (404, 405)
