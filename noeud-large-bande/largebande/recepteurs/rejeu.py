from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from largebande.config import Config
from largebande.mesures import Balayage, Capacites
from largebande.recepteurs.base import Plages, Recepteur
from largebande.recepteurs.hackrf import assembler_texte

ECART_SEGMENT_FACTEUR = 1.5
PAUSE_MAX_S = 2.0


def balayage_en_json(balayage: Balayage) -> str:
    segments = []
    if not balayage.est_vide:
        coupures = np.where(np.diff(balayage.frequences_hz) > ECART_SEGMENT_FACTEUR * balayage.rbw_hz)[0] + 1
        for frequences, niveaux in zip(np.split(balayage.frequences_hz, coupures),
                                       np.split(balayage.niveaux_db, coupures)):
            pas = float(np.median(np.diff(frequences))) if len(frequences) > 1 else balayage.rbw_hz
            segments.append({"f0": float(frequences[0]), "df": pas, "db": [round(float(v), 1) for v in niveaux]})
    return json.dumps({"t": round(balayage.t_ms), "rbw": balayage.rbw_hz, "segments": segments},
                      separators=(",", ":"))


def balayage_depuis_json(texte: str) -> Balayage:
    donnees = json.loads(texte)
    frequences = [seg["f0"] + np.arange(len(seg["db"])) * seg["df"] for seg in donnees["segments"]]
    niveaux = [np.asarray(seg["db"], dtype=np.float64) for seg in donnees["segments"]]
    return Balayage(float(donnees["t"]),
                    np.concatenate(frequences) if frequences else np.zeros(0),
                    np.concatenate(niveaux) if niveaux else np.zeros(0),
                    float(donnees["rbw"]))


def lire_fichier(chemin: Path) -> list[Balayage]:
    texte = chemin.read_text(encoding="utf-8", errors="replace").splitlines()
    if chemin.suffix.lower() == ".jsonl":
        return [balayage_depuis_json(ligne) for ligne in texte if ligne.strip()]
    return assembler_texte(texte)


class EnregistreurBalayages:
    def __init__(self, chemin: str) -> None:
        self._fichier = open(chemin, "a", encoding="utf-8")

    def noter(self, balayage: Balayage) -> None:
        self._fichier.write(balayage_en_json(balayage) + "\n")
        self._fichier.flush()

    def fermer(self) -> None:
        self._fichier.close()


class RecepteurRejeu(Recepteur):
    def __init__(self, config: Config) -> None:
        chemin = Path(config.fichier_rejeu)
        self.balayages = lire_fichier(chemin)
        if not self.balayages:
            raise ValueError(f"aucun balayage lisible dans {chemin}")
        self.en_boucle = config.rejeu_en_boucle
        self.rapide = config.rejeu_rapide
        self._position = 0
        self._dernier_enregistre_ms: float | None = None
        self._dernier_rendu_s = time.monotonic()
        self.capacites = Capacites(f"rejeu:{chemin.name}", float(self.balayages[0].frequences_hz.min()),
                                   float(max(b.frequences_hz.max() for b in self.balayages)), 0.0, 0.0, False,
                                   "cs8", config.cal_dbm)

    def balayer(self, plages: Plages) -> Balayage:
        if self._position >= len(self.balayages):
            if not self.en_boucle:
                raise EOFError("fin du fichier rejoué")
            self._position = 0
            self._dernier_enregistre_ms = None
        enregistre = self.balayages[self._position]
        self._position += 1
        if not self.rapide and self._dernier_enregistre_ms is not None:
            ecart_s = min(max((enregistre.t_ms - self._dernier_enregistre_ms) / 1000.0, 0.0), PAUSE_MAX_S)
            attente = self._dernier_rendu_s + ecart_s - time.monotonic()
            if attente > 0:
                time.sleep(attente)
        self._dernier_enregistre_ms = enregistre.t_ms
        self._dernier_rendu_s = time.monotonic()
        masque = np.zeros(len(enregistre.frequences_hz), dtype=bool)
        for bas, haut in plages:
            masque |= (enregistre.frequences_hz >= bas) & (enregistre.frequences_hz <= haut)
        return Balayage(time.time() * 1000.0, enregistre.frequences_hz[masque], enregistre.niveaux_db[masque],
                        enregistre.rbw_hz)
