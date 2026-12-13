from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from largebande.analyse import analyse_en_protocole, nombre_fini
from largebande.protocole import RYTHMES_EMISSION, SIGNATURES, SOURCES_DISTANCE

TAILLE_MAX_LIGNE = 65_536
ECART_HORLOGE_MAX_MS = 10 * 60 * 1000
SNR_PAR_DEFAUT_DB = 15.0
PLANCHER_SUPPOSE_DB = -100.0
CONFIANCE_CONNUE_PAR_DEFAUT = 0.6
CONFIANCE_INCONNUE_PAR_DEFAUT = 0.3
LARGEUR_PAR_DEFAUT_HZ = 1_000_000.0
LARGEURS_PAR_SIGNATURE_HZ = {
    "dji": 10_000_000.0,
    "wifi": 20_000_000.0,
    "analog-video": 6_000_000.0,
    "elrs": 500_000.0,
    "crossfire": 250_000.0,
}
MULTIPLICATEURS = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}

CLES_FREQUENCE_HZ = ("freqHz", "freq_hz", "frequency_hz", "frequencyHz", "centerHz", "center_hz", "fc_hz")
CLES_FREQUENCE_KHZ = ("freq_khz", "frequency_khz", "freqKhz")
CLES_FREQUENCE_MHZ = ("freq_mhz", "frequency_mhz", "freqMhz", "frequencyMhz", "center_mhz", "centerMhz")
CLES_FREQUENCE_GHZ = ("freq_ghz", "frequency_ghz", "freqGhz")
CLES_FREQUENCE_LIBRE = ("freq", "frequency", "center", "center_freq", "fc", "f")
CLES_LARGEUR_HZ = ("bwHz", "bw_hz", "bandwidth_hz", "bandwidthHz", "width_hz", "span_hz")
CLES_LARGEUR_KHZ = ("bw_khz", "bandwidth_khz", "bwKhz")
CLES_LARGEUR_MHZ = ("bw_mhz", "bandwidth_mhz", "bwMhz", "width_mhz")
CLES_LARGEUR_LIBRE = ("bw", "bandwidth", "width", "span")
CLES_NIVEAU = ("rssiDb", "rssi_db", "rssi", "rssi_dbm", "power", "power_db", "power_dbm", "powerDbm", "level",
               "level_db", "level_dbm", "dbm", "db", "peak_db", "peak_dbm")
CLES_PLANCHER = ("noiseFloorDb", "noise_floor_db", "noise_floor", "noise", "noise_db", "noise_dbm", "floor")
CLES_SNR = ("snrDb", "snr_db", "snr")
CLES_NOM = ("signature", "type", "label", "name", "class", "kind", "protocol", "classification", "model_name")
CLES_CONFIANCE = ("confidence", "conf", "score", "probability", "prob")
CLES_PORTEE = ("rangeM", "range_m", "distanceM", "distance_m", "range", "distance")
CLES_PORTEE_SIGMA = ("rangeSigmaM", "range_sigma_m", "distanceSigmaM", "distance_sigma_m")
CLES_TEMPS = ("t", "time", "timestamp", "ts", "time_ms", "timestamp_ms", "epoch", "date")
CLES_SOURCE_DISTANCE = ("rangeSource", "range_source")
CLES_VITESSE_RADIALE = ("radialSpeedMs", "radial_speed_ms")
CLES_VITESSE_RADIALE_SIGMA = ("radialSpeedSigmaMs", "radial_speed_sigma_ms")
CLES_RYTHME = ("emission",)
CLES_CALIBRE = ("isCalibrated", "is_calibrated")
CLES_ANALYSE = ("analysis",)
CLES_RECOPIEES = {"mac": "mac", "ssid": "ssid", "uasId": "uasId", "uas_id": "uasId", "vendor": "vendor",
                  "model": "model"}

ALIAS_SIGNATURES = {
    "wi-fi": "wifi", "wlan": "wifi", "802.11": "wifi",
    "expresslrs": "elrs", "express-lrs": "elrs",
    "tbs-crossfire": "crossfire", "crsf": "crossfire",
    "analog": "analog-video", "analogue": "analog-video", "analog-fpv": "analog-video", "fpv-analog": "analog-video",
    "analogvideo": "analog-video", "video-analogique": "analog-video",
    "inconnu": "unknown", "unk": "unknown",
}
MOTS_DJI = ("dji", "ocusync", "lightbridge", "droneid")

