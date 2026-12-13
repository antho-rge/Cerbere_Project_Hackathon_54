from __future__ import annotations

import inspect
import json
import logging
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from largebande.flux_spectre import CadenceParBande
from largebande.hackdrone_iq import ERREURS_HTTP, RouteAbsente
from largebande.hackdrone_spectre import Etiqueter, spectres_par_bande

CHEMIN_FLUX = "/ws/fft"
CHEMIN_INSTANTANE = "/api/fft/snapshot"
DELAI_OUVERTURE_S = 3.0
DELAI_RECEPTION_S = 0.5
REESSAI_FLUX_S = 10.0
PERIODE_INSTANTANE_MIN_S = 0.2
PAUSE_APRES_PANNE_S = 1.0

journal = logging.getLogger("largebande.hackdrone")

Publier = Callable[[dict[str, Any]], None]
OuvrirFlux = Callable[[str], Any]
LireChemin = Callable[[str], Any]


def adresse_flux(adresse_etat: str) -> str:
    morceaux = urlsplit(adresse_etat)
    schema = "wss" if morceaux.scheme == "https" else "ws"
    return f"{schema}://{morceaux.netloc}{CHEMIN_FLUX}"


def ouvrir_flux_sans_proxy(adresse: str) -> Any:
    options: dict[str, Any] = {"open_timeout": DELAI_OUVERTURE_S, "close_timeout": 1.0, "max_size": None}
    if "proxy" in inspect.signature(connect).parameters:
        options["proxy"] = None
    return connect(adresse, **options)


class FluxFft:
    def __init__(self, adresse_etat: str, publier: Publier, cadence: CadenceParBande, etiqueter: Etiqueter,
                 lire_chemin: LireChemin, ouvrir_flux: OuvrirFlux = ouvrir_flux_sans_proxy,
                 reessai_flux_s: float = REESSAI_FLUX_S) -> None:
        self.adresse = adresse_flux(adresse_etat)
        self.cadence = cadence
        self._publier = publier
        self._etiqueter = etiqueter
        self._lire_chemin = lire_chemin
        self._ouvrir_flux = ouvrir_flux
        self._reessai_flux_s = reessai_flux_s
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None
        self._dernier_instant: Any = None
        self._situations: dict[str, str | None] = {}
        self.mode: str = "arrêté"

    def demarrer(self) -> None:
        if self._fil is None and self.cadence.est_actif:
            self._fil = threading.Thread(target=self._tourner, name="flux-fft", daemon=True)
            self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil is not None:
            self._fil.join(DELAI_OUVERTURE_S + 1.0)

    def traiter(self, spectre: Any) -> int:
        if not isinstance(spectre, dict) or not isinstance(spectre.get("f_hz"), list):
            return 0
        instant = spectre.get("t")
        if instant is not None and instant == self._dernier_instant:
            return 0
        self._dernier_instant = instant
        envoyes = 0
        for message in spectres_par_bande(spectre, self._etiqueter):
            if self.cadence.accepte(message["band"]):
                self._publier(message)
                self.cadence.noter_envoi(message["band"])
                envoyes += 1
        return envoyes

    def _tourner(self) -> None:
        while not self._arret.is_set():
            try:
                if not self._suivre_le_flux():
                    self._sonder_pendant(self._reessai_flux_s)
            except Exception as erreur:
                journal.warning("flux de spectre : spectre ignoré après une erreur inattendue (%r)", erreur)
                self._arret.wait(PAUSE_APRES_PANNE_S)

    def _suivre_le_flux(self) -> bool:
        try:
            with self._ouvrir_flux(self.adresse) as prise:
                self.mode = "WebSocket"
                self._situations["instantané"] = None
                self._noter("flux", f"flux de spectre suivi en direct sur {self.adresse}")
                while not self._arret.is_set():
                    try:
                        texte = prise.recv(timeout=DELAI_RECEPTION_S)
                    except TimeoutError:
                        continue
                    contenu = json.loads(texte)
                    self.traiter(contenu.get("spectrum") if isinstance(contenu, dict) else None)
            return True
        except (OSError, WebSocketException, ValueError) as erreur:
            self.mode = "instantanés"
            self._noter("flux", f"flux {CHEMIN_FLUX} indisponible ({erreur or type(erreur).__name__}) : repli sur "
                        f"{CHEMIN_INSTANTANE}, nouvel essai du WebSocket dans {self._reessai_flux_s:g} s")
            return False

    def _sonder_pendant(self, duree_s: float) -> None:
        periode = max(PERIODE_INSTANTANE_MIN_S, 1.0 / self.cadence.cadence_hz)
        fin = time.monotonic() + duree_s
        while not self._arret.is_set() and time.monotonic() < fin:
            try:
                self.traiter(self._lire_chemin(CHEMIN_INSTANTANE))
            except (RouteAbsente, *ERREURS_HTTP):
                self._noter("instantané", f"aucun spectre à lire sur {CHEMIN_INSTANTANE} pour l'instant")
            self._arret.wait(periode)

    def _noter(self, categorie: str, situation: str) -> None:
        if situation != self._situations.get(categorie):
            self._situations[categorie] = situation
            journal.info("%s", situation)
