import stat
import sys

import numpy as np
import pytest

from largebande.config import Config, TypeSource
from largebande.recepteurs.hackrf import RecepteurHackrf

FAUX_SWEEP = """import sys, time, datetime
plages = [tuple(int(x) for x in sys.argv[i + 1].split(":")) for i, a in enumerate(sys.argv) if a == "-f"]
largeur = int(sys.argv[sys.argv.index("-w") + 1])
print("call hackrf_sample_rate_set(20.000 MHz)", file=sys.stderr, flush=True)
while True:
    maintenant = datetime.datetime.now()
    date, heure = maintenant.strftime("%Y-%m-%d"), maintenant.strftime("%H:%M:%S.%f")
    for bas, haut in plages:
        for debut in range(bas, haut, 5):
            cases = 5_000_000 // largeur
            niveaux = ["-40.00" if debut <= 2440 < debut + 5 else "-90.00"] * cases
            print(f"{date}, {heure}, {debut * 1000000}, {(debut + 5) * 1000000}, {largeur:.2f}, 8192, " + ", ".join(niveaux), flush=True)
    time.sleep(0.02)
"""

FAUX_TRANSFER = """import sys
nombre = int(sys.argv[sys.argv.index("-n") + 1])
sys.stdout.buffer.write(bytes([10, 246]) * nombre)
sys.stdout.buffer.flush()
"""


def installer(dossier, nom, code):
    chemin = dossier / nom
    chemin.write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
    chemin.chmod(chemin.stat().st_mode | stat.S_IEXEC)


@pytest.mark.skipif(sys.platform == "win32", reason="faux outils en script shebang")
def test_hackrf_par_sous_processus(tmp_path):
    installer(tmp_path, "hackrf_sweep", FAUX_SWEEP)
    installer(tmp_path, "hackrf_transfer", FAUX_TRANSFER)
    recepteur = RecepteurHackrf(Config(source=TypeSource.HACKRF, dossier_hackrf=str(tmp_path)))
    try:
        balayage = recepteur.balayer(((2.4e9, 2.4835e9),))
        assert len(balayage.niveaux_db) == 334
        assert balayage.frequences_hz[np.argmax(balayage.niveaux_db)] // 5e6 == 2440e6 // 5e6
        deuxieme = recepteur.balayer(((2.4e9, 2.4835e9),))
        assert deuxieme.t_ms >= balayage.t_ms
        bloc = recepteur.capturer_iq(2.44e9, 10e6, 5000)
        assert len(bloc.echantillons) == 5000
        assert np.allclose(bloc.echantillons[0], complex(10 / 128, -10 / 128))
        apres = recepteur.balayer(((5.725e9, 5.875e9),))
        assert apres.frequences_hz.min() >= 5.725e9
        deux = recepteur.balayer(((2.4e9, 2.4835e9), (5.725e9, 5.875e9)))
        assert deux.frequences_hz.min() < 2.5e9 and deux.frequences_hz.max() > 5.7e9
    finally:
        recepteur.fermer()


@pytest.mark.skipif(sys.platform == "win32", reason="faux outils en script shebang")
def test_hackrf_plage_unique_filtree(tmp_path):
    installer(tmp_path, "hackrf_sweep", FAUX_SWEEP)
    recepteur = RecepteurHackrf(Config(source=TypeSource.HACKRF, dossier_hackrf=str(tmp_path),
                                       hackrf_plage_unique=True, largeur_bin_hz=1_000_000))
    try:
        balayage = recepteur.balayer(((2.4e9, 2.4835e9), (5.725e9, 5.875e9)))
        dedans = ((balayage.frequences_hz <= 2.4835e9) | (balayage.frequences_hz >= 5.725e9))
        assert dedans.all()
        assert len(balayage.niveaux_db) == 84 + 150
    finally:
        recepteur.fermer()