MOTIF_VALEUR_UNITE = re.compile(r"^\s*([-+]?\d+(?:[.,]\d+)?(?:e[-+]?\d+)?)\s*([kmg]?hz)?\s*$", re.IGNORECASE)


class LigneIllisible(ValueError):
    pass


@dataclass(frozen=True)
class DetectionExterne:
    freq_hz: float
    largeur_hz: float
    niveau_db: float
    snr_db: float
    signature: str
    confiance: float
    indice: str | None
    t_local_ms: float
    supposes: tuple[str, ...]
    recopies: dict[str, str] = field(default_factory=dict)
    portee_m: float | None = None
    portee_sigma_m: float | None = None
    complements: dict[str, Any] = field(default_factory=dict)


def premiere_valeur(objet: dict[str, Any], cles: tuple[str, ...]) -> tuple[str, Any] | None:
    for cle in cles:
        if cle in objet and objet[cle] not in (None, ""):
            return cle, objet[cle]
    return None


def lire_nombre(valeur: Any, unite_par_defaut: str | None = None) -> tuple[float, str | None]:
    if isinstance(valeur, bool):
        raise LigneIllisible(f"nombre attendu, reçu {valeur!r}")
    if isinstance(valeur, (int, float)):
        nombre, unite = float(valeur), unite_par_defaut
    elif isinstance(valeur, str):
        trouve = MOTIF_VALEUR_UNITE.match(valeur)
        if not trouve:
            raise LigneIllisible(f"nombre illisible : {valeur!r}")
        nombre = float(trouve.group(1).replace(",", "."))
        unite = trouve.group(2).lower() if trouve.group(2) else unite_par_defaut
    else:
        raise LigneIllisible(f"nombre attendu, reçu {type(valeur).__name__}")
    if not math.isfinite(nombre):
        raise LigneIllisible(f"nombre non fini : {valeur!r}")
    return nombre, unite


def deviner_unite_frequence(nombre: float) -> str:
    if nombre < 100:
        return "ghz"
    if nombre < 100_000:
        return "mhz"
    return "hz"


def deviner_unite_largeur(nombre: float) -> str:
    return "mhz" if nombre < 1_000 else "hz"


def lire_grandeur(objet: dict[str, Any], groupes: tuple[tuple[tuple[str, ...], str | None], ...],
                  deviner) -> float | None:
    for cles, unite in groupes:
        trouve = premiere_valeur(objet, cles)
        if trouve is None:
            continue
        nombre, unite_lue = lire_nombre(trouve[1], unite)
        unite_finale = unite_lue or deviner(nombre)
        return nombre * MULTIPLICATEURS[unite_finale]
    return None


def lire_frequence(objet: dict[str, Any]) -> float:
    frequence = lire_grandeur(objet, ((CLES_FREQUENCE_HZ, "hz"), (CLES_FREQUENCE_KHZ, "khz"),
                                      (CLES_FREQUENCE_MHZ, "mhz"), (CLES_FREQUENCE_GHZ, "ghz"),
                                      (CLES_FREQUENCE_LIBRE, None)), deviner_unite_frequence)
    if frequence is None:
        raise LigneIllisible("fréquence absente (freqHz, freq, frequency, freq_mhz...)")
    if frequence <= 0:
        raise LigneIllisible(f"fréquence négative ou nulle : {frequence}")
    return frequence


def lire_largeur(objet: dict[str, Any]) -> float | None:
    largeur = lire_grandeur(objet, ((CLES_LARGEUR_HZ, "hz"), (CLES_LARGEUR_KHZ, "khz"), (CLES_LARGEUR_MHZ, "mhz"),
                                    (CLES_LARGEUR_LIBRE, None)), deviner_unite_largeur)
    return largeur if largeur is not None and largeur > 0 else None


