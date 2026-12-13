from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .link_budget import BANDS, RECEIVERS, dynamic_range_m, thermal_range_m
from .processing import drone_score, eca, process_periodic
from .scenario import Clutter, Link, Receiver, Rotors, Scenario, Target, body_doppler_hz, simulate
from .study import blade_threshold_hz, calibrate_background, contrast_db, default_scenario, run_cw
from .waveforms import chirp, periodic

INK = "#1d2a1f"
ACCENT = "#c2127a"
WATER = "#2f6f96"
CONTOUR = "#b06a3a"
FOREST = "#3c6e3a"

plt.rcParams.update({"font.size": 9, "axes.edgecolor": INK, "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False})


def show_spectrogram(axis, result, title: str, floor_db: float) -> None:
    spec = result.spectrogram
    image = 10 * np.log10(spec.power + 1e-30)
    axis.pcolormesh(spec.times_s, spec.freqs_hz, image, shading="auto", cmap="magma", vmin=floor_db, vmax=floor_db + 50)
    hits = np.argwhere(result.detections)
    if hits.size:
        axis.scatter(spec.times_s[hits[:, 1]], spec.freqs_hz[hits[:, 0]], s=1.5, c="#7fe0ff", linewidths=0)
    axis.set_title(title, fontsize=9)
    axis.set_ylim(-1500, 1500)
    axis.set_xlabel("temps (s)")


def cw_scenes(out: Path, duration_s: float = 1.5) -> dict:
    base = default_scenario()
    background = calibrate_background(base, 1.0)
    scenes = {
        "Scène vide": replace(base, target=None),
        "Personne qui marche (1,5 m/s)": replace(base, target=Target(echo_db=-55.0, radial_speed_mps=1.5, rotors=None)),
        "Drone stationnaire (hélices seules)": replace(base, target=Target(echo_db=-70.0, radial_speed_mps=0.0)),
        "Drone en approche (4 m/s)": replace(base, target=Target(echo_db=-70.0, radial_speed_mps=-4.0)),
    }
    figure, axes = plt.subplots(1, 4, figsize=(13, 3.4), sharey=True)
    scores = {}
    floor = None
    for axis, (title, scenario) in zip(axes, scenes.items()):
        _, result = run_cw(scenario, duration_s, background=background)
        threshold = blade_threshold_hz(scenario) if scenario.target else blade_threshold_hz(replace(base))
        score = drone_score(result.spectrogram, result.detections, threshold)
        scores[title] = score
        if floor is None:
            floor = float(np.median(10 * np.log10(result.spectrogram.power + 1e-30))) - 5
        show_spectrogram(axis, result, f"{title}\nscore drone {score.score:.2f}", floor)
    axes[0].set_ylabel("Doppler (Hz), mode enveloppe")
    figure.suptitle("Bistatique CW 2,44 GHz, HackRF TX, récepteur 8 bits, écho à -70 dB du trajet direct", fontsize=10)
    figure.tight_layout()
    figure.savefig(out / "cw_spectrogrammes.png", dpi=130)
    plt.close(figure)
    return scores


def collapse_curves(out: Path, levels: list[float] | None = None) -> dict:
    levels = levels or [-50, -60, -70, -80, -85, -90, -95, -100, -110]
    base = default_scenario()
    cases = {
        "enveloppe, 8 bits (HackRF, RTL-SDR)": (8, "envelope", 0.5),
        "enveloppe, 14 bits (RSA306B)": (14, "envelope", 0.5),
        "cohérent, sans bruit de phase (horloge commune)": (14, "coherent", 0.0),
        "cohérent, deux horloges libres": (14, "coherent", 0.5),
    }
    curves = {}
    figure, axis = plt.subplots(figsize=(7, 4))
    colors = [ACCENT, WATER, FOREST, CONTOUR]
    for color, (label, (bits, mode, noise)) in zip(colors, cases.items()):
        scenario = replace(base, receiver=replace(base.receiver, adc_bits=bits), link=replace(base.link, phase_noise_rad_per_sqrt_s=noise))
        background = calibrate_background(scenario, 0.6, mode)
        _, empty = run_cw(replace(scenario, target=None), 0.6, mode, background)
        values = []
        for level in levels:
            with_target = replace(scenario, target=replace(scenario.target, echo_db=level))
            _, result = run_cw(with_target, 0.6, mode, background)
            values.append(contrast_db(result, empty, with_target))
        curves[label] = values
        axis.plot(levels, values, marker="o", color=color, label=label)
    axis.axhline(13, color=INK, linestyle="--", linewidth=0.8)
    axis.text(levels[-1], 14, "seuil de détection 13 dB", ha="right", fontsize=8)
    axis.set_xlabel("écho drone / trajet direct (dB)")
    axis.set_ylabel("contraste dans la bande Doppler (dB)")
    axis.set_title("Où la détection s'effondre (bruit -65 dB du direct sur 2 MHz)", fontsize=10)
    axis.legend(fontsize=7, frameon=False)
    figure.tight_layout()
    figure.savefig(out / "effondrement.png", dpi=130)
    plt.close(figure)
    return {"niveaux_db": levels, "courbes": curves}


def range_doppler(out: Path) -> dict:
    fs = 10e6
    waveform = chirp(fs, 8e6, 1000)
    scenario = Scenario(
        link=Link(sample_rate_hz=fs, frequency_offset_hz=7300.0, sample_rate_error_ppm=2.0),
        receiver=Receiver(adc_bits=14, noise_db=-60.0),
        target=Target(echo_db=-75.0, extra_path_m=120.0, radial_speed_mps=4.0, rotors=Rotors()),
        clutter=[Clutter(30.0, -25.0), Clutter(90.0, -35.0, 2.0), Clutter(240.0, -40.0, 3.0)],
    )
    received = simulate(scenario, periodic(waveform, 2000))
    result = process_periodic(received, waveform, fs)
    image = 10 * np.log10(result.power + 1e-30)
    floor = float(np.median(image))
    figure, axis = plt.subplots(figsize=(7, 4))
    mesh = axis.pcolormesh(result.delays_m, result.dopplers_hz, image, shading="auto", cmap="magma", vmin=floor, vmax=floor + 45)
    hits = np.argwhere(result.detections)
    if hits.size:
        axis.scatter(result.delays_m[hits[:, 1]], result.dopplers_hz[hits[:, 0]], s=4, facecolors="none", edgecolors="#7fe0ff", linewidths=0.6)
    axis.set_ylim(-1500, 1500)
    axis.set_xlabel("excès de trajet bistatique (m), 1 case = 30 m à 10 Méch/s")
    axis.set_ylabel("Doppler (Hz)")
    axis.set_title(f"Chirp 8 MHz périodique, décalage estimé {result.frequency_offset_hz:.0f} Hz (vrai 7300, modulo {fs / waveform.size:.0f} Hz), dérive 2 ppm corrigée", fontsize=9)
    figure.colorbar(mesh, ax=axis, label="dB")
    figure.tight_layout()
    figure.savefig(out / "distance_doppler.png", dpi=130)
    plt.close(figure)
    expected = body_doppler_hz(4.0, scenario.wavelength_m)
    row = int(np.argmin(np.abs(result.dopplers_hz - expected)))
    column = int(np.argmin(np.abs(result.delays_m - 120.0)))
    return {"decalage_estime_hz": result.frequency_offset_hz, "decalage_vrai_hz": scenario.link.frequency_offset_hz, "ambiguite_hz": fs / waveform.size, "snr_cible_db": float(image[row, column] - floor)}


def two_channel_cancellation(out: Path) -> dict:
    rng = np.random.default_rng(3)
    n = 1 << 16
    illuminator = (rng.normal(size=n) + 1j * rng.normal(size=n)) / np.sqrt(2)
    reference = illuminator + 1e-3 * (rng.normal(size=n) + 1j * rng.normal(size=n))
    multipath = 0.3 * np.roll(illuminator, 3) + 0.1 * np.roll(illuminator, 7)
    t = np.arange(n)
    echo = 1e-4 * np.roll(illuminator, 5) * np.exp(2j * np.pi * 0.01 * t)
    surveillance = illuminator + multipath + echo + 1e-5 * (rng.normal(size=n) + 1j * rng.normal(size=n))
    residual = eca(surveillance, reference, taps=12)
    before = float(np.mean(np.abs(surveillance) ** 2))
    after = float(np.mean(np.abs(residual) ** 2))
    figure, axis = plt.subplots(figsize=(7, 3))
    freqs = np.fft.fftshift(np.fft.fftfreq(4096))
    for data, label, color in ((surveillance, "voie surveillance brute", CONTOUR), (residual, "après ECA (12 retards)", ACCENT)):
        segments = data[: n // 4096 * 4096].reshape(-1, 4096)
        spectrum = np.fft.fftshift(np.mean(np.abs(np.fft.fft(segments, axis=1)) ** 2, axis=0))
        axis.plot(freqs, 10 * np.log10(spectrum), color=color, linewidth=0.8, label=label)
    axis.set_xlabel("fréquence normalisée")
    axis.set_ylabel("dB")
    axis.set_title(f"Annulation du trajet direct avec voie de référence : {10 * np.log10(before / after):.0f} dB", fontsize=10)
    axis.legend(frameon=False, fontsize=8)
    figure.tight_layout()
    figure.savefig(out / "annulation_eca.png", dpi=130)
    plt.close(figure)
    return {"annulation_db": 10 * np.log10(before / after)}


def budget(out: Path) -> dict:
    separations = np.linspace(1, 30, 60)
    figure, axis = plt.subplots(figsize=(7, 4))
    band = BANDS[1]
    for receiver, color in zip(RECEIVERS[:2], (ACCENT, WATER)):
        thermal = thermal_range_m(band, receiver, 0.1)
        for isolation, style in ((10.0, ":"), (30.0, "-")):
            ranges = [min(thermal, dynamic_range_m(band.rcs_m2, d, isolation, receiver.usable_dynamic_db)) for d in separations]
            axis.plot(separations, ranges, linestyle=style, color=color, label=f"{receiver.name}, isolation {isolation:.0f} dB")
    axis.set_xlabel("écart entre antennes TX et RX (m)")
    axis.set_ylabel("portée de détection (m)")
    axis.set_title("2,44 GHz, SER 0,01 m², 14 dBm PIRE : la dynamique limite, pas le bruit", fontsize=10)
    axis.legend(frameon=False, fontsize=7)
    figure.tight_layout()
    figure.savefig(out / "bilan_portee.png", dpi=130)
    plt.close(figure)
    return {}


def all_figures(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    return {
        "cw": {k: vars(v) for k, v in cw_scenes(out).items()},
        "effondrement": collapse_curves(out),
        "distance_doppler": range_doppler(out),
        "eca": two_channel_cancellation(out),
        "bilan": budget(out),
    }
