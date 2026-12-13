from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Callable

from largebande.analyse import instant_en_ms, nombre_fini
from largebande.flux_spectre import cases_reduites, nom_de_bande, repere, reperes_limites

ECART_DE_COUPURE_EN_PAS = 4.0
POINTS_MIN = 8
CENTILE_PLANCHER = 0.2

Etiqueter = Callable[[dict[str, Any]], str]


@dataclass(frozen=True)
class Segment:
    debut: int
    fin: int
    bas_hz: float
    haut_hz: float

    def contient(self, frequence_hz: float) -> bool:
        return self.bas_hz <= frequence_hz <= self.haut_hz


def segments_de(frequences: list[float]) -> list[Segment]:
    pas = [b - a for a, b in zip(frequences, frequences[1:]) if b > a]
    if not pas:
        return []
    pas_median = statistics.median(pas)
    coupures = [i for i in range(1, len(frequences))
                if frequences[i] - frequences[i - 1] > ECART_DE_COUPURE_EN_PAS * pas_median]
    bornes = [0, *coupures, len(frequences)]
    return [Segment(debut, fin, frequences[debut], frequences[fin - 1])
            for debut, fin in zip(bornes, bornes[1:]) if fin - debut >= POINTS_MIN]


def colonne(spectre: dict[str, Any], cle: str, longueur: int) -> list[float | None]:
    valeurs = spectre.get(cle)
    if not isinstance(valeurs, list) or len(valeurs) < longueur:
        return [None] * longueur
    return [nombre_fini(valeur) for valeur in valeurs[:longueur]]


def emetteurs_visibles(spectre: dict[str, Any]) -> list[dict[str, Any]]:
    return [emetteur for emetteur in spectre.get("emitters") or []
            if isinstance(emetteur, dict) and not emetteur.get("stale")
            and nombre_fini(emetteur.get("f_center_hz")) is not None]


def spectres_par_bande(spectre: dict[str, Any], etiqueter: Etiqueter) -> list[dict[str, Any]]:
    frequences = [nombre_fini(valeur) for valeur in spectre.get("f_hz") or []]
    if len(frequences) < POINTS_MIN or any(frequence is None for frequence in frequences):
        return []
    niveaux = colonne(spectre, "p_dbm", len(frequences))
    references = colonne(spectre, "ref_dbm", len(frequences))
    emetteurs = emetteurs_visibles(spectre)
    messages = []
    for segment in segments_de(frequences):
        message = message_de_segment(spectre, segment, niveaux, references)
        if message is None:
            continue
        message["marks"] = reperes_limites(
            repere(emetteur["f_center_hz"], nombre_fini(emetteur.get("bw_hz")), etiqueter(emetteur))
            for emetteur in emetteurs if segment.contient(float(emetteur["f_center_hz"])))
        messages.append(message)
    return messages


def message_de_segment(spectre: dict[str, Any], segment: Segment, niveaux: list[float | None],
                       references: list[float | None]) -> dict[str, Any] | None:
    tranche = niveaux[segment.debut:segment.fin]
    refs = references[segment.debut:segment.fin]
    connus = [valeur for valeur in tranche if valeur is not None]
    if len(connus) < POINTS_MIN:
        return None
    plus_bas = min(connus)
    cases = cases_reduites([valeur if valeur is not None else (ref if ref is not None else plus_bas)
                            for valeur, ref in zip(tranche, refs)])
    refs_connues = [ref for ref in refs if ref is not None]
    plancher = (statistics.median(refs_connues) if refs_connues
                else sorted(connus)[int(CENTILE_PLANCHER * (len(connus) - 1))])
    pas_hz = nombre_fini(spectre.get("bin_hz")) or (segment.haut_hz - segment.bas_hz) / max(1, len(tranche) - 1)
    bas_hz, haut_hz = segment.bas_hz - pas_hz / 2, segment.haut_hz + pas_hz / 2
    message: dict[str, Any] = {
        "type": "spectrum", "t": instant_en_ms(spectre.get("t")),
        "centerHz": int(round((bas_hz + haut_hz) / 2)), "spanHz": int(round(haut_hz - bas_hz)),
        "binsDb": cases, "noiseFloorDb": round(plancher, 1), "band": nom_de_bande(bas_hz, haut_hz),
    }
    rbw = nombre_fini(spectre.get("rbw_hz"))
    if rbw is not None:
        message["rbwHz"] = round(rbw, 1)
    return message