def lire_simple(objet: dict[str, Any], cles: tuple[str, ...]) -> float | None:
    trouve = premiere_valeur(objet, cles)
    return lire_nombre(trouve[1])[0] if trouve else None


def normaliser_nom(texte: str) -> str:
    return re.sub(r"[\s_]+", "-", texte.strip().lower())


def signature_de(nom: str) -> str | None:
    normalise = normaliser_nom(nom)
    if normalise in SIGNATURES:
        return normalise
    if normalise in ALIAS_SIGNATURES:
        return ALIAS_SIGNATURES[normalise]
    if any(mot in normalise for mot in MOTS_DJI):
        return "dji"
    return None


def sans_enveloppe(objet: dict[str, Any]) -> dict[str, Any]:
    return {cle: valeur for cle, valeur in objet.items() if not (cle == "type" and valeur == "detection")}


def lire_nom(objet: dict[str, Any]) -> tuple[str, str | None]:
    trouve = premiere_valeur(sans_enveloppe(objet), CLES_NOM)
    indice_fourni = objet.get("hint") if isinstance(objet.get("hint"), str) else None
    if trouve is None:
        return "unknown", indice_fourni
    nom = str(trouve[1]).strip()
    signature = signature_de(nom)
    if signature is None:
        return "unknown", nom
    est_valeur_exacte = normaliser_nom(nom) == signature
    return signature, indice_fourni if est_valeur_exacte else (indice_fourni or nom)


def lire_confiance(objet: dict[str, Any]) -> float | None:
    valeur = lire_simple(objet, CLES_CONFIANCE)
    if valeur is None:
        return None
    if 1.0 < valeur <= 100.0:
        valeur /= 100.0
    return min(max(valeur, 0.0), 1.0)


def lire_instant(valeur: Any) -> float:
    if isinstance(valeur, str) and not MOTIF_VALEUR_UNITE.match(valeur):
        try:
            instant = datetime.fromisoformat(valeur.strip().replace("Z", "+00:00"))
        except ValueError as erreur:
            raise LigneIllisible(f"horodatage illisible : {valeur!r}") from erreur
        if instant.tzinfo is None:
            instant = instant.astimezone()
        return instant.astimezone(timezone.utc).timestamp() * 1000
    nombre, _ = lire_nombre(valeur)
    while nombre > 1e14:
        nombre /= 1000
    return nombre * 1000 if nombre < 1e11 else nombre


def lire_temps(objet: dict[str, Any], maintenant_ms: float) -> float | None:
    trouve = premiere_valeur(objet, CLES_TEMPS)
    if trouve is None:
        return None
    instant = lire_instant(trouve[1])
    return instant if abs(instant - maintenant_ms) <= ECART_HORLOGE_MAX_MS else None


def recopier(objet: dict[str, Any]) -> dict[str, str]:
    return {nom: str(objet[cle]) for cle, nom in CLES_RECOPIEES.items() if isinstance(objet.get(cle), (str, int))
            and str(objet[cle]).strip()}


def lire_positif(objet: dict[str, Any], cles: tuple[str, ...]) -> float | None:
    valeur = lire_simple(objet, cles)
    return valeur if valeur is not None and valeur > 0 else None


def premier_texte(objet: dict[str, Any], cles: tuple[str, ...], permis: set[str]) -> str | None:
    trouve = premiere_valeur(objet, cles)
    return trouve[1] if trouve and trouve[1] in permis else None


def lire_complements(objet: dict[str, Any], a_une_portee: bool) -> dict[str, Any]:
    complements: dict[str, Any] = {}
    source = premier_texte(objet, CLES_SOURCE_DISTANCE, SOURCES_DISTANCE)
    if source and a_une_portee:
        complements["rangeSource"] = source
    vitesse = premiere_valeur(objet, CLES_VITESSE_RADIALE)
    if vitesse and nombre_fini(vitesse[1]) is not None:
        complements["radialSpeedMs"] = round(vitesse[1], 1)
        sigma = premiere_valeur(objet, CLES_VITESSE_RADIALE_SIGMA)
        if sigma and nombre_fini(sigma[1]) is not None and sigma[1] >= 0:
            complements["radialSpeedSigmaMs"] = round(sigma[1], 1)
    rythme = premier_texte(objet, CLES_RYTHME, RYTHMES_EMISSION)
    if rythme:
        complements["emission"] = rythme
    calibre = premiere_valeur(objet, CLES_CALIBRE)
    if calibre and isinstance(calibre[1], bool):
        complements["isCalibrated"] = calibre[1]
    analyse = analyse_en_protocole((premiere_valeur(objet, CLES_ANALYSE) or (None, None))[1])
    if analyse is not None:
        complements["analysis"] = analyse
    return complements


