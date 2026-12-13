from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SEPARATEURS = re.compile(r"[;,\s]+")
INTERVALLE_ANNONCE_S = 10.0


class PositionIllisible(ValueError):
    pass


@dataclass(frozen=True)
class PositionFixe:
    lat: float
    lon: float
    alt_m: float | None = None
    azimut_deg: float | None = None

    def decrire(self) -> str:
        morceaux = [f"{self.lat:.5f}, {self.lon:.5f}"]
        if self.alt_m is not None:
            morceaux.append(f"altitude {self.alt_m:.0f} m")
        if self.azimut_deg is not None:
            morceaux.append(f"antenne pointée au {self.azimut_deg:.0f}°")
        return ", ".join(morceaux)

    def en_pose(self, noeud_id: str, t_ms: int) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "pose", "nodeId": noeud_id, "t": t_ms, "lat": self.lat, "lon": self.lon}
        if self.alt_m is not None:
            message["altM"] = self.alt_m
        if self.azimut_deg is not None:
            message["headingDeg"] = self.azimut_deg
            message["aimAzimuthDeg"] = self.azimut_deg
        return message


def lire_coordonnees(texte: str) -> tuple[float, float]:
    morceaux = [morceau for morceau in SEPARATEURS.split(texte.strip()) if morceau]
    if len(morceaux) != 2:
        raise PositionIllisible(f"position illisible : {texte!r} (attendu « latitude, longitude » en degrés "
                                f"décimaux avec un point, ex. 48.81019, 7.83826)")
    try:
        lat, lon = float(morceaux[0]), float(morceaux[1])
    except ValueError as erreur:
        raise PositionIllisible(f"position illisible : {texte!r} (nombres attendus)") from erreur
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise PositionIllisible(f"position hors du globe : latitude {lat}, longitude {lon}")
    return lat, lon


def position_fixe(texte: str, alt_m: float | None, azimut_deg: float | None) -> PositionFixe | None:
    if not texte.strip():
        return None
    lat, lon = lire_coordonnees(texte)
    return PositionFixe(lat, lon, alt_m, azimut_deg % 360 if azimut_deg is not None else None)
