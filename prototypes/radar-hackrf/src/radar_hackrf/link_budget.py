from dataclasses import dataclass

import numpy as np

SPEED_OF_LIGHT = 299_792_458.0
THERMAL_DBM_PER_HZ = -174.0


@dataclass(frozen=True)
class Band:
    name: str
    carrier_hz: float
    hackrf_dbm: float
    legal_eirp_dbm: float
    antenna_dbi: float
    rcs_m2: float


BANDS = (
    Band("868 MHz", 868e6, 10.0, 16.2, 8.0, 0.005),
    Band("2,4 GHz", 2.44e9, 13.0, 14.0, 12.0, 0.01),
    Band("5,8 GHz", 5.8e9, -5.0, 14.0, 14.0, 0.02),
)


@dataclass(frozen=True)
class Receiver:
    name: str
    noise_figure_db: float
    usable_dynamic_db: float


RECEIVERS = (
    Receiver("HackRF (8 bits)", 12.0, 65.0),
    Receiver("RSA306B (14 bits)", 13.0, 80.0),
    Receiver("RTL-SDR (8 bits)", 7.0, 60.0),
)


def eirp_dbm(band: Band) -> float:
    return min(band.hackrf_dbm + band.antenna_dbi, band.legal_eirp_dbm)


def thermal_range_m(band: Band, receiver: Receiver, integration_s: float, rcs_m2: float | None = None, snr_db: float = 13.0) -> float:
    rcs = band.rcs_m2 if rcs_m2 is None else rcs_m2
    wavelength = SPEED_OF_LIGHT / band.carrier_hz
    noise_dbm = THERMAL_DBM_PER_HZ + receiver.noise_figure_db - 10 * np.log10(integration_s)
    numerator_db = eirp_dbm(band) + band.antenna_dbi + 20 * np.log10(wavelength) + 10 * np.log10(rcs) - 30 * np.log10(4 * np.pi)
    return float(10 ** ((numerator_db - noise_dbm - snr_db) / 40))


def echo_to_direct_db(range_m: float, rcs_m2: float, separation_m: float, isolation_db: float) -> float:
    return float(10 * np.log10(rcs_m2) + 20 * np.log10(separation_m) - 10 * np.log10(4 * np.pi) - 40 * np.log10(range_m) + isolation_db)


def dynamic_range_m(rcs_m2: float, separation_m: float, isolation_db: float, usable_dynamic_db: float) -> float:
    exponent = 10 * np.log10(rcs_m2) + 20 * np.log10(separation_m) - 10 * np.log10(4 * np.pi) + isolation_db + usable_dynamic_db
    return float(10 ** (exponent / 40))


def detection_range_m(band: Band, receiver: Receiver, integration_s: float, separation_m: float, isolation_db: float) -> float:
    return min(
        thermal_range_m(band, receiver, integration_s),
        dynamic_range_m(band.rcs_m2, separation_m, isolation_db, receiver.usable_dynamic_db),
    )


def table(integration_s: float = 0.1, separations_m: tuple[float, ...] = (2.0, 10.0), isolation_db: float = 20.0) -> list[dict]:
    rows = []
    for band in BANDS:
        for receiver in RECEIVERS:
            if receiver.name.startswith("RTL") and band.carrier_hz > 1.75e9:
                continue
            row = {
                "bande": band.name,
                "recepteur": receiver.name,
                "pire_dbm": round(eirp_dbm(band), 1),
                "portee_thermique_m": round(thermal_range_m(band, receiver, integration_s)),
            }
            for separation in separations_m:
                row[f"portee_dynamique_{separation:g}m"] = round(dynamic_range_m(band.rcs_m2, separation, isolation_db, receiver.usable_dynamic_db))
            rows.append(row)
    return rows