def convertir_objet(objet: dict[str, Any], maintenant_ms: float) -> DetectionExterne:
    supposes: list[str] = []
    frequence = lire_frequence(objet)
    signature, indice = lire_nom(objet)
    largeur = lire_largeur(objet)
    if largeur is None:
        largeur = LARGEURS_PAR_SIGNATURE_HZ.get(signature, LARGEUR_PAR_DEFAUT_HZ)
        supposes.append("bwHz")
    niveau = lire_simple(objet, CLES_NIVEAU)
    plancher = lire_simple(objet, CLES_PLANCHER)
    snr = lire_simple(objet, CLES_SNR)
    if snr is None and niveau is not None and plancher is not None:
        snr = niveau - plancher
    if snr is None:
        snr = SNR_PAR_DEFAUT_DB
        supposes.append("snrDb")
    if niveau is None:
        niveau = (plancher if plancher is not None else PLANCHER_SUPPOSE_DB) + snr
        supposes.append("rssiDb")
    confiance = lire_confiance(objet)
    if confiance is None:
        confiance = CONFIANCE_INCONNUE_PAR_DEFAUT if signature == "unknown" else CONFIANCE_CONNUE_PAR_DEFAUT
        supposes.append("confidence")
    instant = lire_temps(objet, maintenant_ms)
    if instant is None:
        instant = maintenant_ms
        supposes.append("t")
    portee = lire_positif(objet, CLES_PORTEE)
    return DetectionExterne(frequence, largeur, niveau, snr, signature, round(confiance, 2), indice, instant,
                            tuple(supposes), recopier(objet), portee,
                            lire_positif(objet, CLES_PORTEE_SIGMA) if portee is not None else None,
                            lire_complements(objet, portee is not None))


def objets_de_ligne(ligne: str) -> list[dict[str, Any]]:
    if len(ligne) > TAILLE_MAX_LIGNE:
        raise LigneIllisible(f"ligne trop longue ({len(ligne)} caractères)")
    try:
        contenu = json.loads(ligne)
    except ValueError as erreur:
        raise LigneIllisible(f"JSON illisible ({erreur.msg})") from erreur
    if isinstance(contenu, dict):
        return [contenu]
    if isinstance(contenu, list) and contenu and all(isinstance(element, dict) for element in contenu):
        return contenu
    raise LigneIllisible("un objet JSON (ou une liste d'objets) est attendu")


def convertir_ligne(ligne: str, maintenant_ms: float) -> list[DetectionExterne]:
    return [convertir_objet(objet, maintenant_ms) for objet in objets_de_ligne(ligne)]


def en_detection(noeud_id: str, t_serveur_ms: int, detection: DetectionExterne) -> dict[str, Any]:
    message = {
        "type": "detection", "nodeId": noeud_id, "t": t_serveur_ms,
        "freqHz": int(round(detection.freq_hz)), "bwHz": int(round(detection.largeur_hz)),
        "rssiDb": round(detection.niveau_db, 1), "snrDb": round(detection.snr_db, 1),
        "signature": detection.signature, "confidence": detection.confiance, "source": "sdr",
        "external": True,
    }
    if detection.indice:
        message["hint"] = detection.indice[:120]
    if detection.supposes:
        message["assumed"] = list(detection.supposes)
    if detection.portee_m is not None:
        message["rangeM"] = round(detection.portee_m, 1)
    if detection.portee_sigma_m is not None:
        message["rangeSigmaM"] = round(detection.portee_sigma_m, 1)
    message.update(detection.recopies)
    message.update(detection.complements)
    return message
