from __future__ import annotations

import logging
import math
import threading
import time
from collections import Counter
from typing import Any, Callable

from largebande import protocole
from largebande.config import Config
from largebande.entrees import EntreeInvalide, LecteurLignes
from largebande.externe import DetectionExterne, LigneIllisible, convertir_ligne, en_detection
from largebande.hackdrone_iq import decrire_capture
from largebande.horloge import Horloge, maintenant_local_ms
from largebande.protocole import MessageInvalide

DELAI_LECTURE_S = 0.5
ATTENTE_REOUVERTURE_S = 2.0
INTERVALLE_JOURNAL_S = 5.0
ILLISIBLES_DETAILLEES = 5
RAPPEL_ILLISIBLES_TOUTES = 50
APERCU_LIGNE = 120
PAS_REGROUPEMENT_HZ = 5e6

journal = logging.getLogger("largebande.relais")

Emettre = Callable[[dict[str, Any]], None]
OuvrirEntree = Callable[[], LecteurLignes]


class RelaisExterne:
    def __init__(self, config: Config, ouvrir: OuvrirEntree, emettre: Emettre, horloge: Horloge) -> None:
        self.config = config
        self._ouvrir = ouvrir
        self._emettre_brut = emettre
        self.horloge = horloge
        self.lecteur: LecteurLignes | None = None
        self.compteurs: Counter[str] = Counter()
        self.derniere_detection: dict[str, Any] | None = None
        self.lignes_lues = 0
        self.illisibles = 0
        self.derniere_raison: str | None = None
        self.regroupees = 0
        self.wifi_ecartees = 0
        self.annexes_refusees = 0
        self._verrou = threading.Lock()
        self._taches_signalees: set[str] = set()
        self._derniers_envois: dict[tuple, float] = {}
        self._derniers_journaux: dict[tuple, float] = {}

    def definir_tache(self, message: dict[str, Any]) -> None:
        mode = str(message.get("mode"))
        if mode in self._taches_signalees:
            return
        self._taches_signalees.add(mode)
        journal.info("tâche %s (%s) ignorée : en source externe, le logiciel de détection tient le récepteur",
                     message.get("taskId"), mode)

    def decrire_activite(self) -> str:
        entree = self.lecteur.description if self.lecteur else "entrée fermée"
        raison = f" (dernière : {self.derniere_raison})" if self.derniere_raison else ""
        flux = self.lecteur.decrire_flux() if self.lecteur else None
        return (f"relais externe, {entree} | lignes {self.lignes_lues}, illisibles {self.illisibles}{raison}, "
                f"regroupées {self.regroupees}, wifi écartées {self.wifi_ecartees}" + (f" | {flux}" if flux else ""))

    def tourner(self, arret: threading.Event) -> None:
        while not arret.is_set():
            try:
                self._assurer_lecteur()
                for ligne in self.lecteur.lire(DELAI_LECTURE_S):
                    self.traiter_ligne(ligne)
                for message in self.lecteur.annexes():
                    self.publier_annexe(message)
            except EOFError:
                journal.info("fin de l'entrée externe (%s), arrêt du nœud", self.lecteur.description)
                arret.set()
            except EntreeInvalide as erreur:
                journal.error("entrée externe invalide : %s", erreur)
                arret.set()
            except OSError as erreur:
                journal.warning("entrée externe en erreur (%s), nouvel essai dans %.0f s", erreur,
                                ATTENTE_REOUVERTURE_S)
                self._fermer_lecteur()
                arret.wait(ATTENTE_REOUVERTURE_S)
        self._fermer_lecteur()

    def _assurer_lecteur(self) -> None:
        if self.lecteur is None:
            self.lecteur = self._ouvrir()
            journal.info("source externe : lignes JSON attendues sur %s", self.lecteur.description)
            self.lecteur.brancher(self.publier_annexe)

    def _fermer_lecteur(self) -> None:
        if self.lecteur is not None:
            self.lecteur.fermer()
            self.lecteur = None

    def traiter_ligne(self, ligne: str) -> None:
        texte = ligne.strip()
        if not texte or texte.startswith("#"):
            return
        self.lignes_lues += 1
        try:
            detections = convertir_ligne(texte, maintenant_local_ms())
        except LigneIllisible as erreur:
            self._signaler_illisible(texte, str(erreur))
            return
        for detection in detections:
            self._publier(detection, texte)

    def _publier(self, detection: DetectionExterne, texte: str) -> None:
        if detection.signature == "wifi" and not self.config.envoyer_wifi and "mac" not in detection.recopies:
            self.wifi_ecartees += 1
            return
        cle = (detection.signature, round(detection.freq_hz / PAS_REGROUPEMENT_HZ))
        maintenant = time.monotonic()
        if maintenant - self._derniers_envois.get(cle, -math.inf) < 1.0 / self.config.detections_par_s:
            self.regroupees += 1
            return
        message = en_detection(self.config.identifiant, int(detection.t_local_ms + self.horloge.decalage_ms),
                               detection)
        try:
            protocole.valider(message)
        except MessageInvalide as erreur:
            self._signaler_illisible(texte, str(erreur))
            return
        self._derniers_envois[cle] = maintenant
        self.derniere_detection = message
        with self._verrou:
            self.compteurs[message["type"]] += 1
        self._emettre_brut(message)
        self._journaliser(cle, message)

    def publier_annexe(self, brut: dict[str, Any]) -> None:
        instant = brut.get("t") if isinstance(brut.get("t"), (int, float)) else maintenant_local_ms()
        message = {**brut, "nodeId": self.config.identifiant, "t": int(instant + self.horloge.decalage_ms)}
        try:
            protocole.valider(message)
        except MessageInvalide as erreur:
            with self._verrou:
                self.annexes_refusees += 1
            journal.warning("message %s non envoyé : %s", message.get("type"), erreur)
            return
        with self._verrou:
            self.compteurs[message["type"]] += 1
        self._emettre_brut(message)
        if message["type"] == protocole.TypeMessage.CAPTURE:
            journal.info("%s", decrire_capture(message))

    def _journaliser(self, cle: tuple, message: dict[str, Any]) -> None:
        maintenant = time.monotonic()
        if maintenant - self._derniers_journaux.get(cle, -math.inf) < INTERVALLE_JOURNAL_S:
            return
        self._derniers_journaux[cle] = maintenant
        supposes = f", supposés : {', '.join(message['assumed'])}" if message.get("assumed") else ""
        journal.info("détection externe %s %.3f MHz, %.1f MHz de large, %.0f dB, SNR %.0f dB, conf %.2f%s%s",
                     message["signature"], message["freqHz"] / 1e6, message["bwHz"] / 1e6, message["rssiDb"],
                     message["snrDb"], message["confidence"],
                     f" ({message['hint']})" if message.get("hint") else "", supposes)

    def _signaler_illisible(self, texte: str, raison: str) -> None:
        self.illisibles += 1
        self.derniere_raison = raison
        if self.illisibles <= ILLISIBLES_DETAILLEES or self.illisibles % RAPPEL_ILLISIBLES_TOUTES == 0:
            apercu = texte if len(texte) <= APERCU_LIGNE else texte[:APERCU_LIGNE] + "…"
            journal.warning("ligne illisible n° %d ignorée : %s ← %s", self.illisibles, raison, apercu)
