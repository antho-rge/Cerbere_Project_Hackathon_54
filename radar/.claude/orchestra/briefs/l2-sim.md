You are worker `l2-sim`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l2-sim`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L2 « Bilan de liaison + simulateur IQ » (spec §3, §5.3, §5.7, §6.7, §8 L2)
Fichiers : `src/radar/link.py`, `src/radar/sim.py`, `tests/test_link.py`, `tests/test_sim.py`.
- `link.py` exactement §6.7 + `main(argv)` pour `radar budget` (tableau portée/couplage du §3.2 pour le profil choisi : couplages −27/−30/−40/−50 dB, plancher −70 dBc par défaut, option `--floor`, `--rcs`). `detection_range_m` résout `echo_to_direct_db(R) = floor_dbc` (formule fermée en R⁴).
  Note : la spec dit « portée ~10/20/35 m » avec −70 dBc mais la trame de 0,51 s gagne ~3 dB : vérifie ce que donne la formule et ajuste le plancher par défaut du test (−70 ou −73) pour rester à ±15 % ; note la décision.
- `sim.py` exactement §6.7 et §5.3 : par ton, direct `A·e^{j(2π·o_k·t + φ(t) − 2π·f_k·L/c)}` + écho par cible `B(t)·e^{j(2π·o_k·t + φ(t) − 2π·f_k·2R(t)/c)}`, `o_k` = décalages **réception** (`cfg.rx_offsets_hz`), `A = 10^(direct_dbfs/20)`, `B = A·10^(echo_dbc/20)` avec `echo_dbc = echo_to_direct_db(R, rcs, coupling_db, freq)` ou `echo_dbc_override`. φ(t) = 2π·∫(cfo_hz + drift·t) + marche aléatoire (`phase_noise_rw` rad/échantillon à 2,4 MS/s), commune à tout. Bruit gaussien `noise_rms_lsb/127.5` par voie, puis quantification cu8 aller-retour si `quantize`. Cible active seulement entre `t_start` et `t_end`. R(t) = r0 + v·t + a·t²/2, borné à ≥ 1 m.
  Performance : facteur lent à 1 kHz étendu par répétition (ou interpolation) ; ≥ 2× temps réel. Continuité exacte d'un `read` au suivant (état : indice d'échantillon, phase accumulée, état RNG). Lectures 1×240 000 et 10×24 000 **identiques** : génère le bruit et la marche aléatoire de façon indépendante du découpage (ex. génération par blocs internes fixes de 2 400 ou 24 000 échantillons avec un générateur par bloc dérivé de la graine et de l'indice du bloc).
- `scenario(name)` : `approach`, `recede`, `flyby` (45 m → 6 m à −5 m/s, 3 s stationnaire, retour +5 m/s — modélisable par plusieurs `Target` successives avec t_start/t_end), `hover`, `empty`, `walker`, `weak` (§6.7).
- `main(argv)` pour `radar sim --scenario approach --seconds 10 --out f.cu8 [--seed]` : écrit le cu8 (octets I,Q entrelacés) + `f.cu8.json` (fréquences, débit, centre RX, scénario, graine, profil, `t0` = null).

## Done when
Tests §8 L2 : `echo_to_direct_db(10, coupling_db=-40) ≈ −57,9 ± 0,3` ; portées §3.2 à ±15 % ; déterminisme ; lectures 1×240 000 == 10×24 000 ; |I|,|Q| ≤ 1 ; spectre : deux raies à `o_k + cfo_hz` ±20 Hz au niveau `direct_dbfs` ±1 dB ; `weak` : raie latérale à f_D de niveau −70 dBc ±2 dB (essai sans bruit, sans quantification, sans bruit de phase) ; test `@pytest.mark.slow` vitesse ≥ 2× temps réel. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
