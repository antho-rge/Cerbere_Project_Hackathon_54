from __future__ import annotations

import queue
import socket
import sys
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, TextIO

ENTREE_STANDARD = "-"
PREFIXE_UDP = "udp:"
HOTES_LOCAUX = {"127.0.0.1", "localhost", "::1"}
TAILLE_DATAGRAMME = 65_535
INTERVALLE_SUIVI_FICHIER_S = 0.2


class EntreeInvalide(ValueError):
    pass


class LecteurLignes(ABC):
    description: str

    @abstractmethod
    def lire(self, delai_s: float) -> list[str]: ...

    def annexes(self) -> list[dict[str, Any]]:
        return []

    def brancher(self, publier: Callable[[dict[str, Any]], None]) -> None:
        return None

    def decrire_flux(self) -> str | None:
        return None

    def fermer(self) -> None:
        return None


class LecteurFlux(LecteurLignes):
    def __init__(self, flux: TextIO, description: str = "entrée standard") -> None:
        self.description = description
        self._lignes: queue.Queue[str | None] = queue.Queue()
        self._est_termine = False
        threading.Thread(target=self._pomper, args=(flux,), name="entree-externe", daemon=True).start()

    def _pomper(self, flux: TextIO) -> None:
        for ligne in flux:
            self._lignes.put(ligne)
        self._lignes.put(None)

    def lire(self, delai_s: float) -> list[str]:
        if self._est_termine:
            raise EOFError
        try:
            premiere = self._lignes.get(timeout=delai_s)
        except queue.Empty:
            return []
        lignes = [premiere]
        while not self._lignes.empty() and lignes[-1] is not None:
            lignes.append(self._lignes.get_nowait())
        if lignes[-1] is None:
            self._est_termine = True
            lignes.pop()
        return lignes


class LecteurFichierSuivi(LecteurLignes):
    def __init__(self, chemin: Path, depuis_debut: bool = False) -> None:
        self.chemin = chemin
        self.description = f"fichier suivi {chemin}"
        self._position = 0 if depuis_debut or not chemin.exists() else chemin.stat().st_size
        self._reste = ""
        self._attente = threading.Event()

    def lire(self, delai_s: float) -> list[str]:
        lignes = self._lire_nouveau()
        if not lignes:
            self._attente.wait(min(delai_s, INTERVALLE_SUIVI_FICHIER_S))
        return lignes

    def _lire_nouveau(self) -> list[str]:
        if not self.chemin.exists():
            return []
        taille = self.chemin.stat().st_size
        if taille < self._position:
            self._position, self._reste = 0, ""
        if taille == self._position:
            return []
        with self.chemin.open("rb") as fichier:
            fichier.seek(self._position)
            octets = fichier.read()
        self._position += len(octets)
        texte = self._reste + octets.decode("utf-8", errors="replace")
        *lignes, self._reste = texte.split("\n")
        return lignes


class LecteurUdp(LecteurLignes):
    def __init__(self, hote: str, port: int) -> None:
        if hote not in HOTES_LOCAUX:
            raise EntreeInvalide(f"UDP : seule l'écoute locale est permise (127.0.0.1), pas {hote}")
        famille = socket.AF_INET6 if hote == "::1" else socket.AF_INET
        adresse = "::1" if hote == "::1" else "127.0.0.1"
        self._prise = socket.socket(famille, socket.SOCK_DGRAM)
        self._prise.bind((adresse, port))
        self.port = self._prise.getsockname()[1]
        self.description = f"UDP {adresse}:{self.port}"

    def lire(self, delai_s: float) -> list[str]:
        self._prise.settimeout(delai_s)
        try:
            octets, _ = self._prise.recvfrom(TAILLE_DATAGRAMME)
        except (socket.timeout, TimeoutError):
            return []
        return octets.decode("utf-8", errors="replace").splitlines()

    def fermer(self) -> None:
        self._prise.close()


def analyser_udp(entree: str) -> tuple[str, int]:
    reste = entree[len(PREFIXE_UDP):].lstrip("/")
    hote, separateur, port = reste.rpartition(":")
    if not separateur:
        hote, port = "127.0.0.1", reste
    hote = hote.strip("[]") or "127.0.0.1"
    try:
        return hote, int(port)
    except ValueError as erreur:
        raise EntreeInvalide(f"port UDP illisible : {entree}") from erreur


def ouvrir_entree(entree: str, depuis_debut: bool = False, budget_iq_octets_s: float | None = None,
                  flux_spectre_hz: float | None = None) -> LecteurLignes:
    texte = entree.strip()
    if texte == ENTREE_STANDARD:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        return LecteurFlux(sys.stdin)
    if texte.lower().startswith(PREFIXE_UDP):
        return LecteurUdp(*analyser_udp(texte))
    if not texte:
        raise EntreeInvalide("entrée externe vide : « - », « udp:9870 », « hackdrone » ou un chemin de fichier")
    from largebande import hackdrone
    if hackdrone.est_entree_hackdrone(texte):
        budget = budget_iq_octets_s or hackdrone.BUDGET_IQ_PAR_DEFAUT_OCTETS_S
        return hackdrone.LecteurHackdrone(hackdrone.adresse_etat(texte), budget_iq_octets_s=budget,
                                          flux_spectre_hz=flux_spectre_hz)
    return LecteurFichierSuivi(Path(texte), depuis_debut)
