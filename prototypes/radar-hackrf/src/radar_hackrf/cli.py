import argparse
import json
from pathlib import Path

import numpy as np

from . import plan
from .iq_io import read_iq, write_iq
from .link_budget import table
from .processing import (
    background_profile,
    barrier,
    drone_score,
    process_cw,
    process_periodic,
    resample_to,
    self_ambiguity,
    tone_report,
)
from .waveforms import chirp, cw, periodic, prn

DEFAULT_OUT = Path("sorties")


def command_simulate(args: argparse.Namespace) -> None:
    from .figures import all_figures

    results = all_figures(Path(args.sortie))
    (Path(args.sortie) / "resultats.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=float))
    print(json.dumps(results, indent=2, ensure_ascii=False, default=float))


def command_budget(args: argparse.Namespace) -> None:
    for row in table(args.integration):
        print(row)


def command_waveform(args: argparse.Namespace) -> None:
    if args.type == "cw":
        samples = cw(args.fs, args.duree, args.decalage)
    elif args.type == "chirp":
        samples = periodic(chirp(args.fs, args.bande, args.periode), args.repetitions)
    else:
        samples = periodic(prn(args.periode, args.bande / args.fs if args.bande else 0.8), args.repetitions)
    Path(args.sortie).parent.mkdir(parents=True, exist_ok=True)
    write_iq(args.sortie, samples, "cs8")
    print(f"{args.sortie} : {samples.size} échantillons, {samples.size / args.fs:.3f} s à {args.fs / 1e6:g} Méch/s")


def load(args: argparse.Namespace):
    capture = read_iq(args.fichier, args.format, args.max_echantillons)
    rate = args.fs or capture.sample_rate_hz
    if rate is None:
        raise SystemExit("fréquence d'échantillonnage inconnue : préciser --fs")
    return capture.samples, float(rate)


def command_analyze(args: argparse.Namespace) -> None:
    samples, rate = load(args)
    out = Path(args.sortie)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(args.fichier).stem
    report = {"fichier": str(args.fichier), "fs_hz": rate, "duree_s": samples.size / rate}
    report.update(tone_report(samples, rate))
    if args.mode == "couplage":
        processed = process_cw(samples, rate, mode="envelope")
        report["annulation_statique_db"] = processed.cancellation_db
    elif args.mode == "cw":
        background = np.load(args.fond) if args.fond else None
        processed = process_cw(samples, rate, mode=args.traitement, background=background)
        if args.enregistrer_fond:
            np.save(args.enregistrer_fond, background_profile(processed.spectrogram))
            report["fond"] = args.enregistrer_fond
        score = drone_score(processed.spectrogram, processed.detections, args.seuil_helices)
        report.update({"annulation_statique_db": processed.cancellation_db, "score_drone": vars(score)})
        save_spectrogram(processed, out / f"{stem}_doppler.png", f"{stem} : score {score.score:.2f}")
    elif args.mode == "barriere":
        result = barrier(samples, rate)
        report["alarmes_s"] = alarm_intervals(result.times_s, result.alarms)
        save_barrier(result, out / f"{stem}_barriere.png", stem)
    elif args.mode == "periodique":
        waveform_file = read_iq(args.forme, "cs8").samples
        waveform = waveform_file[: args.periode]
        tx_rate = args.fs_tx or rate
        aligned = resample_to(samples, rate, tx_rate)
        result = process_periodic(aligned, waveform, tx_rate, blind_cells=args.cases_aveugles)
        report.update({"decalage_frequence_hz": result.frequency_offset_hz, "detections": int(result.detections.sum()), "cibles": strongest_cells(result)})
        save_map(result.power, result.delays_m, result.dopplers_hz, result.detections, out / f"{stem}_distance_doppler.png", stem)
    elif args.mode == "passif":
        result = self_ambiguity(samples, rate)
        report.update({"detections": int(result.detections.sum()), "cibles": strongest_cells(result)})
        save_map(result.power, result.delays_m, result.dopplers_hz, result.detections, out / f"{stem}_passif.png", stem)
    (out / f"{stem}_rapport.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=float))
    print(json.dumps(report, indent=2, ensure_ascii=False, default=float))


def strongest_cells(result, count: int = 5) -> list[dict]:
    rows, cols = np.nonzero(result.detections)
    order = np.argsort(result.power[rows, cols])[::-1][:count]
    return [{"exces_trajet_m": round(float(result.delays_m[cols[i]]), 1), "doppler_hz": round(float(result.dopplers_hz[rows[i]]), 1)} for i in order]


def alarm_intervals(times: np.ndarray, alarms: np.ndarray) -> list[list[float]]:
    edges = np.diff(np.concatenate([[0], alarms.astype(int), [0]]))
    starts = np.flatnonzero(edges == 1)
    stops = np.flatnonzero(edges == -1) - 1
    return [[round(float(times[a]), 2), round(float(times[b]), 2)] for a, b in zip(starts, stops)]


def save_spectrogram(processed, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    spec = processed.spectrogram
    image = 10 * np.log10(spec.power + 1e-30)
    floor = float(np.median(image))
    figure, axis = plt.subplots(figsize=(9, 4))
    axis.pcolormesh(spec.times_s, spec.freqs_hz, image, shading="auto", cmap="magma", vmin=floor - 5, vmax=floor + 45)
    hits = np.argwhere(processed.detections)
    if hits.size:
        axis.scatter(spec.times_s[hits[:, 1]], spec.freqs_hz[hits[:, 0]], s=1.5, c="#7fe0ff", linewidths=0)
    axis.set_xlabel("temps (s)")
    axis.set_ylabel("Doppler (Hz)")
    axis.set_title(title)
    figure.tight_layout()
    figure.savefig(path, dpi=120)
    plt.close(figure)


def save_barrier(result, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(2, 1, figsize=(9, 4), sharex=True)
    axes[0].plot(result.times_s, result.amplitude_db, linewidth=0.7)
    axes[0].set_ylabel("niveau (dB)")
    axes[1].plot(result.times_s, result.fluctuation, linewidth=0.7)
    axes[1].fill_between(result.times_s, 0, result.fluctuation.max(), where=result.alarms, alpha=0.3, color="#c2127a")
    axes[1].set_ylabel("fluctuation / médiane")
    axes[1].set_xlabel("temps (s)")
    axes[0].set_title(title)
    figure.tight_layout()
    figure.savefig(path, dpi=120)
    plt.close(figure)


def save_map(power, delays, dopplers, detections, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    image = 10 * np.log10(power + 1e-30)
    floor = float(np.median(image))
    figure, axis = plt.subplots(figsize=(8, 4))
    axis.pcolormesh(delays, dopplers, image, shading="auto", cmap="magma", vmin=floor, vmax=floor + 45)
    hits = np.argwhere(detections)
    if hits.size:
        axis.scatter(delays[hits[:, 1]], dopplers[hits[:, 0]], s=4, facecolors="none", edgecolors="#7fe0ff", linewidths=0.6)
    axis.set_xlabel("excès de trajet (m)")
    axis.set_ylabel("Doppler (Hz)")
    axis.set_title(title)
    figure.tight_layout()
    figure.savefig(path, dpi=120)
    plt.close(figure)


def command_rsa(args: argparse.Namespace) -> None:
    from .rsa_capture import capture_siq

    path = capture_siq(args.centre, args.bande, args.duree_ms, args.sortie, args.niveau, args.ref_externe)
    print(path)


def command_example(args: argparse.Namespace) -> None:
    from dataclasses import replace

    from .scenario import Target, simulate
    from .study import default_scenario

    out = Path(args.sortie)
    out.mkdir(parents=True, exist_ok=True)
    base = default_scenario()
    rate = base.link.sample_rate_hz
    scenes = {
        "vide": replace(base, target=None, seed=21),
        "fond": replace(base, target=None, seed=22),
        "drone_approche": replace(base, target=Target(echo_db=-65.0, radial_speed_mps=-4.0), seed=23),
        "drone_stationnaire": replace(base, target=Target(echo_db=-65.0, radial_speed_mps=0.0), seed=24),
    }
    for name, scenario in scenes.items():
        received = simulate(scenario, cw(rate, args.duree))
        scaled = received / np.max(np.abs(received)) * 0.9
        write_iq(out / f"{name}.cs8", scaled, "cs8")
        write_iq(out / f"{name}.cu8", scaled, "cu8")
        print(out / f"{name}.cs8", out / f"{name}.cu8")


def command_plan(_: argparse.Namespace) -> None:
    print(plan.render())


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="radar", description="Radar à drone HackRF : simulation, formes d'onde, analyse I/Q")
    sub = root.add_subparsers(dest="commande", required=True)

    simulate = sub.add_parser("simuler", help="scénarios simulés et figures dans sorties/")
    simulate.add_argument("--sortie", default=str(DEFAULT_OUT))
    simulate.set_defaults(run=command_simulate)

    budget = sub.add_parser("bilan", help="tableau de portée")
    budget.add_argument("--integration", type=float, default=0.1)
    budget.set_defaults(run=command_budget)

    waveform = sub.add_parser("forme", help="génère un fichier cs8 pour hackrf_transfer -t")
    waveform.add_argument("type", choices=["cw", "chirp", "prn"])
    waveform.add_argument("--fs", type=float, default=2e6)
    waveform.add_argument("--duree", type=float, default=1.0)
    waveform.add_argument("--decalage", type=float, default=0.0)
    waveform.add_argument("--bande", type=float, default=0.0)
    waveform.add_argument("--periode", type=int, default=1400)
    waveform.add_argument("--repetitions", type=int, default=100)
    waveform.add_argument("--sortie", required=True)
    waveform.set_defaults(run=command_waveform)

    analyze = sub.add_parser("analyser", help="analyse un enregistrement I/Q")
    analyze.add_argument("fichier")
    analyze.add_argument("--format", choices=["cs8", "cu8", "cs16", "cf32", "siq"])
    analyze.add_argument("--fs", type=float)
    analyze.add_argument("--fs-tx", type=float)
    analyze.add_argument("--mode", choices=["couplage", "cw", "barriere", "periodique", "passif"], default="cw")
    analyze.add_argument("--traitement", choices=["envelope", "coherent"], default="envelope")
    analyze.add_argument("--fond")
    analyze.add_argument("--enregistrer-fond")
    analyze.add_argument("--seuil-helices", type=float, default=300.0)
    analyze.add_argument("--forme")
    analyze.add_argument("--periode", type=int, default=1400)
    analyze.add_argument("--cases-aveugles", type=int, default=3)
    analyze.add_argument("--max-echantillons", type=int)
    analyze.add_argument("--sortie", default=str(DEFAULT_OUT))
    analyze.set_defaults(run=command_analyze)

    rsa = sub.add_parser("rsa", help="enregistre un fichier .siq avec le RSA306B (API Tektronix)")
    rsa.add_argument("--centre", type=float, required=True)
    rsa.add_argument("--bande", type=float, default=1e6)
    rsa.add_argument("--duree-ms", type=int, default=10000)
    rsa.add_argument("--niveau", type=float, default=-20.0)
    rsa.add_argument("--ref-externe", action="store_true")
    rsa.add_argument("--sortie", required=True)
    rsa.set_defaults(run=command_rsa)

    example = sub.add_parser("exemple", help="écrit des captures CW simulées (cs8 et cu8) pour essayer l'analyse sans matériel")
    example.add_argument("--duree", type=float, default=2.0)
    example.add_argument("--sortie", default="exemples")
    example.set_defaults(run=command_example)

    commands = sub.add_parser("commandes", help="affiche les commandes exactes du plan de mesures")
    commands.set_defaults(run=command_plan)
    return root


def main() -> None:
    args = parser().parse_args()
    args.run(args)
