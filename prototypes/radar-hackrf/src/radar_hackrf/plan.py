from dataclasses import dataclass

TX_CW_HZ = 2_480_000_000
RX_OFFSET_HZ = 250_000
CW_RATE = 2_000_000
CHIRP_RATE = 14_000_000
CHIRP_BW = 10_000_000
CHIRP_PERIOD = 1400
SUBGHZ_TX_HZ = 869_850_000
DVBT_HZ = 506_000_000


@dataclass(frozen=True)
class Step:
    code: str
    title: str
    commands: tuple[str, ...]


def tx_cw(frequency_hz: int = TX_CW_HZ, gain: int = 0) -> str:
    return f"hackrf_transfer -t formes/cw_2M.cs8 -f {frequency_hz} -s {CW_RATE} -x {gain} -a 0 -R"


def rx_rsa(name: str, frequency_hz: int, bandwidth_hz: int, seconds: float) -> str:
    return f"uv run radar rsa --centre {frequency_hz} --bande {bandwidth_hz} --duree-ms {int(seconds * 1000)} --sortie mesures/{name}"


def rx_rtl(name: str, frequency_hz: int, seconds: float, rate: int = 2_048_000, gain: float = 20.0) -> str:
    return f"rtl_sdr -f {frequency_hz} -s {rate} -g {gain} -n {int(rate * seconds)} mesures/{name}.cu8"


def analyse(name: str, fmt: str, rate: int | None, mode: str, extra: str = "") -> str:
    rate_part = f" --fs {rate}" if rate else ""
    return f"uv run radar analyser mesures/{name}.{fmt} --mode {mode}{rate_part}{extra}"


RX_CW_HZ = TX_CW_HZ - RX_OFFSET_HZ
SUBGHZ_RX_HZ = SUBGHZ_TX_HZ - RX_OFFSET_HZ

STEPS = (
    Step("0", "Préparer les formes d'onde", (
        "uv run radar forme cw --fs 2e6 --duree 1 --sortie formes/cw_2M.cs8",
        f"uv run radar forme chirp --fs {CHIRP_RATE} --bande {CHIRP_BW} --periode {CHIRP_PERIOD} --repetitions 100 --sortie formes/chirp_14M.cs8",
        f"uv run radar forme prn --fs {CHIRP_RATE} --periode {CHIRP_PERIOD} --repetitions 100 --sortie formes/prn_14M.cs8",
    )),
    Step("1", "Couplage direct et dynamique utile (antennes à 1, 2, 5, 10, 20 m)", (
        tx_cw(gain=0),
        rx_rsa("t1_rsa_5m", RX_CW_HZ, 1_000_000, 10),
        analyse("t1_rsa_5m", "siq", None, "couplage"),
        tx_cw(SUBGHZ_TX_HZ, gain=0),
        rx_rsa("t1_rsa_869_5m", SUBGHZ_RX_HZ, 1_000_000, 10),
        rx_rtl("t1_rtl_869_5m", SUBGHZ_RX_HZ, 10),
        analyse("t1_rsa_869_5m", "siq", None, "couplage"),
        analyse("t1_rtl_869_5m", "cu8", 2_048_000, "couplage"),
    )),
    Step("2", "Doppler CW sur cible facile (plaque, ventilateur, marcheur)", (
        tx_cw(gain=10),
        rx_rsa("t2_vide", RX_CW_HZ, 1_000_000, 30),
        analyse("t2_vide", "siq", None, "cw", " --enregistrer-fond mesures/fond_rsa.npy"),
        rx_rsa("t2_plaque", RX_CW_HZ, 1_000_000, 20),
        analyse("t2_plaque", "siq", None, "cw", " --fond mesures/fond_rsa.npy"),
    )),
    Step("3", "Drone posé, hélices en rotation à 2, 5, 10 m", (
        tx_cw(gain=10),
        rx_rsa("t3_helices_5m", RX_CW_HZ, 1_000_000, 20),
        analyse("t3_helices_5m", "siq", None, "cw", " --fond mesures/fond_rsa.npy"),
    )),
    Step("4", "Drone en vol stationnaire puis en approche", (
        tx_cw(gain=10),
        rx_rsa("t4_approche", RX_CW_HZ, 1_000_000, 60),
        analyse("t4_approche", "siq", None, "cw", " --fond mesures/fond_rsa.npy"),
    )),
    Step("5", "Barrière forward scatter (TX face au RX, 20 à 50 m)", (
        tx_cw(gain=0),
        rx_rsa("t5_barriere", RX_CW_HZ, 1_000_000, 60),
        analyse("t5_barriere", "siq", None, "barriere"),
        tx_cw(SUBGHZ_TX_HZ, gain=0),
        rx_rtl("t5_barriere_rtl", SUBGHZ_RX_HZ, 60),
        analyse("t5_barriere_rtl", "cu8", 2_048_000, "barriere"),
    )),
    Step("6", "Chirp périodique : distance + Doppler", (
        f"hackrf_transfer -t formes/chirp_14M.cs8 -f 2470000000 -s {CHIRP_RATE} -x 10 -a 0 -R",
        rx_rsa("t6_chirp", 2_470_000_000, CHIRP_BW, 5),
        analyse("t6_chirp", "siq", None, "periodique", " --forme formes/chirp_14M.cs8 --periode 1400"),
    )),
    Step("7", "Radar passif TNT, un seul RTL-SDR (sans émission)", (
        f"rtl_sdr -f {DVBT_HZ} -s 2400000 -g 30 -n 72000000 mesures/t7_tnt.cu8",
        analyse("t7_tnt", "cu8", 2_400_000, "passif"),
    )),
)


def render() -> str:
    lines = []
    for step in STEPS:
        lines.append(f"# Test {step.code} : {step.title}")
        lines.extend(step.commands)
        lines.append("")
    return "\n".join(lines)
