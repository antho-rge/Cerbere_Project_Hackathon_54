from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

PREFIXE_FICHIER = "point-de-capture-"

journal = logging.getLogger("largebande.point")


class PointIllisible(ValueError):
    pass


@dataclass(frozen=True)
class PointCapture:
    poste_id: str
    nom: str
    lat: float
    lon: float
    alt_m: float | None
    precision_m: float | None
    azimut_visee_deg: float | None
    antenne: dict[str, Any] | None
    libelle_antenne: str | None
    marque_par: str | None
    marque_t_ms: float | None

    def en_protocole(self) -> dict[str, Any]:
        return {"targetNodeId": self.poste_id, "name": self.nom, "lat": self.lat, "lon": self.lon,
                "altM": self.alt_m, "accM": self.precision_m, "aimAzimuthDeg": self.azimut_visee_deg,
                "antenna": self.antenne, "antennaLabel": self.libelle_antenne, "markedBy": self.marque_par,
                "markedT": int(self.marque_t_ms) if self.marque_t_ms is not None else None}

    def decrire(self) -> str:
        morceaux = [f"« {self.nom} »", f"{self.lat:.5f}, {self.lon:.5f}"]
        if self.alt_m is not None:
            morceaux.append(f"altitude {self.alt_m:.0f} m")
        morceaux.append(f"précision ± {self.precision_m:.1f} m" if self.precision_m is not None
                        else "précision inconnue")
        morceaux.append(f"antenne {decrire_antenne(self.antenne, self.libelle_antenne)}")
        if self.azimut_visee_deg is not None:
            morceaux.append(f"pointée au {self.azimut_visee_deg:.0f}°")
        if self.marque_t_ms:
            morceaux.append(f"marqué le {datetime.fromtimestamp(self.marque_t_ms / 1000):%d/%m à %H:%M}"
                            + (f" par {self.marque_par}" if self.marque_par else ""))
        return ", ".join(morceaux)


def decrire_antenne(antenne: dict[str, Any] | None, libelle: str | None) -> str:
    if not antenne:
        return libelle or "non indiquée"
    forme = "directive" if antenne.get("kind") == "directive" else "omni"
    details = [forme]
    if isinstance(antenne.get("gainDbi"), (int, float)):
        details.append(f"{antenne['gainDbi']:g} dBi")
    if forme == "directive" and isinstance(antenne.get("beamwidthDeg"), (int, float)):
        details.append(f"ouverture {antenne['beamwidthDeg']:g}°")
    resume = ", ".join(details)
    return f"{libelle} ({resume})" if libelle else resume


def nombre_ou_rien(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        return None
    return float(valeur)


def texte_ou_rien(valeur: Any) -> str | None:
    return valeur.strip() if isinstance(valeur, str) and valeur.strip() else None


def coordonnee(point: dict[str, Any], cle: str, limite: float) -> float:
    valeur = nombre_ou_rien(point.get(cle))
    if valeur is None or abs(valeur) > limite:
        raise PointIllisible(f"{cle} absente ou hors limites : {point.get(cle)!r}")
    return valeur


def point_depuis_protocole(point: dict[str, Any]) -> PointCapture:
    if not isinstance(point, dict):
        raise PointIllisible("le point n'est pas un objet")
    poste = texte_ou_rien(point.get("targetNodeId"))
    nom = texte_ou_rien(point.get("name"))
    if poste is None or nom is None:
        raise PointIllisible("targetNodeId ou name absent")
    antenne = point.get("antenna") if isinstance(point.get("antenna"), dict) else None
    return PointCapture(poste, nom, coordonnee(point, "lat", 90.0), coordonnee(point, "lon", 180.0),
                        nombre_ou_rien(point.get("altM")), nombre_ou_rien(point.get("accM")),
                        nombre_ou_rien(point.get("aimAzimuthDeg")), antenne, texte_ou_rien(point.get("antennaLabel")),
                        texte_ou_rien(point.get("markedBy")), nombre_ou_rien(point.get("markedT")))


def chemin_par_defaut(chemin_config: str | None, poste_id: str) -> Path:
    dossier = Path(chemin_config).resolve().parent if chemin_config else Path.cwd()
    return dossier / f"{PREFIXE_FICHIER}{poste_id}.json"


class MagasinPoint:
    def __init__(self, chemin: Path, poste_id: str) -> None:
        self.chemin = chemin
        self.poste_id = poste_id

    def lire(self) -> PointCapture | None:
        if not self.chemin.exists():
            return None
        try:
            point = point_depuis_protocole(json.loads(self.chemin.read_text(encoding="utf-8")))
        except (OSError, ValueError) as erreur:
            journal.warning("point de capture gardé illisible (%s), ignoré : %s", self.chemin, erreur)
            return None
        if point.poste_id != self.poste_id:
            journal.warning("point de capture gardé pour un autre poste (%s), ignoré", point.poste_id)
            return None
        return point

    def ecrire(self, point: PointCapture | None) -> None:
        if point is None:
            self.chemin.unlink(missing_ok=True)
            return
        provisoire = self.chemin.with_suffix(".tmp")
        provisoire.write_text(json.dumps(point.en_protocole(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(provisoire, self.chemin)


class PointDuPoste:
    def __init__(self, magasin: MagasinPoint, nom_poste: str) -> None:
        self.magasin = magasin
        self.nom_poste = nom_poste
        self.point = magasin.lire()

    @property
    def est_connu(self) -> bool:
        return self.point is not None

    @property
    def antenne(self) -> dict[str, Any] | None:
        return self.point.antenne if self.point else None

    def consigne_attente(self) -> str:
        return (f"En attente du point de capture : sur le téléphone, ouvrir Point de capture "
                f"et choisir « {self.nom_poste} »")

    def recevoir(self, contenu: Any) -> bool:
        if contenu is None:
            return self._effacer()
        point = point_depuis_protocole(contenu)
        if point.poste_id != self.magasin.poste_id:
            raise PointIllisible(f"point destiné à un autre poste : {point.poste_id}")
        if point == self.point:
            journal.debug("point de capture inchangé")
            return False
        self.point = point
        self.magasin.ecrire(point)
        journal.info("POINT DE CAPTURE reçu : %s (gardé dans %s)", point.decrire(), self.magasin.chemin.name)
        return True

    def _effacer(self) -> bool:
        if self.point is None:
            return False
        self.point = None
        self.magasin.ecrire(None)
        journal.warning("point de capture effacé depuis la carte. %s", self.consigne_attente())
        return True
