from __future__ import annotations

import math
from typing import Any

from largebande.protocole import FAMILLES_SIGNAL

SIGNATURE_PAR_FAMILLE = {
    "dji-ocusync": "dji",
    "wifi": "wifi",
    "analog-video": "analog-video",
    "fhss-chirp": "elrs",
    "fhss-fsk": "unknown",
    "ofdm": "unknown",
}

CHAMPS_NOMBRES = {
    "occupied_bw_hz": "occupiedBwHz", "subcarrier_hz": "subcarrierHz", "symbol_us": "symbolUs",
    "cp_ratio": "cpRatio", "duty_cycle": "dutyCycle", "burst_ms": "burstMs", "burst_period_ms": "burstPeriodMs",
    "hop_rate_hz": "hopRateHz", "papr_db": "paprDb", "sample_rate_hz": "sampleRateHz", "duration_ms": "durationMs",
}
CHAMPS_TEXTES = {"modulation": "modulation", "video_standard": "videoStandard", "channel": "channel",
                 "capture": "captureId"}
LONGUEUR_LABEL_MAX = 200
PREUVES_MAX = 8
LONGUEUR_PREUVE_MAX = 160
SEUIL_SECONDES_EN_MS = 1e11


def nombre_fini(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        return None
    return float(valeur)


def famille_normalisee(valeur: Any) -> str:
    texte = str(valeur or "").strip().lower().replace("_", "-")
    return texte if texte in FAMILLES_SIGNAL else "unknown"


def instant_en_ms(valeur: Any) -> float | None:
    instant = nombre_fini(valeur)
    if instant is None:
        return None
    return instant if instant > SEUIL_SECONDES_EN_MS else instant * 1000


def lire_champ(brute: dict[str, Any], snake: str, camel: str) -> Any:
    return brute[camel] if camel in brute else brute.get(snake)


def analyse_en_protocole(brute: Any) -> dict[str, Any] | None:
    if not isinstance(brute, dict):
        return None
    instant = instant_en_ms(brute.get("t"))
    label = brute.get("label")
    if instant is None or not isinstance(label, str) or not label.strip():
        return None
    confiance = nombre_fini(brute.get("confidence"))
    analyse: dict[str, Any] = {
        "t": int(round(instant)),
        "family": famille_normalisee(brute.get("family")),
        "label": label.strip()[:LONGUEUR_LABEL_MAX],
        "confidence": round(min(max(confiance or 0.0, 0.0), 1.0), 2),
    }
    for snake, camel in CHAMPS_NOMBRES.items():
        valeur = lire_champ(brute, snake, camel)
        if valeur is None or nombre_fini(valeur) is not None:
            analyse[camel] = nombre_fini(valeur)
    for snake, camel in CHAMPS_TEXTES.items():
        valeur = lire_champ(brute, snake, camel)
        analyse[camel] = str(valeur) if isinstance(valeur, (str, int)) and str(valeur).strip() else None
    preuves = brute.get("evidence")
    if isinstance(preuves, list):
        analyse["evidence"] = [str(preuve)[:LONGUEUR_PREUVE_MAX] for preuve in preuves[:PREUVES_MAX]
                               if isinstance(preuve, str) and preuve.strip()]
    return analyse


def signature_de_l_analyse(analyse: dict[str, Any] | None) -> str | None:
    if analyse is None:
        return None
    return SIGNATURE_PAR_FAMILLE.get(analyse["family"])


def en_mhz(valeur_hz: float) -> str:
    mhz = valeur_hz / 1e6
    if mhz >= 10 or float(mhz).is_integer():
        return f"{mhz:.0f} MHz"
    return f"{mhz:.1f} MHz".replace(".", ",")


def en_khz(valeur_hz: float) -> str:
    return f"{valeur_hz / 1e3:.0f} kHz"


def nature_du_signal(analyse: dict[str, Any] | None) -> str | None:
    if analyse is None:
        return None
    famille = analyse["family"]
    sous_porteuse = analyse.get("subcarrierHz")
    ofdm = f"OFDM {en_khz(sous_porteuse)}" if sous_porteuse else "OFDM"
    sauts = analyse.get("hopRateHz")
    rythme = f", {sauts:.0f} sauts/s" if sauts else ""
    standard = analyse.get("videoStandard")
    phrases = {
        "dji-ocusync": f"{ofdm} de type DJI OcuSync",
        "wifi": "Wi-Fi",
        "analog-video": f"vidéo analogique {standard}" if standard else "vidéo analogique",
        "fhss-chirp": f"chirp à sauts de fréquence{rythme}",
        "fhss-fsk": f"FSK à sauts de fréquence{rythme}",
        "ofdm": ofdm,
    }
    return phrases.get(famille)
