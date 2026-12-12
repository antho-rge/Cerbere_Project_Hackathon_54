# SPEC — Chaîne « passive + fusion + affichage » (`passive-fusion`)

> Brief unique de l'orchestrateur de nuit. Autoportant : tout ce qu'il faut pour implémenter sans poser de question.
> Dépôt : `/home/nathan/hackdrone/passive-fusion/` (git, branche `main`, un commit `init`, un `.gitignore`).
> Référence commune avec la chaîne radar : `/home/nathan/hackdrone/PLAN-pivot.md` (contrat d'interface **gelé**).
> Cette nuit : **aucun matériel branché, pas de sudo, pas d'humain**. Hackathon : démo le 12/12 en journée, fin le 13/12.

Règles absolues pour tous les agents :

1. Ne jamais écrire hors de `/home/nathan/hackdrone/passive-fusion/` (ni `../radar/`, ni `../specs/`, ni `../PLAN-pivot.md`).
2. Jamais de `sudo`, jamais d'installation système. Tout passe par `uv` dans le dépôt.
3. Ne jamais lancer `hackrf_sweep`, `hackrf_transfer` ni l'API RSA réelle : rien n'est branché. Tout se teste avec des mocks.
4. **Les tests n'utilisent jamais les ports fixes 5005, 5006, 8000.** Plusieurs agents (et ceux de la chaîne radar) tournent en parallèle sur la même machine : toujours demander un port éphémère (`bind(("127.0.0.1", 0))`). Les ports fixes sont réservés à la démo manuelle.
5. Le contrat UDP du §5 ne se modifie pas. En cas de doute, être tolérant en lecture et strict en écriture.
6. Tout écart à cette spec (seuil de test assoupli, signature changée, lot non fini) se note dans `NOTES.md` à la racine du dépôt.

---

## 1. Objectif et scénario de démo

Répondre en direct à deux questions : **y a-t-il un drone ?** et **à quelle distance est-il ?**

Deux sources de distance indépendantes arrivent sur le PC, qui les fusionne et les affiche :

| Source | Matériel | Portée | Précision | Qui |
|---|---|---|---|---|
| Passive (`src: "rsa"`) | Tektronix RSA306B sur le PC, écoute 2,4 / 5,8 GHz | Centaines de mètres | Grossière (facteur ~2 avant recalage) | **cette chaîne** |
| Radar (`src: "radar"`) | HackRF TX + RTL-SDR RX sur Raspberry Pi 4, ~869 MHz | ~10–30 m | Quelques mètres | autre chaîne |

Scénario de démo visé (c'est aussi le scénario `demo` des simulateurs) :

1. Aucun drone allumé. On enregistre le spectre de référence. L'écran affiche « RAS ».
2. Le drone s'allume à ~200 m. La chaîne passive le détecte, affiche sa bande (par ex. 5,8 GHz, 10 MHz de large) et une distance grossière (« ≈ 200 m, entre 100 et 400 m »).
3. Le drone approche. La distance baisse, l'écran indique « en approche », vitesse et temps d'arrivée.
4. Sous ~25 m, le radar l'accroche. La distance devient précise (± 2–3 m). La fusion en profite pour **recaler P0** (puissance d'émission inconnue du drone) du modèle passif.
5. Le drone repart (ou s'immobilise : le radar Doppler ne voit que ce qui bouge à plus de ~2 m/s). Le radar le perd, la chaîne passive continue seule, mais avec une incertitude plus faible qu'à l'aller.
6. Le drone se pose et s'éteint. Retour à « RAS ».

Plan B de démo, toujours disponible : la même histoire rejouée par les simulateurs (`scripts/demo_sim.sh`) ou par un enregistrement (`pf-replay`).

---

## 2. Priorités, dans l'ordre

Chaque niveau doit laisser quelque chose d'utilisable même si le suivant n'est pas fini. Ne pas commencer un niveau tant que le précédent n'est pas fusionné sur `main` avec ses tests verts.

| Niveau | Livrable | Utile demain même si le reste manque parce que… |
|---|---|---|
| **P0** | Contrat + simulateur de messages + moteur de fusion + tableau de bord, de bout en bout sur messages simulés | La chaîne radar peut s'y brancher tout de suite, et la démo simulée existe |
| **P1** | Détecteur (cœur indépendant du récepteur) + source de spectres synthétiques + `pf-detect --source sim` | La logique de détection est prête, il ne reste qu'à brancher un récepteur |
| **P2** | Backend RSA306B derrière une interface, testé sur mock + outil `pf-rsa-check` | Demain matin on branche et on diagnostique en une commande |
| **P3** | Calibration puissance → distance (ajout de points, ajustement, rechargement à chaud) | Sans elle la distance passive reste sur les valeurs par défaut |
| **P4** | Backend de repli `hackrf_sweep` | Si l'API RSA ne marche pas sur Arch |
| **P5** | Enregistrement / rejeu, scripts de lancement, runbook dans le dépôt | Démo de secours et débogage |
| Bonus | Voir §9.4 | — |

---

## 3. Décisions déjà prises (ne pas les rediscuter)

| Sujet | Décision |
|---|---|
| Langage | Python **3.12** (déjà installé par uv : `~/.local/share/uv/python/cpython-3.12-*`). Le Python système est 3.14, ne pas l'utiliser. |
| Outillage | `uv` (présent : `/home/nathan/.local/bin/uv`), `pyproject.toml`, disposition `src/`, backend `hatchling`, `pytest`, `ruff`. |
| Dépendances | `numpy`, `fastapi`, `uvicorn[standard]`. Dev : `pytest`, `httpx`, `ruff`. Extra optionnel `rsa` : `tekrsa-api-wrap`. Pas de scipy, pas de pandas, pas de GNU Radio. |
| Processus | Trois processus séparés qui se parlent en UDP : `pf-detect` (récepteur → messages `rsa`), `pf-fusion` (écoute, fusionne, sert l'affichage), plus `pf-sim` pour simuler. Pas de monolithe : un plantage du récepteur ne tue pas l'affichage. |
| Fusion | Kalman linéaire à 2 états (distance, vitesse radiale) + un recaleur scalaire séparé pour P0. Pas d'EKF à état augmenté : plus dur à déboguer à 8 h du matin. |
| Temps | La fusion filtre sur **l'heure d'arrivée** des messages (horloge du PC), pas sur leur champ `t`. Robuste si le Pi n'est pas synchronisé. Un écart `|t − arrivée| > 0,5 s` déclenche un avertissement dans l'état de santé. Option `--use-msg-time` pour inverser. |
| Affichage | Page web locale servie par `pf-fusion` (`http://localhost:8000`), HTML + JS + canvas **sans aucune ressource externe** (pas de CDN : pas d'internet garanti sur le terrain). Interface en français. Une ligne d'état console par seconde en secours. |
| Champ `src` | La chaîne passive émet toujours `"src":"rsa"`, quel que soit le récepteur réel (RSA, repli HackRF, simulateur). Le récepteur réel est indiqué sur le canal annexe (§5.3). |
| Un seul drone | Le contrat ne porte qu'une cible. S'il y a plusieurs émetteurs, on garde le plus fort. |
| Référence | Spectre de référence **statique**, pris sans drone. Pas de référence adaptative (elle absorberait un drone en stationnaire). |
| Distance | Distance **oblique** (drone ↔ antenne), en mètres. L'antenne du RSA est posée à moins de 2 m des antennes radar pour que les deux distances soient comparables. |
| Signe de la vitesse | `v_radial_mps = dR/dt` : **négatif = le drone approche**. Cohérent avec l'exemple du contrat (Doppler +12,4 Hz, vitesse −2,1 m/s, soit `doppler = −2·v/λ` vers 869 MHz) et avec la spec radar (`specs/SPEC-radar.md`, lue le 12/12). Le radar peut se tromper de signe quand il le devine : la porte du filtre rejette alors la vitesse. |
| Classification | Pas de réseau de neurones cette nuit. « Drone » = nouvel émetteur large absent de la référence. La limite (un nouveau point d'accès Wi-Fi déclenche aussi) est assumée et documentée. |

---

## 4. Architecture

```
                         PC Linux (Arch x86_64)
 ┌────────────────────────────────────────────────────────────────────┐
 │  RSA306B ─USB3─► pf-detect ──UDP 5005 {"src":"rsa"}──┐              │
 │  (ou sim, rejeu,     │                               ▼              │
 │   hackrf_sweep)      └─UDP 5006 spectre (annexe)─► pf-fusion        │
 │                                                    ├ FusionEngine   │
 │  pf-sim ──UDP 5005 {"rsa"|"radar"} + 5006 vérité─► ├ journal JSONL  │
 │                                                    └ HTTP 8000 + WS │
 └───────────────────────────────────────────────▲────────────┬───────┘
                                                 │            ▼
 Raspberry Pi 4 (radar) ──UDP 5005 {"src":"radar"}┘     navigateur (tableau de bord)
```

| Port | Sens | Contenu | Statut |
|---|---|---|---|
| UDP **5005** | `pf-detect`, radar, `pf-sim` → `pf-fusion` (écoute `0.0.0.0`) | Messages du contrat | **Gelé** |
| UDP 5006 | `pf-detect`, `pf-sim` → `pf-fusion` (écoute `127.0.0.1`) | Spectre, vérité terrain simulée | Interne à cette chaîne |
| TCP 8000 | navigateur → `pf-fusion` | Page, API JSON, WebSocket | Interne |

Fichiers produits à l'exécution, tous dans `runs/` (ignoré par git, à ajouter au `.gitignore`) :
`runs/reference.npz`, `runs/calibration.json`, `runs/msgs-AAAAMMJJ-HHMMSS.jsonl`, `runs/spectra-*.npz`.

---

## 5. Contrat d'interface

### 5.1 Contrat gelé (copie conforme de `PLAN-pivot.md`)

JSON, une ligne par message, en UDP vers le PC, port **5005** (`--host` configurable ; `127.0.0.1` en test).

```json
{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
```

- `t` = horodatage Unix (secondes, float). Synchroniser le Pi et le PC par NTP/chrony.
- `range_m` / `range_sigma_m` = `null` si pas d'estimation.
- Chaque chaîne fournit aussi un **simulateur** qui émet ces messages, pour que la fusion avance sans matériel.

### 5.2 Précisions d'implémentation (compatibles, elles ne changent pas le contrat)

**En écriture (`pf-detect`, `pf-sim`) — strict :**

- Exactement les clés de l'exemple, dans cet ordre, toutes présentes. Valeur inconnue = `null`.
- Encodage UTF-8, un objet JSON par datagramme, terminé par `\n`. Jamais de `NaN` ni d'`Infinity` (remplacer par `null`).
- Arrondis : fréquences au Hz, puissances à 0,1 dB, distances à 0,1 m, `t` à la milliseconde.
- `pf-detect` émet un message `rsa` toutes les 0,5 s **même sans détection** (`"detected":false`, reste à `null`) : c'est le battement de cœur qui permet à l'affichage de savoir que la chaîne vit.
- `p_dbm` = puissance intégrée sur la bande détectée. `range_m` = distance oblique tirée de `p_dbm` par le modèle calibré ; `null` si pas de détection.

**En lecture (`pf-fusion`) — tolérant :**

- Clés inconnues ignorées. Clés optionnelles absentes = `null`.
- `src` et `detected` obligatoires ; `t` absent → remplacé par l'heure d'arrivée.
- Un datagramme peut contenir plusieurs lignes : les traiter toutes.
- Message invalide (pas du JSON, `src` inconnu, nombre donné en chaîne, `NaN`) : compté dans `health.errors`, journalisé, jamais d'exception qui remonte.
- Un message radar peut avoir `detected:true` sans distance (Doppler seul) : il compte pour la présence et pour la vitesse, pas pour la distance.

### 5.3 Canal annexe UDP 5006 (interne, non contractuel)

Uniquement en local sur le PC, pour l'affichage et les tests. La fusion doit fonctionner sans.

```json
{"src":"rsa_spectrum","t":1765500000.1,"backend":"rsa","state":"armed","baseline_progress":1.0,"calibrated":true,"overrange":false,"f_hz":[2.4001e9,2.4003e9],"p_dbm":[-104.2,-103.8],"ref_dbm":[-101.0,-100.7],"band_hz":[5.795e9,5.805e9],"kind":"continuous","excess_db":18.3}
{"src":"truth","t":1765500000.1,"present":true,"range_m":84.0,"v_radial_mps":-3.8}
```

- `rsa_spectrum` : au plus 2 par seconde, tableaux de même longueur, **au plus 512 points** (sous-échantillonner par maximum par paquet), valeurs à 0,1 dB. `backend` ∈ `rsa | hackrf | sim | replay`. `state` ∈ `baseline | armed`. `band_hz`, `kind`, `excess_db` à `null` sans détection.
- `truth` : émis seulement par les simulateurs, 5 par seconde.

### 5.4 Fixtures (à créer telles quelles dans `tests/fixtures/`)

`contract_valid.jsonl` — chaque ligne doit être décodée sans erreur :

```json
{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}
{"src":"rsa","t":1765500000.62,"detected":false,"f_center_hz":null,"bw_hz":null,"p_dbm":null,"range_m":null,"range_sigma_m":null}
{"src":"rsa","t":1765500001.12,"detected":true,"f_center_hz":5.8e9,"bw_hz":2.0e7,"p_dbm":-71.0,"range_m":null,"range_sigma_m":null}
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
{"src":"radar","t":1765500000.35,"detected":false,"range_m":null,"range_sigma_m":null,"doppler_hz":null,"v_radial_mps":null,"snr_db":null}
{"src":"radar","t":1765500000.45,"detected":false,"range_m":null,"range_sigma_m":null,"doppler_hz":0.0,"v_radial_mps":0.0,"snr_db":4.2}
{"src":"radar","t":1765500000.55,"detected":true,"range_m":null,"range_sigma_m":null,"doppler_hz":-8.0,"v_radial_mps":1.38,"snr_db":9.5}
{"src":"radar","t":1765500000.75,"detected":true,"range_m":17.9}
{"src":"radar","detected":true,"range_m":17.5,"range_sigma_m":2.0,"extra_field":"ignored"}
```

`contract_invalid.jsonl` — chaque ligne doit lever `ContractError` :

```text
ceci n'est pas du JSON
{"src":"lidar","t":1765500000.0,"detected":true}
{"src":"radar","t":1765500000.0}
{"src":"radar","t":1765500000.0,"detected":true,"range_m":"12"}
{"src":"rsa","t":1765500000.0,"detected":"yes"}
[1,2,3]
```

Les deux premières lignes de §5.1 doivent être reproduites **à l'octet près** (hors notation des flottants : comparer après `json.loads`) par `encode(decode(ligne))`.

---

## 6. Arborescence cible

```
passive-fusion/
├── pyproject.toml            # L0 — plus jamais modifié ensuite
├── .python-version           # "3.12"
├── .gitignore                # existant, + runs/
├── README.md                 # L0 (ébauche) puis L12 (final)
├── NOTES.md                  # journal des écarts, complété par tous
├── docs/RUNBOOK.md           # L12 — copie adaptée du §10
├── scripts/demo_sim.sh  scripts/run_live.sh  scripts/demo_tmux.sh
├── src/pf/
│   ├── __init__.py
│   ├── config.py             # L0  constantes : bandes, ports, valeurs par défaut
│   ├── contract.py           # L0  messages, encode/decode, UdpSender/UdpReceiver
│   ├── model.py              # L0  LogDistanceModel, modèles par défaut
│   ├── scenario.py           # L0  trajectoires de test (vérité terrain)
│   ├── calibration.py        # L1  points, ajustement, fichier calibration.json
│   ├── sim_msgs.py           # L2  simulateur de messages rsa + radar
│   ├── spectrum/
│   │   ├── __init__.py       # L0
│   │   ├── base.py           # L0  SpectrumFrame, SpectrumSource
│   │   ├── sim.py            # L5  spectres synthétiques
│   │   ├── replay.py         # L5  enregistrement / rejeu .npz
│   │   ├── rsa.py            # L6  RSA306B (interface RsaDevice + mock)
│   │   └── hackrf.py         # L7  repli hackrf_sweep
│   ├── detect/
│   │   ├── __init__.py       # L0
│   │   └── detector.py       # L4  référence, seuils, regroupement, hystérésis
│   ├── fusion/
│   │   ├── __init__.py       # L0
│   │   ├── kalman.py         # L3
│   │   ├── p0.py             # L3
│   │   └── tracker.py        # L3  FusionEngine
│   ├── ui/
│   │   ├── __init__.py       # L0
│   │   ├── server.py         # L8  UDP → moteur → WebSocket, API, journal
│   │   ├── calibration_api.py# L10
│   │   └── static/index.html  app.js  style.css   # L8
│   └── cli/
│       ├── __init__.py       # L0
│       ├── sim.py            # L2   pf-sim
│       ├── rsa_check.py      # L6   pf-rsa-check
│       ├── detect.py         # L9   pf-detect
│       ├── fusion.py         # L10  pf-fusion
│       ├── calibrate.py      # L10  pf-calibrate
│       └── replay.py         # L12  pf-replay
└── tests/
    ├── conftest.py           # L0  fixtures communes (port libre, rng)
    ├── fixtures/             # L0 (contrat), L7 (CSV hackrf)
    └── test_*.py             # un fichier par lot, voir §9
```

`pyproject.toml` (L0) déclare dès le départ **toutes** les dépendances et **tous** les points d'entrée, même vers des modules pas encore écrits, pour qu'aucun lot ultérieur n'y touche :

```toml
[project]
name = "pf"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = ["numpy>=2.0", "fastapi>=0.115", "uvicorn[standard]>=0.30"]

[project.optional-dependencies]
rsa = ["tekrsa-api-wrap"]

[project.scripts]
pf-sim = "pf.cli.sim:main"
pf-detect = "pf.cli.detect:main"
pf-fusion = "pf.cli.fusion:main"
pf-calibrate = "pf.cli.calibrate:main"
pf-replay = "pf.cli.replay:main"
pf-rsa-check = "pf.cli.rsa_check:main"

[dependency-groups]
dev = ["pytest>=8", "httpx>=0.27", "ruff>=0.6"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/pf"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.ruff]
line-length = 110
```

Commandes de base : `uv sync` puis `uv run pytest`. Chaque `main()` de CLI a la signature `main(argv: list[str] | None = None) -> int` pour être testable sans sous-processus.

---

## 7. Modules : signatures, formats, algorithmes

Conventions : annotations de type partout, `dataclass(frozen=True, slots=True)` pour les données, unités dans les noms (`_hz`, `_dbm`, `_db`, `_m`, `_s`, `_mps`), aucun état global, aléatoire toujours via un `numpy.random.Generator` injecté ou une graine. Les signatures ci-dessous sont **l'interface entre lots** : ne pas les changer sans le noter dans `NOTES.md` et prévenir l'orchestrateur.

### 7.1 `pf/config.py` (L0)

```python
BANDS_HZ: tuple[tuple[float, float], ...] = ((2.400e9, 2.480e9), (5.725e9, 5.885e9))
PORT_CONTRACT = 5005
PORT_TELEMETRY = 5006
PORT_HTTP = 8000
MSG_PERIOD_S = 0.5            # cadence des messages rsa
RADAR_FREQ_HZ = 869.85e6      # pour le simulateur uniquement (doppler = -2·v/λ)
C_MPS = 299_792_458.0

def band_key(f_center_hz: float) -> str:   # "2g4" si f < 4e9, sinon "5g8"
```

### 7.2 `pf/contract.py` (L0)

```python
class ContractError(ValueError): ...

@dataclass(frozen=True, slots=True)
class RsaMsg:
    t: float | None
    detected: bool
    f_center_hz: float | None = None
    bw_hz: float | None = None
    p_dbm: float | None = None
    range_m: float | None = None
    range_sigma_m: float | None = None
    src: ClassVar[str] = "rsa"

@dataclass(frozen=True, slots=True)
class RadarMsg:
    t: float | None
    detected: bool
    range_m: float | None = None
    range_sigma_m: float | None = None
    doppler_hz: float | None = None
    v_radial_mps: float | None = None
    snr_db: float | None = None
    src: ClassVar[str] = "radar"

Msg = RsaMsg | RadarMsg

def encode(msg: Msg) -> bytes            # une ligne JSON + "\n", clés dans l'ordre du contrat, arrondis du §5.2
def decode(line: bytes | str) -> Msg     # lève ContractError ; tolérances du §5.2
def decode_datagram(data: bytes) -> tuple[list[Msg], int]   # (messages valides, nombre de lignes invalides)

class UdpSender:
    def __init__(self, host: str, port: int) -> None
    def send(self, msg: Msg) -> None
    def send_raw(self, obj: dict) -> None          # canal annexe (JSON compact + "\n")
    def close(self) -> None

class UdpReceiver:                                 # bloquant, pour les tests et les CLI simples
    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None
    port: int                                      # port réellement lié (utile avec port=0)
    def recv(self, timeout_s: float) -> tuple[bytes, float] | None   # (datagramme, heure d'arrivée)
    def close(self) -> None
```

`bool` strict pour `detected` (un entier ou une chaîne lève `ContractError`). Les nombres acceptent `int` ou `float`, jamais `bool` ni `str`.

### 7.3 `pf/model.py` (L0) — modèle puissance ↔ distance

`P(d) = P0 − 10·n·log10(d / d0)` avec `d0 = 1 m`.

```python
@dataclass(frozen=True, slots=True)
class LogDistanceModel:
    p0_dbm: float            # puissance reçue à d0
    n: float = 2.0           # exposant de perte
    d0_m: float = 1.0
    sigma_db: float = 6.0    # dispersion de la puissance autour du modèle

    def power_at(self, range_m: float) -> float
    def range_from_power(self, p_dbm: float, sigma_db: float | None = None) -> tuple[float, float]
        # range = d0·10^((p0 − p)/(10·n)), borné à [1, 5000] m
        # sigma = range · ln(10)/(10·n) · sigma_db     (premier ordre)

DEFAULT_MODELS: dict[str, LogDistanceModel] = {
    "2g4": LogDistanceModel(p0_dbm=-18.0),   # 20 dBm PIRE + 2 dBi − 40,2 dB (espace libre à 1 m, 2,44 GHz)
    "5g8": LogDistanceModel(p0_dbm=-32.0),   # 14 dBm PIRE + 2 dBi − 47,7 dB (5,8 GHz)
}
```

Avec `n = 2` et `sigma_db = 6`, `sigma ≈ 0,69 × range` : c'est le « facteur 2 » du plan.

### 7.4 `pf/scenario.py` (L0) — vérité terrain pour les simulateurs

```python
@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    waypoints: tuple[tuple[float, float], ...]   # (t_s depuis le début, distance_m), interpolation linéaire
    t_on_s: float                                # le drone commence à émettre
    t_off_s: float                               # il s'éteint
    f_center_hz: float = 5.800e9
    bw_hz: float = 10e6

    @property
    def duration_s(self) -> float
    def present(self, t_s: float) -> bool
    def range_at(self, t_s: float) -> float | None      # None si absent
    def velocity_at(self, t_s: float) -> float | None   # dR/dt, négatif en approche

SCENARIOS: dict[str, Scenario]
```

Scénarios obligatoires :

| Nom | Contenu |
|---|---|
| `demo` (130 s) | Points de passage `(0, 200) (20, 200) (60, 40) (72, 10) (84, 40) (110, 150) (130, 150)`, `t_on = 10`, `t_off = 115`. Soit : absent jusqu'à 10 s, stationnaire à 200 m, approche à 4 m/s jusqu'à 40 m, puis à 2,5 m/s jusqu'à 10 m (t = 72 s), demi-tour immédiat, éloignement à 2,5 puis 4,2 m/s jusqu'à 150 m. Le drone est sous 25 m de 66 à 78 s. |
| `approach` (60 s) | Présent tout du long, 150 → 5 m en ligne droite. |
| `hover` (60 s) | Présent, 15 m fixe. Le radar Doppler ne voit pas une cible immobile : seul le passif détecte. |
| `far` (60 s) | Présent, 300 m fixe (jamais vu par le radar). |
| `none` (60 s) | Aucun drone. |

### 7.5 `pf/spectrum/base.py` (L0)

```python
@dataclass(frozen=True, slots=True)
class SpectrumFrame:
    t: float                  # Unix s, fin du balayage
    freqs_hz: np.ndarray      # float64, (N,), centres des cases, strictement croissant, trous permis entre bandes
    power_dbm: np.ndarray     # float32, (N,), puissance par case
    bin_hz: float             # pas entre cases à l'intérieur d'une bande
    rbw_hz: float             # bande équivalente de bruit d'une case
    calibrated: bool          # True : dBm absolus (RSA). False : dB relatifs (hackrf_sweep)
    overrange: bool = False   # saturation de l'entrée signalée par le récepteur

class SpectrumSource(Protocol):
    name: str                                        # "rsa" | "hackrf" | "sim" | "replay"
    def frames(self) -> Iterator[SpectrumFrame]: ... # la grille de fréquences est constante d'une trame à l'autre
    def close(self) -> None: ...
```

Grille visée : cases de ~200 kHz sur les deux bandes de `BANDS_HZ` (≈ 1 200 cases), 2 à 10 balayages par seconde.

### 7.6 `pf/detect/detector.py` (L4) — cœur du détecteur, indépendant du récepteur

```python
@dataclass(frozen=True, slots=True)
class DetectorConfig:
    window_s: float = 1.0            # fenêtre glissante des statistiques
    period_s: float = 0.5            # cadence d'évaluation
    baseline_s: float = 20.0         # durée d'apprentissage de la référence
    margin_db: float = 5.0           # dépassement requis au-dessus de la référence
    min_bw_hz: float = 3e6           # largeur minimale d'une détection
    max_gap_hz: float = 1.5e6        # trou toléré à l'intérieur d'un groupe
    confirm: int = 2                 # évaluations positives consécutives pour déclencher
    release: int = 4                 # évaluations négatives consécutives pour relâcher
    ignore_hz: tuple[tuple[float, float], ...] = ()   # bandes à exclure (ex. 2,4 GHz saturé de Wi-Fi)

@dataclass(frozen=True, slots=True)
class Reference:
    freqs_hz: np.ndarray             # (N,)
    levels_db: np.ndarray            # (2, N) : ligne 0 = « continu », ligne 1 = « rafales »
    bin_hz: float
    meta: dict                       # backend, gains, niveau de référence, date, durée
    def save(self, path: Path) -> None          # .npz, meta en JSON
    @staticmethod
    def load(path: Path) -> "Reference"

@dataclass(frozen=True, slots=True)
class Detection:
    t: float
    detected: bool                   # état après hystérésis
    f_center_hz: float | None
    bw_hz: float | None
    p_dbm: float | None
    kind: Literal["continuous", "bursty"] | None
    excess_db: float | None          # dépassement maximal dans la bande

class Detector:
    def __init__(self, cfg: DetectorConfig, reference: Reference | None = None) -> None
    state: Literal["baseline", "armed"]
    baseline_progress: float                      # 0..1
    reference: Reference | None                   # disponible dès la fin de l'apprentissage
    def push(self, frame: SpectrumFrame) -> Detection | None
        # None tant qu'il n'y a rien à dire ; une Detection toutes les period_s (aussi pendant "baseline", detected=False)
    def last_stats(self) -> tuple[np.ndarray, np.ndarray] | None   # (freqs_hz, statistique "continu" en dB) pour l'affichage
```

Algorithme (à implémenter tel quel) :

1. **Fenêtre.** Garder les trames des `window_s` dernières secondes (selon `frame.t`).
2. **Deux statistiques par case**, calculées sur la fenêtre, en dB : la **médiane** (« continu » : liaison vidéo OFDM permanente) et le **95e centile** (« rafales » : liaisons de type Wi-Fi). Il faut au moins 3 trames dans la fenêtre, sinon ne rien évaluer.
3. **Apprentissage** (`state == "baseline"`, pendant `baseline_s`) : à chaque évaluation, `levels_db = max(levels_db, statistiques)`. La référence est donc la plus haute valeur que chaque statistique a atteinte sans drone : les cases déjà occupées (points d'accès Wi-Fi) reçoivent automatiquement un seuil plus haut. À la fin, passer à `"armed"`.
4. **Dépassement** : `excess = statistique − référence`. Une case est « chaude » si `excess > margin_db` et qu'elle n'est pas dans `ignore_hz`.
5. **Regroupement** : suites de cases chaudes séparées par moins de `max_gap_hz`. Un saut entre deux bandes sépare toujours deux groupes. Garder les groupes de largeur `≥ min_bw_hz` (largeur = `f_dernière − f_première + bin_hz`).
6. **Choix** : parmi les groupes « continu », le plus puissant ; s'il n'y en a aucun, le plus puissant des groupes « rafales ».
7. **Mesure** sur le groupe retenu : `f_center_hz` = barycentre des fréquences pondéré par la puissance linéaire ; `bw_hz` = largeur ; `p_dbm = 10·log10( Σ_cases moyenne_linéaire_sur_la_fenêtre × bin_hz / rbw_hz )` ; `excess_db` = maximum de `excess` dans le groupe.
8. **Hystérésis** : `detected` passe à vrai après `confirm` évaluations positives de suite, repasse à faux après `release` évaluations négatives de suite. Pendant le délai de relâchement sans groupe, garder `detected=True` et mettre les mesures à `None`.
9. Si la grille d'une trame diffère de la référence (longueur ou fréquences), interpoler la trame sur la grille de référence et le signaler une seule fois (`warnings.warn`).

Limite connue, à écrire dans le README : un émetteur large qui apparaît après la référence (nouveau point d'accès, téléphone en partage de connexion) déclenche comme un drone. Parade de terrain : reprendre la référence, ou exclure la bande avec `ignore_hz`.

### 7.7 `pf/spectrum/sim.py` et `pf/spectrum/replay.py` (L5)

```python
class SimSource:                      # implémente SpectrumSource, name = "sim"
    def __init__(self, scenario: Scenario, *, seed: int = 0, sweep_rate_hz: float = 8.0,
                 bin_hz: float = 200e3, realtime: bool = False, t0: float | None = None,
                 true_model: LogDistanceModel | None = None, noise_dbm: float = -105.0,
                 wifi: bool = True, drone_duty: float = 1.0, shadow_sigma_db: float = 3.0,
                 loop: bool = False) -> None
```

- Bruit : plancher `noise_dbm` par case, fluctuation exponentielle en linéaire (une trame = un instantané).
- Wi-Fi (`wifi=True`) : émetteurs de 20 MHz centrés sur 2412, 2437, 2462 MHz et 5745 MHz, −80 dBm par case, actifs par rafales indépendantes d'une trame à l'autre avec une probabilité de 0,3. Ils sont présents dès le début, donc absorbés par la référence.
- Drone : spectre plat de largeur `scenario.bw_hz` centré sur `scenario.f_center_hz`, puissance totale = `true_model.power_at(distance)` + masquage lent (processus AR(1), écart-type 3 dB, temps de corrélation 3 s), répartie sur les cases, avec fluctuation exponentielle par case. Actif dans une trame avec la probabilité `drone_duty`.
- `true_model` par défaut : le modèle par défaut de la bande **décalé de −4 dB sur P0** (le drone émet moins fort que supposé), pour que le recalage de P0 ait quelque chose à corriger.
- `realtime=False` : temps virtuel, aussi vite que possible (tests). `realtime=True` : dort entre les trames (démo). Les `t` partent de `t0` (défaut : `time.time()`).

```python
class FrameRecorder:
    def __init__(self, path: Path, meta: dict | None = None) -> None
    def write(self, frame: SpectrumFrame) -> None      # tampon mémoire, écriture disque toutes les 60 s et à close()
    def close(self) -> None

class ReplaySource:                   # implémente SpectrumSource, name = "replay"
    def __init__(self, path: Path, *, realtime: bool = False, loop: bool = False) -> None
```

Format `.npz` : `freqs_hz (N,) float64`, `power_dbm (T, N) float32`, `t (T,) float64`, `meta` (chaîne JSON : `bin_hz`, `rbw_hz`, `calibrated`, `backend`).

### 7.8 `pf/spectrum/rsa.py` (L6) — RSA306B

Le backend est coupé en deux pour être testable sans matériel ni bibliothèque propriétaire :

```python
class RsaDevice(Protocol):            # le strict minimum dont on a besoin
    def connect(self) -> dict                         # infos appareil (modèle, n° de série, version API)
    def configure(self, *, span_hz: float, rbw_hz: float, trace_points: int, ref_level_dbm: float) -> None
    def acquire(self, center_hz: float) -> tuple[np.ndarray, bool]   # (trace en dBm de trace_points points, overrange)
    def close(self) -> None

class FakeRsaDevice:                  # mock déterministe pour les tests : bruit + émetteurs paramétrables
    def __init__(self, emitters: Sequence[tuple[float, float, float]] = (), *, noise_dbm: float = -105.0,
                 seed: int = 0, fail_after: int | None = None) -> None    # (f_center_hz, bw_hz, p_dbm total)

class TekRsaDevice:                   # implémentation réelle, import paresseux de rsa_api (voir §7.8.1)
    def __init__(self, lib_dir: Path | None = None) -> None   # défaut : $PF_RSA_LIB_DIR, sinon /home/nathan/hackdrone/vendor/tekrsa

class RsaSource:                      # implémente SpectrumSource, name = "rsa"
    def __init__(self, device: RsaDevice, *, bands_hz=BANDS_HZ, span_hz: float = 40e6, rbw_hz: float = 100e3,
                 trace_points: int = 801, ref_level_dbm: float = -30.0, bin_hz: float = 200e3) -> None
    plan: tuple[float, ...]           # fréquences centrales des segments
```

- **Plan de balayage** : chaque bande est couverte par des segments contigus de `span_hz`. Avec les valeurs par défaut : 2420 et 2460 MHz, puis 5745, 5785, 5825, 5865 MHz. Six segments par balayage.
- Chaque segment donne `trace_points` points sur `span_hz` (pas de 50 kHz). Les ramener à `bin_hz` par **moyenne linéaire** par paquets, concaténer les segments par fréquence croissante, émettre une `SpectrumFrame` (`calibrated=True`, `rbw_hz` = RBW demandée, `overrange` = OU des segments).
- Une erreur d'acquisition sur un segment : réessayer une fois, puis lever `RsaError` avec un message clair. `pf-detect` rattrape, attend 2 s, reconnecte, et continue (5 tentatives, puis sortie avec code 2).
- `pf-rsa-check` (`pf/cli/rsa_check.py`) : se connecte, affiche les infos, fait 20 balayages, affiche balayages/s, plancher de bruit médian par bande, drapeau de saturation, et les 5 cases les plus fortes. Option `--fake` pour tourner sur `FakeRsaDevice` (c'est ce que les tests appellent). Code de sortie 0 si tout va bien, 2 sinon, avec la cause probable et le renvoi vers le runbook.

#### 7.8.1 Appels réels du wrapper (vérifiés dans le source de `tekrsa-api-wrap` 2.0.1, jamais exécutés)

Faits établis :

- Paquet PyPI `tekrsa-api-wrap` 2.0.1, module `rsa_api`, Python 3.9 à 3.13, seule dépendance `numpy>=1.25`. Écrit pour l'**API Tektronix pour Linux V1.0.0014**. Ne pas viser la V2.0.0096 : un projet tiers (SoapyRSA) rapporte qu'elle livre chaque bloc IQ en double.
- Le constructeur charge `libRSA_API.so` et `libcyusb_shared.so` depuis `so_dir`. Nathan les dépose dans **`/home/nathan/hackdrone/vendor/tekrsa/`** (voir `INSTALL-passive-fusion.md`). Lecture seule pour les agents.
- Les erreurs de l'API lèvent `rsa_api.RSAError`.
- `SPECTRUM_Acquire` du wrapper boucle **sans délai maximal** : ne pas l'utiliser, refaire la boucle avec un délai global.
- Un ticket ouvert du dépôt NTIA signale des tests cassés sur `SPECTRUM_Acquire` et `IQBLK_Acquire` : s'attendre à devoir ajuster demain.

Signatures utiles (copiées du source) :

```python
rsa_api.RSA(so_dir: str = "/drivers/")
DEVICE_SearchAndConnect(verbose: bool = False) -> None      # RSAError s'il n'y a pas exactement un appareil
DEVICE_Run() -> None ; DEVICE_Stop() -> None ; DEVICE_Disconnect() -> None
DEVICE_GetEventStatus(event_id: str) -> tuple[bool, int]    # event_id ∈ "OVERRANGE" | "TRIGGER" | "1PPS"
DEVICE_GetOverTemperatureStatus() -> bool
CONFIG_Preset() -> None
CONFIG_SetCenterFreq(cf) -> None                            # Hz
CONFIG_SetReferenceLevel(ref_level) -> None                 # dBm, de −130 à +30
SPECTRUM_SetEnable(enable: bool) -> None
SPECTRUM_SetSettings(span, rbw, enable_vbw: bool, vbw, trace_len: int, win: str, vert_unit: str) -> None
    # win ∈ "Kaiser" | "Mil6dB" | "BlackmanHarris" | "Rectangular" | "FlatTop" | "Hann"
    # vert_unit ∈ "dBm" | "Watt" | "Volt" | "Amp" | "dBmV"
SPECTRUM_GetSettings() -> dict   # clés : span, rbw, traceLength, actualStartFreq, actualStopFreq, actualFreqStepSize, actualRBW, …
SPECTRUM_SetTraceType(trace: str = "Trace1", enable: bool = True, detector: str = "AverageVRMS") -> None
    # trace ∈ "Trace1" | "Trace2" | "Trace3" ; detector ∈ "PosPeak" | "NegPeak" | "AverageVRMS" | "Sample"
SPECTRUM_AcquireTrace() -> None
SPECTRUM_WaitForTraceReady(timeout_msec: int) -> bool
SPECTRUM_GetTrace(trace: str, max_trace_points: int) -> tuple[np.ndarray, int]   # (données, nombre de points valides)
SPECTRUM_GetTraceInfo() -> dict  # {"timestamp", "acqDataStatus"} ; bit 1 = saturation ADC, 2 = référence déverrouillée, 32 = données perdues
```

Séquence à implémenter dans `TekRsaDevice` :

```python
# connect()
rsa = rsa_api.RSA(so_dir=str(lib_dir) + "/")
rsa.DEVICE_SearchAndConnect()
rsa.CONFIG_Preset()

# configure(span_hz, rbw_hz, trace_points, ref_level_dbm)
rsa.CONFIG_SetReferenceLevel(ref_level_dbm)
rsa.SPECTRUM_SetEnable(True)
rsa.SPECTRUM_SetSettings(span_hz, rbw_hz, False, rbw_hz, trace_points, "Kaiser", "dBm")
rsa.SPECTRUM_SetTraceType("Trace1", True, "AverageVRMS")
settings = rsa.SPECTRUM_GetSettings()          # garder actualFreqStepSize et actualRBW

# acquire(center_hz)
rsa.DEVICE_Stop()
rsa.CONFIG_SetCenterFreq(center_hz)
rsa.DEVICE_Run()
rsa.SPECTRUM_AcquireTrace()
# boucle : SPECTRUM_WaitForTraceReady(50) jusqu'à True, abandon avec RsaError au bout de 2 s au total
trace, n_valid = rsa.SPECTRUM_GetTrace("Trace1", trace_points)
overrange = bool(rsa.SPECTRUM_GetTraceInfo()["acqDataStatus"] & 1)

# close()
rsa.DEVICE_Stop(); rsa.DEVICE_Disconnect()
```

- Fréquence du point `i` d'un segment : `center_hz − span_hz/2 + i × actualFreqStepSize`.
- `rbw_hz` de la trame = `actualRBW`.
- `TekRsaDevice` vérifie avant tout que les deux `.so` existent dans `lib_dir` et lève `RsaError` (message : fichier manquant, dossier cherché, renvoi vers `INSTALL-passive-fusion.md`). L'import de `rsa_api` se fait dans `connect()`, jamais en tête de module.
- Seul test autorisé à être sauté : un test « la bibliothèque se charge » marqué `skipif` quand `/home/nathan/hackdrone/vendor/tekrsa/libRSA_API.so` est absent. S'il est présent cette nuit, il doit passer (chargement seul, sans `DEVICE_SearchAndConnect`).
- À valider demain : faut-il vraiment `DEVICE_Stop()` avant chaque réaccord (c'est le choix prudent, peut-être lent) ; durée d'un réaccord ; comportement de `acqDataStatus`.

### 7.9 `pf/spectrum/hackrf.py` (L7) — repli `hackrf_sweep`

Seulement si le RSA est inutilisable demain (et alors le radar perd son émetteur : décision d'équipe, pas d'agent).

```python
def parse_sweep_line(line: str) -> tuple[float, float, np.ndarray] | None   # (hz_low, bin_hz, dB[]) ; None si ligne invalide
def group_sweeps(lines: Iterable[str], clock: Callable[[], float] = time.time) -> Iterator[SpectrumFrame]
def sweep_command(bands_hz=BANDS_HZ, bin_hz: float = 200e3, lna_db: int = 24, vga_db: int = 20, amp: bool = False) -> list[str]

class HackrfSweepSource:              # implémente SpectrumSource, name = "hackrf"
    def __init__(self, *, bands_hz=BANDS_HZ, bin_hz: float = 200e3, lna_db: int = 24, vga_db: int = 20,
                 amp: bool = False, lines: Iterable[str] | None = None) -> None   # lines : injection pour les tests
```

- Version installée sur le PC : `hackrf_sweep` 2026.01.3. Format de sortie, une ligne par tranche de fréquence :
  `date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, ...`
- Commande : `hackrf_sweep -f 2400:2480 -f 5720:5900 -w 200000 -l 24 -g 20` (plusieurs `-f` permis ; bornes en MHz ; l'outil arrondit les plages par pas de 20 MHz). La préfixer par `stdbuf -oL` si disponible pour éviter la mise en tampon.
- Les lignes d'un balayage n'arrivent pas triées. **Fin de balayage = on revoit un `hz_low` déjà vu dans le balayage en cours.** Trier alors par fréquence, ne garder que les cases dans `bands_hz`, émettre la trame avec `t = clock()`.
- Fréquence d'une case : `hz_low + (i + 0,5) × hz_bin_width`. Remplacer `-inf` et valeurs absurdes par −150.
- `calibrated=False`, `rbw_hz = bin_hz`. Les dB sont relatifs à la pleine échelle : la distance reste valable après calibration en vol tant que les gains ne bougent pas. Les gains vont dans `Reference.meta` et un changement de gains entre référence et mesure lève un avertissement.
- La sortie d'erreur de `hackrf_sweep` doit être vidée en continu par un fil (sinon le tube se remplit et bloque) ; garder les 20 dernières lignes pour le message d'erreur si le processus meurt.
- Fixture `tests/fixtures/hackrf_sweep_sample.csv` : à **fabriquer** par le test ou par un petit générateur (3 balayages, lignes dans le désordre, une ligne tronquée), puisqu'aucun HackRF n'est branché.

### 7.10 `pf/calibration.py` (L1)

Fichier `runs/calibration.json` :

```json
{"version":1,"updated":"2026-12-12T09:30:00+01:00",
 "bands":{"5g8":{"p0_dbm":-34.2,"n":2.1,"d0_m":1.0,"sigma_db":4.0,"fit":"p0+n",
                 "points":[{"range_m":22.4,"p_dbm":-61.0,"p_std_db":1.8,"n_samples":30,"t":1797066000.0}]}}}
```

```python
@dataclass(frozen=True, slots=True)
class CalPoint:
    range_m: float; p_dbm: float; p_std_db: float; n_samples: int; t: float

def slant_range(ground_m: float, alt_m: float) -> float          # sqrt(sol² + altitude²)
def fit(points: Sequence[CalPoint], default: LogDistanceModel) -> tuple[LogDistanceModel, str]
def load(path: Path | None) -> dict[str, LogDistanceModel]       # défauts de model.py complétés par le fichier ; fichier absent ou illisible = défauts
def load_points(path: Path) -> dict[str, list[CalPoint]]
def add_point(path: Path, band: str, point: CalPoint) -> LogDistanceModel   # ajoute, réajuste, écrit de façon atomique (fichier temporaire + rename)
def reset(path: Path, band: str | None = None) -> None
```

Règles d'ajustement (`fit`) :

| Points | Méthode | Étiquette |
|---|---|---|
| 0 | Modèle par défaut | `"default"` |
| Une seule distance distincte (à 10 % près) | `n = 2,0` fixé, `P0` = moyenne de `p + 20·log10(d)` | `"p0"` |
| Deux distances distinctes ou plus | Moindres carrés sur `p = P0 − 10·n·log10(d)`. Si `n` sort de `[1,5 ; 4,0]`, le borner et réajuster `P0` seul | `"p0+n"` ou `"p0+n(clamped)"` |

`sigma_db` = `max(4,0 ; résidu quadratique moyen)` avec trois points ou plus, sinon `6,0`.

### 7.11 `pf/sim_msgs.py` (L2) — simulateur de messages

```python
@dataclass(frozen=True, slots=True)
class Truth:
    t: float; present: bool; range_m: float | None; v_radial_mps: float | None

@dataclass(frozen=True, slots=True)
class SimConfig:
    rsa_rate_hz: float = 2.0
    radar_rate_hz: float = 5.0
    truth_rate_hz: float = 5.0
    p0_error_db: float = -4.0           # P0 réel − P0 supposé
    shadow_sigma_db: float = 3.0        # masquage lent AR(1)
    shadow_tau_s: float = 3.0
    fast_sigma_db: float = 1.0
    rsa_floor_dbm: float = -100.0       # en dessous : pas de détection passive
    rsa_latency_s: float = 1.0          # délai de détection / relâchement
    radar_max_range_m: float = 25.0     # probabilité de détection 1 en dessous, décroît linéairement jusqu'à 30 m
    radar_min_speed_mps: float = 2.0    # en dessous, le radar Doppler ne voit rien (v_min de la chaîne radar)
    radar_sigma_m: float = 2.0
    radar_v_sigma_mps: float = 0.3
    radar_outlier_prob: float = 0.02    # distance tirée au hasard dans [0, 150] m
    drop_prob: float = 0.01             # message perdu

def generate(scenario: Scenario, cfg: SimConfig = SimConfig(), *, seed: int = 0, t0: float = 0.0,
             only: Literal["rsa", "radar"] | None = None) -> Iterator[tuple[float, Msg | Truth]]
    # temps virtuel, trié par temps croissant ; pur et déterministe (même graine = même suite)
```

- Messages `rsa` : `p_dbm` = modèle par défaut de la bande + `p0_error_db` + masquage + bruit rapide ; `range_m`, `range_sigma_m` calculés avec le modèle **par défaut** (donc faux de 4 dB, exprès) ; `f_center_hz`, `bw_hz` du scénario avec un léger bruit.
- Messages `radar` : `range_m` = vérité + bruit, `range_sigma_m = 2,5`, `v_radial_mps` = vérité + bruit, `doppler_hz = −2·v·RADAR_FREQ_HZ / C_MPS`, `snr_db = min(30, 10 + 40·log10(20 / distance))`. Sans détection, reproduire la forme émise par la chaîne radar : `detected=false`, `range_m` et `range_sigma_m` à `null`, `doppler_hz = 0.0`, `v_radial_mps = 0.0`, `snr_db` = petit nombre (tiré entre 0 et 6).
- CLI `pf-sim` : `pf-sim --scenario demo [--host 127.0.0.1] [--port 5005] [--telemetry-port 5006] [--only rsa|radar] [--speed 1.0] [--seed 0] [--loop] [--no-truth] [--max-seconds S]`. Cadence en temps réel (divisée par `--speed`), `t` des messages = heure réelle d'envoi.
- `--only radar` et `--only rsa` existent pour tester une vraie chaîne contre l'autre simulée (par ex. vrai RSA + radar simulé).

### 7.12 `pf/fusion/kalman.py`, `p0.py`, `tracker.py` (L3)

**Filtre de Kalman** — état `x = [distance, vitesse radiale]`, modèle à vitesse constante :

```python
class RangeKalman:
    def __init__(self, r0_m: float, sigma_r0_m: float, t0: float, *, v0_mps: float = 0.0,
                 sigma_v0_mps: float = 5.0, sigma_a_mps2: float = 2.0) -> None
    t: float
    def predict(self, t: float) -> None            # dt = t − self.t borné à [0, 10] s ; F = [[1, dt], [0, 1]] ;
                                                   # Q = σa² · [[dt⁴/4, dt³/2], [dt³/2, dt²]]
    def update_range(self, z_m: float, sigma_m: float, gate: float = 4.0) -> bool
    def update_velocity(self, z_mps: float, sigma_mps: float, gate: float = 4.0) -> bool
        # renvoient False (et ne modifient rien) si l'innovation normalisée dépasse `gate` écarts-types
    def peek(self, t: float) -> tuple[float, float, float, float]   # (r, v, σr, σv) prédits à t, sans modifier l'état
```

La distance est bornée à `≥ 0,5 m` après chaque mise à jour. Mise à jour sous forme de Joseph pour garder la covariance symétrique positive.

**Recaleur de P0** — un par bande, filtre de Kalman scalaire sur le décalage `b` (dB) tel que `P0_réel = P0_modèle + b` :

```python
class P0Recalibrator:
    def __init__(self, sigma_prior_db: float, *, sigma_meas_db: float = 3.0, drift_db_per_sqrt_s: float = 0.02) -> None
    offset_db: float          # 0 au départ
    sigma_db: float           # sigma_prior_db au départ
    n_updates: int
    def update(self, t: float, p_dbm: float, model: LogDistanceModel, r_ref_m: float, sigma_r_ref_m: float) -> None
        # innovation = p_dbm − model.power_at(r_ref) − offset
        # R = sigma_meas² + (10·n/ln10 · sigma_r_ref / r_ref)²
    def corrected(self, model: LogDistanceModel, sigma_fast_db: float = 2.5) -> LogDistanceModel
        # p0 = model.p0 + offset ; sigma_db = sqrt(sigma_fast² + self.sigma_db²)
```

`sigma_prior_db` = `sigma_db` du modèle de la bande. Avant tout recalage : `sqrt(2,5² + 6²) ≈ 6,5 dB`, soit ± 75 % sur la distance. Après convergence (`sigma_db → ~1 dB`) : `≈ 2,7 dB`, soit ± 31 %. C'est le gain à montrer.

**Moteur de fusion :**

```python
@dataclass(frozen=True, slots=True)
class FusionConfig:
    fresh_s: float = 2.0               # un message plus vieux ne compte plus pour la présence
    coast_s: float = 3.0               # sans mise à jour acceptée : état "coasting"
    drop_s: float = 8.0                # sans mise à jour acceptée : piste abandonnée
    passive_bucket_s: float = 1.0      # moyenne des p_dbm avant mise à jour (mesures passives corrélées)
    radar_min_sigma_m: float = 1.0
    radar_v_sigma_mps: float = 0.5
    radar_confirm: int = 2             # détections radar en 1 s pour compter comme présence
    gate: float = 4.0
    reinit_after: int = 5              # mesures rejetées de suite (même source, en 3 s) → réinitialiser la piste
    p0_max_radar_age_s: float = 1.0
    p0_max_radar_sigma_m: float = 5.0
    p0_min_range_m: float = 3.0
    approach_min_mps: float = 0.5
    sigma_a_mps2: float = 2.0
    radar_v_sign: float = 1.0          # −1 si la chaîne radar compte la vitesse dans l'autre sens

@dataclass(frozen=True, slots=True)
class SourceHealth:
    age_s: float | None; rate_hz: float; clock_skew_s: float | None; errors: int

@dataclass(frozen=True, slots=True)
class FusionState:
    t: float
    status: Literal["no_drone", "tracking", "coasting"]
    detected: bool
    verdict: Literal["none", "passive", "radar_only", "confirmed"]
    sources: tuple[str, ...]                    # sources fraîches qui voient la cible : sous-ensemble de ("rsa", "radar")
    range_m: float | None
    range_sigma_m: float | None
    v_radial_mps: float | None
    v_sigma_mps: float | None
    approaching: bool | None                    # None si la vitesse n'est pas significative
    eta_s: float | None
    f_center_hz: float | None
    bw_hz: float | None
    p_dbm: float | None
    passive_range_m: float | None               # distance passive seule, modèle recalé (pour l'affichage)
    passive_range_sigma_m: float | None
    radar_range_m: float | None                 # dernière mesure radar fraîche
    radar_range_sigma_m: float | None
    p0_offset_db: float | None
    p0_offset_sigma_db: float | None
    p0_updates: int
    health: dict[str, SourceHealth]             # clés "rsa", "radar"

class FusionEngine:
    def __init__(self, cfg: FusionConfig = FusionConfig(), models: dict[str, LogDistanceModel] | None = None) -> None
    def on_message(self, msg: Msg, t: float) -> None    # t = heure servant au filtrage (heure d'arrivée par défaut)
    def on_error(self, src: str | None) -> None         # message invalide reçu
    def state(self, t: float) -> FusionState            # lecture pure : prédit à t sans modifier le filtre
    def set_models(self, models: dict[str, LogDistanceModel]) -> None   # rechargement à chaud de la calibration
    def reset(self) -> None

def state_to_dict(state: FusionState) -> dict           # fonction de module : JSON-sérialisable, None → null
```

Règles :

1. **Présence.** `rsa` voit la cible si son dernier message date de moins de `fresh_s` et porte `detected=true`. `radar` la voit s'il y a au moins `radar_confirm` messages `detected=true` dans la dernière seconde. `detected` = l'une ou l'autre.
2. **Verdict.** `confirmed` si les deux la voient. `passive` si seul `rsa`. `radar_only` si seul le radar : c'est une cible mobile non confirmée (le radar Doppler voit aussi une personne qui marche), à afficher en orange, pas en rouge. `none` sinon.
3. **Un message `detected:false` ne porte aucune mesure** : la chaîne radar y met `doppler_hz = 0.0` et `v_radial_mps = 0.0`, qu'il ne faut surtout pas prendre pour une vitesse nulle. Il ne sert qu'à la présence et à la santé. **Mesure radar** (si `detected` et `range_m` non nul) : `predict(t)`, puis `update_range(range_m, max(range_sigma_m ou 2,5 ; radar_min_sigma_m))`. Si `v_radial_mps` non nul : `update_velocity(v, radar_v_sigma_mps)`. Un message Doppler seul ne met à jour que la vitesse, et seulement si une piste existe.
4. **Mesure passive.** Accumuler les `p_dbm` par tranches de `passive_bucket_s` et traiter la moyenne (en dB) à la fin de chaque tranche. La distance se **recalcule dans la fusion** à partir de `p_dbm` avec le modèle de la bande corrigé par le recaleur. `range_m` du message ne sert que si `p_dbm` est nul.
5. **Ordre pour une mesure passive** : `predict(t)` → si la dernière mise à jour radar acceptée a moins de `p0_max_radar_age_s`, que `σr ≤ p0_max_radar_sigma_m` et `r ≥ p0_min_range_m`, alors `P0Recalibrator.update(...)` avec l'état du filtre comme référence → **ensuite seulement** `update_range` avec la distance passive recalculée.
6. **Naissance d'une piste** : à la première mesure de distance utilisable (radar ou passive) : `r0` = mesure, `σr0` = son sigma, `v0 = 0`.
7. **Rejets.** Une mesure hors porte est ignorée. `reinit_after` rejets de suite de la même source en moins de 3 s : la piste est réinitialisée sur cette mesure.
8. **Vie de la piste.** Sans mise à jour acceptée depuis `coast_s` : `coasting` (l'incertitude grossit). Depuis `drop_s`, ou si plus aucune source ne voit la cible depuis `coast_s` : piste supprimée, `no_drone`, distances à `None`. Le décalage P0 appris est **conservé** d'une piste à l'autre.
9. **Plancher d'incertitude.** Sans mise à jour radar depuis `coast_s`, `range_sigma_m` affiché = `max(σr du filtre ; 0,5 × sigma passif d'une mesure à cette distance)`. Le filtre suppose des erreurs indépendantes alors que le masquage est corrélé : sans plancher il serait trop optimiste.
10. **Approche.** `approaching = True` si `v < −approach_min_mps` et `|v| > 2·σv` ; `False` si `v > +approach_min_mps` et `|v| > 2·σv` ; sinon `None`. `eta_s = r / (−v)` en approche, plafonné à 999.
11. **Santé.** Par source : âge du dernier message, débit sur 5 s, écart `t_message − t_arrivée` médian, nombre d'erreurs.

### 7.13 `pf/ui/server.py` et page web (L8), `pf/ui/calibration_api.py` (L10)

```python
@dataclass(frozen=True, slots=True)
class ServerConfig:
    bind: str = "0.0.0.0"; port: int = 5005; telemetry_port: int = 5006
    http_host: str = "127.0.0.1"; http_port: int = 8000
    log_dir: Path | None = Path("runs"); use_msg_time: bool = False
    history_s: float = 600.0; push_hz: float = 5.0

class EngineLike(Protocol):           # ce que le serveur attend du moteur : permet un bouchon dans les tests de L8
    def on_message(self, msg: Msg, t: float) -> None: ...
    def on_error(self, src: str | None) -> None: ...
    def state(self, t: float): ...
    def reset(self) -> None: ...

def create_app(engine: EngineLike, cfg: ServerConfig, *, state_to_dict: Callable[[Any], dict] = dataclasses.asdict,
               extra_routers: Sequence[APIRouter] = ()) -> FastAPI
async def serve(engine: EngineLike, cfg: ServerConfig) -> None      # lance UDP + HTTP, s'arrête proprement sur SIGINT
```

- Écoute UDP avec `asyncio` (`create_datagram_endpoint`) sur les deux ports. Les ports effectifs sont exposés dans `app.state` (pour les tests avec port 0).
- Chaque datagramme reçu est ajouté à `runs/msgs-AAAAMMJJ-HHMMSS.jsonl`, une ligne `{"t_rx":<arrivée>,"port":5005,"raw":"<texte reçu>"}`.
- Boucle à `push_hz` : `state = engine.state(now)`, ajout à l'historique, diffusion sur le WebSocket.
- `app.state.recent_rsa` : file des messages `rsa` des 60 dernières secondes `(t_arrivée, RsaMsg)`, lue par l'API de calibration.
- `app.state.engine`, `app.state.cfg`, `app.state.udp_port`, `app.state.telemetry_port` : exposés pour les routeurs ajoutés et les tests.

| Route | Rôle |
|---|---|
| `GET /` | Page du tableau de bord (fichiers de `static/`) |
| `GET /api/state` | Dernier état, `{"state": {...}, "spectrum": {...} ou null, "truth": {...} ou null}` |
| `GET /api/history?seconds=120` | Liste d'états allégés `{t, range_m, range_sigma_m, passive_range_m, radar_range_m, truth_range_m, verdict}` |
| `WS /ws` | À la connexion : l'historique des 120 dernières secondes, puis un message comme `/api/state` à `push_hz` |
| `POST /api/track/reset` | `engine.reset()` |
| `GET /api/calibration` | Modèles et points par bande (L10) |
| `POST /api/calibration/point` | Corps `{"ground_m":20,"alt_m":10,"seconds":15}` : collecte les `p_dbm` des messages `rsa` détectés pendant la durée, ajoute le point (médiane, écart-type), réajuste, écrit `calibration.json`, appelle `engine.set_models`. Répond avec le point et le nouveau modèle. Erreur 409 s'il y a moins de 5 messages détectés (L10) |
| `POST /api/calibration/reset` | Corps `{"band":"5g8"}` ou vide (L10) |

**Tableau de bord** (une page, lisible à 3 m sur un écran de démo, thème sombre, en français) :

1. **Bandeau d'état**, pleine largeur : « RAS » (vert), « DRONE DÉTECTÉ — écoute passive » (rouge), « DRONE CONFIRMÉ — passif + radar » (rouge vif), « Cible mobile radar, non confirmée » (orange). Pastilles « Passif » et « Radar » : vertes si la source envoie, grises si muette depuis plus de 2 s.
2. **Distance** en très gros : « 85 m ± 40 m », puis « en approche à 3,8 m/s — arrivée dans 22 s », « s'éloigne », ou rien. Si `coasting` : mention « estimation sans mesure récente ».
3. **Courbe distance / temps** (120 s, axe vertical logarithmique de 1 à 1000 m) : estimation fusionnée avec bande ± 1 σ, points passifs, points radar, vérité simulée en pointillé si présente.
4. **Spectre** (si le canal annexe arrive) : spectre courant, référence, bande détectée surlignée avec son centre et sa largeur en MHz. Pendant l'apprentissage : barre de progression « Référence en cours… ».
5. **Pied de page technique** : décalage P0 appris et son incertitude, nombre de recalages, modèle par bande et sa provenance (défaut / calibré), débit et âge par source, écart d'horloge, compteur d'erreurs, récepteur utilisé, alerte saturation.

JS natif, dessin sur `<canvas>`, reconnexion automatique du WebSocket, aucune dépendance. La page doit rester utilisable si le serveur redémarre.

### 7.14 CLI de câblage (L9, L10, L12)

```
pf-detect  --source {sim,rsa,hackrf,replay} [--scenario demo] [--replay-file F] [--record F]
           [--ref runs/reference.npz] [--save-ref runs/reference.npz] [--baseline 20]
           [--cal runs/calibration.json] [--host 127.0.0.1] [--port 5005] [--telemetry-port 5006]
           [--bands 2400:2480,5725:5885] [--margin 5] [--min-bw 3e6] [--window 1.0] [--ignore 2400:2480]
           [--ref-level -30] [--rsa-lib-dir DIR]
           [--fake-rsa] [--max-seconds S] [--seed 0] [--no-realtime]
pf-fusion  [--bind 0.0.0.0] [--port 5005] [--telemetry-port 5006] [--http-port 8000] [--http-host 127.0.0.1]
           [--cal runs/calibration.json] [--log-dir runs] [--use-msg-time] [--radar-v-sign 1] [--no-http]
pf-calibrate {add --ground M --alt M [--seconds 15] | show | reset [--band B] | fit-log FICHIER.jsonl --ground M --alt M --from T --to T}
           [--url http://127.0.0.1:8000]
pf-replay  FICHIER.jsonl [--host 127.0.0.1] [--speed 1.0] [--loop]
```

- `pf-detect` : source → `Detector` → `LogDistanceModel` de la bande (fichier `--cal` relu quand sa date de modification change) → `RsaMsg` sur `--port` toutes les 0,5 s, `rsa_spectrum` sur `--telemetry-port` deux fois par seconde. Avec `--ref`, saute l'apprentissage. Avec `--save-ref`, écrit la référence à la fin de l'apprentissage. Affiche une ligne sur la sortie d'erreur à chaque changement d'état (« Référence : 12/20 s », « DRONE 5800,2 MHz, 10,4 MHz, −61,3 dBm, ≈ 85 m », « RAS »).
- `pf-fusion` : affiche l'URL du tableau de bord au démarrage, puis une ligne d'état par seconde sur la console (secours si le navigateur pose problème).
- `pf-calibrate add` n'est qu'un client HTTP de `pf-fusion` (bibliothèque standard `urllib`, pas de dépendance).
- `pf-replay` : renvoie chaque ligne du journal sur son port d'origine en respectant les écarts de temps.

---

## 8. Tests, simulateurs, et ce qui attendra le matériel

### 8.1 Stratégie de test cette nuit

- `pytest` uniquement, déterministe (graines fixes), sans réseau autre que la boucle locale sur ports éphémères, sans matériel, sans sudo. La suite complète doit tourner en moins de 60 s.
- Les cœurs (`Detector`, `FusionEngine`, `generate`, `fit`) sont purs et se testent en temps virtuel : aucun `sleep` dans leurs tests.
- Les CLI exposent une fonction `run(args, ...)` avec injection du puits de sortie (liste Python) pour tester le câblage sans UDP ; un seul petit test UDP réel par CLI.
- Les seuils chiffrés des tests de performance (§9, lots L4 et L11) sont des **cibles**. Si une cible n'est pas atteinte après réglage dans le budget du lot, elle peut être assouplie de 30 % au plus, avec une ligne dans `NOTES.md`. Un test ne se supprime pas et ne se marque pas `skip`.

### 8.2 Simulateurs disponibles

| Simulateur | Niveau | Sert à |
|---|---|---|
| `pf.sim_msgs.generate` / `pf-sim` | Messages du contrat (`rsa`, `radar`) + vérité | Développer la fusion et l'affichage ; remplacer une chaîne absente demain (`--only`) |
| `SimSource` | Spectres synthétiques | Développer le détecteur et `pf-detect` |
| `FakeRsaDevice` | Appels du RSA | Tester le plan de balayage et la gestion d'erreurs du backend RSA |
| Lignes CSV fabriquées | Sortie de `hackrf_sweep` | Tester le backend de repli |
| `ReplaySource`, `pf-replay` | Enregistrements réels de demain | Rejouer un vol, régler les seuils à froid, démo de secours |

### 8.3 Ce qui ne pourra être validé que demain, avec le matériel

| Point | Pourquoi | Comment on le saura |
|---|---|---|
| Chargement de l'API Tektronix sur Arch (glibc 2.44, noyau 7.3) | Bibliothèque propriétaire prévue pour d'autres distributions | `pf-rsa-check` |
| Appels réels du wrapper `rsa_api` (noms d'arguments, unités, valeurs de retour) | Écrits d'après la documentation, jamais exécutés | `pf-rsa-check` ; ne corriger que `TekRsaDevice` |
| Cadence de balayage réelle du RSA (6 segments) | Dépend du temps de réaccord | `pf-rsa-check` affiche balayages/s ; il en faut au moins 3 par fenêtre de 1 s, sinon allonger `window_s` |
| Niveau de référence, saturation, bords des segments de 40 MHz | Dépend de l'antenne et du Wi-Fi ambiant | Drapeau `overrange`, spectre sur le tableau de bord |
| Seuils du détecteur (`margin_db`, `min_bw_hz`) sur de vrais spectres | Le Wi-Fi d'un hackathon est bien plus chargé que la simulation | Enregistrer 5 min sans drone, rejouer, compter les fausses alertes |
| Forme réelle des liaisons des drones (continue ou en rafales, bande, changement automatique 2,4 ↔ 5,8 GHz) | Inconnue pour une partie de la flotte | Premier créneau de vol, spectre à l'écran |
| `P0` et `n` réels | Dépendent du drone, de l'antenne, du terrain | Calibration en vol |
| Messages radar réels : cadence, bruit, taux de fausses détections | Chaîne développée en parallèle | `health.radar` et courbe sur le tableau de bord ; ajuster `radar_confirm`, `radar_min_sigma_m` |
| Réseau Pi → PC (UDP 5005), synchronisation d'horloge | Dépend du câblage du jour | `health.radar.age_s`, `clock_skew_s` |

---

## 9. Lots de travail

### 9.1 Mode d'emploi pour l'orchestrateur

- Un lot = un agent = un worktree git = une branche `lot/<ID>-<nom>` partie de `main` **après** fusion des lots dont il dépend.
- Chaque agent : `uv sync` dans son worktree, implémente, fait passer **sa** commande d'acceptation puis `uv run pytest` complet et `uv run ruff check src tests`, committe, rend la main.
- Fusion sur `main` par l'orchestrateur, puis `uv run pytest` complet sur `main`. Rouge après fusion : corriger avant de lancer la vague suivante.
- **Un lot ne touche que ses fichiers** (colonne « Fichiers »). `NOTES.md` est le seul fichier partagé : y ajouter des lignes en fin de fichier seulement.
- Un lot qui échoue deux fois : le noter dans `NOTES.md`, livrer le minimum qui garde l'interface (fonctions présentes, `NotImplementedError` explicite), continuer. Les niveaux P0 et P1 passent avant tout le reste.
- Durées indicatives : temps d'agent, pas temps humain.

### 9.2 Graphe

```
Vague 0 :  L0
Vague 1 :  L1  L2  L3  L4  L5  L6  L7  L8        (8 lots en parallèle, tous ne dépendent que de L0)
Vague 2 :  L9 (L1 L4 L5 L6 L7)   L10 (L1 L3 L8)   L11 (L2 L3)      (3 lots en parallèle)
Vague 3 :  L12 (L9 L10 L11)
Vague 4 :  bonus B1…B6, dans l'ordre, tant qu'il reste du temps
```

Si la capacité est limitée en vague 1, lancer d'abord `L2 L3 L8` (niveau P0), puis `L4 L5` (P1), puis `L6` (P2), `L1` (P3), `L7` (P4).

### 9.3 Détail des lots

| ID | Titre | Niveau | Durée | Dépend de | Fichiers (exclusifs) |
|---|---|---|---|---|---|
| **L0** | Socle : projet, contrat, modèle, scénarios, types | P0 | 45 min | — | `pyproject.toml`, `.python-version`, `.gitignore`, `README.md`, `NOTES.md`, tous les `__init__.py`, `src/pf/{config,contract,model,scenario}.py`, `src/pf/spectrum/base.py`, `tests/conftest.py`, `tests/fixtures/contract_*.jsonl`, `tests/test_{contract,model,scenario}.py` |
| **L1** | Calibration | P3 | 30 min | L0 | `src/pf/calibration.py`, `tests/test_calibration.py` |
| **L2** | Simulateur de messages + `pf-sim` | P0 | 45 min | L0 | `src/pf/sim_msgs.py`, `src/pf/cli/sim.py`, `tests/test_sim_msgs.py` |
| **L3** | Fusion : Kalman, recalage P0, moteur | P0 | 60 min | L0 | `src/pf/fusion/{kalman,p0,tracker}.py`, `tests/test_{kalman,p0,tracker}.py` |
| **L4** | Cœur du détecteur | P1 | 60 min | L0 | `src/pf/detect/detector.py`, `tests/test_detector.py` |
| **L5** | Spectres synthétiques, enregistrement, rejeu | P1 | 45 min | L0 | `src/pf/spectrum/{sim,replay}.py`, `tests/test_{spectrum_sim,replay}.py` |
| **L6** | Backend RSA306B + `pf-rsa-check` | P2 | 60 min | L0 | `src/pf/spectrum/rsa.py`, `src/pf/cli/rsa_check.py`, `tests/test_rsa_source.py` |
| **L7** | Backend de repli `hackrf_sweep` | P4 | 30 min | L0 | `src/pf/spectrum/hackrf.py`, `tests/test_hackrf.py`, `tests/fixtures/hackrf_sweep_sample.csv` |
| **L8** | Serveur + tableau de bord | P0 | 60 min | L0 | `src/pf/ui/server.py`, `src/pf/ui/static/*`, `tests/test_server.py` |
| **L9** | `pf-detect` (câblage) | P1 | 45 min | L1 L4 L5 L6 L7 | `src/pf/cli/detect.py`, `tests/test_cli_detect.py` |
| **L10** | `pf-fusion`, API de calibration, `pf-calibrate` | P0/P3 | 45 min | L1 L3 L8 | `src/pf/cli/{fusion,calibrate}.py`, `src/pf/ui/calibration_api.py`, `tests/test_{cli_fusion,calibration_api}.py` |
| **L11** | Bout en bout en temps virtuel + réglage de la fusion | P0 | 60 min | L2 L3 | `tests/test_e2e_engine.py` ; peut ajuster les **valeurs par défaut** dans `src/pf/fusion/*.py` (seul lot de la vague 2 à y toucher) |
| **L12** | Rejeu, scripts, documentation, test de fumée multi-processus | P5 | 45 min | L9 L10 L11 | `src/pf/cli/replay.py`, `scripts/*.sh`, `docs/RUNBOOK.md`, `README.md`, `tests/test_{replay_cli,smoke_processes}.py` |

Si L9 doit démarrer avant que L6 ou L7 soient fusionnés, il importe ces backends paresseusement (à l'intérieur de la branche `--source rsa` / `hackrf`) et son test ne couvre que `sim`, `replay` et `--fake-rsa` si disponible.

**Critères d'acceptation** (la commande doit sortir en code 0) :

**L0** — `uv sync && uv run pytest tests/test_contract.py tests/test_model.py tests/test_scenario.py && uv run ruff check src tests`
- Toutes les lignes de `contract_valid.jsonl` se décodent, toutes celles de `contract_invalid.jsonl` lèvent `ContractError`.
- `encode` : clés dans l'ordre du contrat, toutes présentes, `NaN` → `null`, fin de ligne. Aller-retour des deux exemples de §5.1.
- Aller-retour `UdpSender` → `UdpReceiver` sur port éphémère. `decode_datagram` avec deux lignes valides et une invalide renvoie `(2 messages, 1)`.
- Modèle : `power_at(range_from_power(p)[0]) == p` à 1e-6 près ; −6,02 dB double la distance (`n = 2`) ; sigma = 0,69 × distance avec les défauts ; bornes [1, 5000] m.
- Scénario `demo` : `range_at(5) is None`, `range_at(15) == 200`, `range_at(40) == 120`, `velocity_at(40) == -4.0`, `range_at(66) == 25`, `range_at(72) == 10`, `velocity_at(75) == 2.5`, `range_at(78) == 25`, `range_at(97) == 95`, `present(116) is False`.
- `conftest.py` fournit `free_udp_port` (port éphémère) et `rng` (`numpy.random.default_rng(0)`).

**L1** — `uv run pytest tests/test_calibration.py`
- Points exacts tirés d'un modèle (`P0 = −34`, `n = 2,3`) à 20, 50, 100 m : `fit` retrouve `P0` et `n` à 0,1 près, étiquette `"p0+n"`.
- Une seule distance : `n == 2.0`, étiquette `"p0"`. Points donnant `n = 5` : borné à 4,0, étiquette `"p0+n(clamped)"`.
- `add_point` puis `load` : même modèle ; l'écriture est atomique ; fichier corrompu ou absent → modèles par défaut sans exception.
- `slant_range(20, 10) ≈ 22.36`.

**L2** — `uv run pytest tests/test_sim_msgs.py`
- Même graine → suites identiques. Temps strictement croissants.
- `none` : aucun `detected=true`. `demo` : `rsa` détecté seulement entre `t_on` et `t_off` (± 2 s) ; `radar` détecté seulement quand la vérité est sous 30 m ; cadences à 10 % des valeurs nominales.
- Tous les messages passent `decode(encode(m))`. `doppler_hz` et `v_radial_mps` de signes opposés.
- `pf.cli.sim.main([... "--speed", "20", "--max-seconds", "2", "--port", <éphémère>])` envoie des datagrammes valides reçus par un `UdpReceiver`.

**L3** — `uv run pytest tests/test_kalman.py tests/test_p0.py tests/test_tracker.py`
- Kalman : cible à vitesse constante, 20 mesures (σ = 2 m) → erreur < 1,5 m et vitesse à 0,5 m/s près ; une mesure à +100 m est rejetée ; `peek` ne modifie pas l'état ; covariance symétrique et positive après 1 000 pas.
- Recaleur : décalage réel −4 dB, référence exacte, 20 mises à jour bruitées (σ = 3 dB) → `offset_db` à 1,5 dB près et `sigma_db` < 1,5.
- Moteur : un message radar `detected:false` avec `v_radial_mps = 0.0` ne change ni la vitesse ni la distance de la piste ; sans message → `no_drone` / `none` ; `rsa` seul → `passive`, distance vraie dans ± 2 σ ; radar seul → `radar_only` ; les deux → `confirmed` et σ < 3 m ; silence → `coasting` après 3 s puis `no_drone` après 8 s ; 5 rejets de suite → réinitialisation ; drapeaux `approaching` corrects pour −3, 0, +3 m/s ; message Doppler seul sans piste → pas d'exception, pas de piste ; `state(t)` appelé deux fois donne le même résultat ; `state_to_dict` passe `json.dumps`.

**L4** — `uv run pytest tests/test_detector.py`
- `baseline` → `armed` après `baseline_s`. Pendant l'apprentissage, `detected` reste faux.
- **Fausses alertes** : 300 s simulées de bruit + Wi-Fi en rafales (probabilité 0,3), 3 graines : zéro détection.
- **Détection** : émetteur plat de 10 MHz à 5,800 GHz, 10 dB au-dessus du bruit par case, apparaissant après l'apprentissage : détecté en moins de 2 s, `kind == "continuous"`, centre à 0,5 MHz près, largeur à 2 MHz près, `p_dbm` à 1,5 dB de la puissance totale injectée.
- Émetteur de 1 MHz : pas de détection. Émetteur à 50 % de rapport cyclique : détecté avec `kind == "bursty"`. Émetteur fort posé sur un canal Wi-Fi de la référence : détecté.
- Relâchement après exactement `release` évaluations sans groupe. `ignore_hz` masque bien la bande. Aller-retour `Reference.save` / `load`. Trame sur une autre grille : interpolée, un seul avertissement.

**L5** — `uv run pytest tests/test_spectrum_sim.py tests/test_replay.py`
- Grille constante, croissante, dans `BANDS_HZ`, pas de 200 kHz. Même graine → mêmes trames. Temps virtuel : 100 trames en moins de 1 s.
- Scénario `hover`, `shadow_sigma_db=0`, `wifi=False` : la puissance intégrée sur la bande du drone (moyenne linéaire sur 5 s) vaut `true_model.power_at(15)` à 1 dB près. Scénario `none` : pas d'excès dans la bande.
- Enregistrer 50 trames puis rejouer : tableaux identiques, métadonnées conservées.

**L6** — `uv run pytest tests/test_rsa_source.py`
- Plan par défaut = `(2.42e9, 2.46e9, 5.745e9, 5.785e9, 5.825e9, 5.865e9)`.
- Avec `FakeRsaDevice` : trames à grille croissante, dans les bandes, pas de 200 kHz, `calibrated=True` ; un émetteur (5,800 GHz, 10 MHz, −60 dBm au total) ressort avec une puissance intégrée à 1 dB près ; `overrange` d'un segment remonte dans la trame.
- Une erreur d'acquisition isolée est réessayée ; deux de suite lèvent `RsaError`.
- `TekRsaDevice(lib_dir=<dossier vide>)` lève `RsaError` avec un message qui nomme le fichier manquant et le dossier cherché (pas une trace `ImportError` brute).
- `pf.cli.rsa_check.main(["--fake"]) == 0`.

**L7** — `uv run pytest tests/test_hackrf.py`
- `parse_sweep_line` : ligne valide, ligne tronquée (→ `None`), valeur `-inf`.
- `group_sweeps` sur la fixture (3 balayages, lignes dans le désordre) : 2 trames complètes au moins, fréquences croissantes, cases hors bandes retirées.
- `sweep_command()` contient `-f 2400:2480`, `-f 5720:5900`, `-w 200000`. `HackrfSweepSource(lines=...)` ne lance aucun sous-processus.

**L8** — `uv run pytest tests/test_server.py`
- `GET /` renvoie 200 et du HTML ; **aucun fichier de `static/` ne contient d'URL `http://` ou `https://`** (test par recherche de texte).
- Avec un moteur bouchon : un datagramme valide envoyé sur le port UDP éphémère du serveur atteint `on_message` en moins de 1 s ; un datagramme invalide atteint `on_error` ; les deux sont dans le journal JSONL.
- `GET /api/state` et `GET /api/history` renvoient du JSON conforme. `WS /ws` envoie l'historique puis au moins deux états.
- Un message `rsa_spectrum` et un `truth` envoyés sur le port annexe ressortent dans `/api/state`.

**L9** — `uv run pytest tests/test_cli_detect.py`
- `--source sim --scenario demo --no-realtime --baseline 8 --max-seconds 130` avec puits injecté : tous les messages sont des `RsaMsg` valides, espacés de 0,5 s ; `detected` faux avant `t_on` ; vrai pendant au moins 90 % de `[t_on + 3 s, t_off]` ; centre à 1 MHz de 5,800 GHz ; `range_m` non nul quand détecté ; au moins un `rsa_spectrum` d'au plus 512 points.
- `--save-ref` écrit le fichier ; relancer avec `--ref` saute l'apprentissage. `--record` puis `--source replay` donne les mêmes détections.
- Modifier `calibration.json` en cours de route change les `range_m` suivants.
- Un petit test UDP réel sur port éphémère.

**L10** — `uv run pytest tests/test_cli_fusion.py tests/test_calibration_api.py`
- `pf-fusion` démarre sur ports éphémères avec le vrai `FusionEngine`, reçoit des messages de `generate(...)`, et `/api/state` reflète le verdict attendu.
- `POST /api/calibration/point` avec assez de messages `rsa` récents : point ajouté, modèle réajusté, fichier écrit, `engine.set_models` appelé ; avec trop peu de messages : 409.
- `pf-calibrate show` et `add` fonctionnent contre le serveur de test.

**L11** — `uv run pytest tests/test_e2e_engine.py`
Alimenter `FusionEngine` avec `generate(SCENARIOS[...], seed=s)` pour `s` de 0 à 4, en temps virtuel, état échantillonné à 5 Hz. Sur `demo` :
- (a) jamais `detected` avant `t_on` ; `detected` au plus tard 3 s après.
- (b) sur `[67, 77] s` (radar actif) : erreur quadratique moyenne de distance < 3 m ; verdict `confirmed` sur au moins 80 % des échantillons.
- (c) sur `[25, 58] s` (passif seul, avant recalage) : distance à un facteur 3 de la vérité sur au moins 90 % des échantillons ; vérité dans ± 3 σ annoncés sur au moins 90 %.
- (d) sur `[88, 110] s` (passif seul, après recalage) : erreur relative médiane < 30 % **et** inférieure à celle de (c) ; à `t = 82 s`, `|p0_offset_db − (−4)| < 2` et `p0_updates ≥ 5`.
- (e) `no_drone` au plus tard 10 s après `t_off`.
- (f) sur `[67, 77] s` : aucun saut de distance > 8 m entre deux échantillons (les aberrations radar sont rejetées).
- Scénario `none` : jamais détecté. `far` : verdict `passive`, jamais `confirmed`. `hover` : verdict `passive`, jamais `confirmed` (cible immobile, invisible au radar), vérité dans ± 3 σ annoncés sur au moins 90 % du temps.

**L12** — `uv run pytest && bash -n scripts/*.sh`
- `tests/test_smoke_processes.py` : lance `pf-fusion` puis `pf-sim --scenario approach --speed 10` en sous-processus sur ports libres ; `/api/state` passe par `detected: true` en moins de 15 s ; tout s'arrête proprement (pas de processus orphelin).
- `pf-replay` rejoue un journal produit par le serveur et le moteur retrouve le même verdict final.
- `scripts/demo_sim.sh` : lance `pf-fusion`, `pf-detect --source sim --scenario demo` et `pf-sim --only radar --scenario demo` avec la même origine de temps, affiche l'URL, et tue tout sur Ctrl-C. Ajouter à `pf-detect` et `pf-sim` ce qu'il faut pour partager l'origine (`--t0`), en le notant dans `NOTES.md`.
- `scripts/run_live.sh` : `pf-fusion` + `pf-detect --source rsa` avec les options du runbook. `scripts/demo_tmux.sh` : même chose dans des volets tmux (tmux 3.8 est installé).
- `README.md` : installation en 3 commandes, démo simulée, limites connues. `docs/RUNBOOK.md` : le §10 de cette spec, mis à jour avec les commandes réellement implémentées.

### 9.4 Bonus (vague 4, dans cet ordre, un lot chacun, 30–45 min)

| ID | Contenu | Fichiers |
|---|---|---|
| B1 | Panneau « Calibration » dans la page : distance au sol, altitude, bouton « Mesurer 15 s », tableau des points, résidus | `src/pf/ui/static/*` |
| B2 | Chute d'eau (spectrogramme défilant) sous le spectre | `src/pf/ui/static/*` (après B1) |
| B3 | Verrouillage de bande : une fois la cible confirmée, intégrer `p_dbm` sur une bande figée, et ne balayer que les segments RSA qui la contiennent (un balayage complet sur cinq) pour mesurer plus vite | `src/pf/detect/detector.py`, `src/pf/spectrum/rsa.py`, leurs tests |
| B4 | `pf-report FICHIER.jsonl` : rejoue un journal et écrit un résumé (durées de détection, distance min, décalage P0 final) en Markdown | `src/pf/cli/report.py` (+ entrée dans `pyproject.toml`, seul cas autorisé) |
| B5 | Alerte sonore et plein écran clignotant à la première détection confirmée, désactivable | `src/pf/ui/static/*` (après B2) |
| B6 | Suivi de plusieurs émetteurs dans le détecteur (liste dans le canal annexe, la plus forte dans le contrat) | `src/pf/detect/detector.py` (après B3) |

### 9.5 État attendu au réveil

- `main` contient tous les lots fusionnés, `uv run pytest` vert, `uv run ruff check src tests` propre.
- `scripts/demo_sim.sh` raconte l'histoire du §1 sur `http://localhost:8000`.
- `NOTES.md` dit, en tête et en dix lignes au plus : ce qui marche, ce qui manque, ce qui a dévié de la spec, et la première commande à lancer.
- `docs/RUNBOOK.md` est à jour.

---

## 10. Runbook pour demain matin

> L12 recopie cette section dans `docs/RUNBOOK.md` en corrigeant les commandes d'après ce qui a été réellement implémenté.

### 10.1 Au réveil (5 min, sans matériel)

```bash
cd /home/nathan/hackdrone/passive-fusion
head -20 NOTES.md                 # ce qui marche, ce qui manque
uv sync --extra rsa && uv run pytest
bash scripts/demo_sim.sh          # puis ouvrir http://localhost:8000
```

Si la démo simulée raconte l'histoire du §1, le plan B existe déjà. Montrer `--only radar` / `--only rsa` à l'équipe radar pour qu'elle teste sa chaîne contre l'affichage.

### 10.2 Brancher le RSA306B (budget : 1 h, pas plus)

1. Port **USB 3.0** du PC (obligatoire), câble d'origine. Attendre le voyant vert.
2. `lsusb -d 0699:` doit afficher une ligne Tektronix.
3. `uv run pf-rsa-check` doit finir par un résumé (balayages/s, plancher de bruit par bande, saturation non).

| Symptôme | Action |
|---|---|
| `lsusb` ne voit rien | Autre port USB 3 (bleu), autre câble, rebrancher. Pas de hub. |
| `RsaError: libRSA_API.so introuvable` | Refaire l'étape 1 de `INSTALL-passive-fusion.md` ; vérifier `ls /home/nathan/hackdrone/vendor/tekrsa/` |
| Erreur au chargement de la bibliothèque | `ldd /home/nathan/hackdrone/vendor/tekrsa/libRSA_API.so \| grep "not found"` et installer ce qui manque |
| « Unable to open Cypress configuration file » | `/etc/cyusb.conf` manque (étape 1 de l'installation) |
| Appareil vu par `lsusb` mais connexion refusée | Règle udev : `ls -l /etc/udev/rules.d/Tektronix.rules`, puis `sudo udevadm control --reload-rules && sudo udevadm trigger`, rebrancher |
| Erreur dans un appel du wrapper (nom d'argument, valeur de retour) | Corriger **uniquement** `TekRsaDevice` dans `src/pf/spectrum/rsa.py` ; le reste est testé sur mock |
| Blocage complet, la bibliothèque ignore Ctrl-C | `pkill -9 -f pf-detect`, rebrancher l'appareil |
| Moins de 3 balayages par seconde | Passer `--window 2` à `pf-detect` ; envisager une seule bande avec `--bands` |
| Saturation (`overrange`) | Monter `--ref-level` à −20 puis −10 ; éloigner l'antenne du PC et des téléphones |

Au bout d'une heure sans succès, décision d'équipe entre deux replis :
- reprendre le HackRF pour l'écoute passive (`pf-detect --source hackrf`), et le radar n'a plus d'émetteur ;
- garder le radar réel et faire tourner la chaîne passive en simulation (`pf-detect --source sim`). Le pied de page du tableau de bord affiche alors « récepteur : sim » : le dire au jury.

### 10.3 Antenne et placement

- L'entrée du RSA306B est en **type N** : il faut un adaptateur N mâle → SMA femelle, et une antenne 2,4 / 5,8 GHz. Les antennes ALFA du comptoir sont probablement en RP-SMA : prévoir l'adaptateur RP-SMA → SMA.
- Poser l'antenne du RSA à moins de 2 m des antennes radar, dégagée, à plus de 2 m du PC et des téléphones (leur Wi-Fi émet dans les bandes écoutées).
- Liaison Pi → PC : de préférence par câble Ethernet. Si c'est du Wi-Fi, préférer un canal 5 GHz bas (36 à 64), hors de 5725–5885 MHz.

### 10.4 Lancer la chaîne réelle

```bash
# Terminal A — fusion et affichage (à lancer en premier)
uv run pf-fusion --cal runs/calibration.json
# Terminal B — écoute passive. AUCUN drone ni radiocommande allumé pendant les 30 s de référence.
uv run pf-detect --source rsa --baseline 30 --save-ref runs/reference.npz --record runs/spectra-$(date +%H%M).npz
# Relances suivantes, sans refaire la référence :
uv run pf-detect --source rsa --ref runs/reference.npz --record runs/spectra-$(date +%H%M).npz
```

Laisser tourner 5 minutes sans drone : il ne doit y avoir aucune alerte. Sinon, dans l'ordre : reprendre la référence, monter `--margin` de 5 à 8, exclure le 2,4 GHz (`--ignore 2400:2480`).

### 10.5 Premier vol : regarder avant de calibrer

Demander au télépilote : quel drone, quelle bande (2,4 ou 5,8 GHz), et s'il peut **figer la bande** (beaucoup de drones changent de bande tout seuls). Regarder le spectre à l'écran : bande détectée, largeur, type « continu » ou « rafales ». Si le drone émet hors des bandes écoutées, relancer avec `--bands`.

### 10.6 Calibration en vol (10 min de créneau)

Drone en stationnaire à 10 m de haut, à 20 m, 50 m puis 100 m au sol de l'antenne (distances mesurées au décamètre ou au GPS du téléphone). À chaque palier :

```bash
uv run pf-calibrate add --ground 20 --alt 10 --seconds 15
uv run pf-calibrate show      # n attendu entre 1,8 et 3 ; résidu sous 4 dB
```

Si `n` sort de cette plage ou qu'un point est aberrant : `uv run pf-calibrate reset --band 5g8` et recommencer. Une calibration à un seul point (n fixé à 2) vaut mieux que pas de calibration.

### 10.7 Brancher le radar

L'équipe radar envoie vers `<IP du PC>:5005`. Test depuis le Pi, sans le radar :

```bash
echo '{"src":"radar","t":0,"detected":false}' | nc -u -w1 <IP_DU_PC> 5005
```

La pastille « Radar » du tableau de bord passe au vert. Sinon : même réseau ? bonne IP (`ip -4 -br addr` sur le PC) ? `pf-fusion` lancé avec `--bind 0.0.0.0` (défaut) ? Aucun pare-feu n'est actif sur le PC à ce jour. Si le signe de la vitesse radar est inversé (la fusion dit « s'éloigne » quand le drone approche) : relancer `pf-fusion --radar-v-sign -1`.

En attendant le vrai radar : `uv run pf-sim --only radar --scenario demo`.

### 10.8 Démo et secours

- Tout ce qui arrive est journalisé dans `runs/msgs-*.jsonl`. Après un bon vol : `uv run pf-replay runs/msgs-XXXX.jsonl` rejoue la séquence à l'identique. C'est la démo de secours si le créneau de vol saute.
- Ordre de repli pour la démo : vol réel → rejeu d'un vol réel → `scripts/demo_sim.sh`.

---

## 11. Points ouverts et risques

### 11.1 Points ouverts, avec le défaut à appliquer sans demander

| Question | Défaut |
|---|---|
| Version de l'API Tektronix | V1.0.0014 (celle pour laquelle le wrapper est écrit) |
| Quelles bandes écouter | 2400–2480 et 5725–5885 MHz, modifiables par `--bands` |
| Signe de `v_radial_mps` côté radar | `dR/dt` (négatif en approche) ; `FusionConfig.radar_v_sign` et `--radar-v-sign` pour inverser |
| Cadence des messages radar | Inconnue : la fusion accepte toute cadence de 0,5 à 50 Hz |
| Le message radar porte-t-il toujours `range_sigma_m` | Si nul : 2,5 m |
| Ambiguïté de distance du radar (150 m) | Ignorée : le radar ne détecte rien au-delà de ~30 m |
| Heure utilisée par la fusion | Heure d'arrivée ; `--use-msg-time` sinon |
| Niveau de référence du RSA | −30 dBm |
| Plusieurs drones en vol en même temps (c'est le cas au stand vol) | On suit l'émetteur le plus fort ; le multi-cible est le bonus B6 |
| Langue de l'interface | Français ; code, commentaires et noms en anglais |

### 11.2 Risques

| Risque | Gravité | Parade prévue |
|---|---|---|
| L'API Tektronix ne se charge pas ou ne se connecte pas sur Arch | Haute | `pf-rsa-check`, budget d'une heure, replis du §10.2 |
| Le wrapper se comporte autrement que son source le laisse penser | Moyenne | Tout est isolé dans `TekRsaDevice` (une centaine de lignes) |
| Fausses alertes dues au Wi-Fi du hackathon | Haute | Référence prise sur place, `--margin`, `--ignore`, 5,8 GHz plus calme |
| Le drone émet ailleurs (5,2 GHz, 868 / 900 MHz) ou change de bande en vol | Moyenne | `--bands` ; demander au télépilote de figer la bande |
| Sensibilité insuffisante à 5,8 GHz (le RSA306B n'a pas de préampli) | Moyenne | Antenne directive ou amplificateur faible bruit si disponibles ; la portée annoncée sera celle mesurée |
| Le drone régule sa puissance d'émission | Moyenne | Le modèle distance devient faux ; le recalage par le radar corrige en partie ; l'incertitude affichée reste large |
| Orientation du drone, multitrajets, masquage par le corps du drone | Certaine | C'est le sigma de 4 à 6 dB du modèle ; toujours afficher l'incertitude |
| Le radar déclenche sur des personnes qui marchent | Haute | Verdict `radar_only` en orange, jamais « drone » sans le passif |
| Cadence de balayage trop lente pour la fenêtre de 1 s | Moyenne | `--window`, une seule bande, bonus B3 |
| La nuit ne suffit pas pour tous les lots | Moyenne | Ordre des priorités du §2 ; chaque niveau est utilisable seul |
| Deux agents modifient le même fichier | Faible | Fichiers exclusifs par lot, `pyproject.toml` figé après L0 |

### 11.3 D'où viennent les faits de cette spec

- Machine : inventaire fait le 12/12 (uv, git, Python 3.12 via uv, `hackrf` 2026.01.3, `libusb` 1.0.30, tmux présents ; aucun pare-feu actif ; horloge synchronisée ; ports USB 3 présents ; rien de branché).
- API Tektronix et wrapper : lus dans les notes de version Tektronix, le fichier d'installation de l'archive V1.0.0014, et le source de `tekrsa-api-wrap` 2.0.1. **Rien n'a été exécuté contre un appareil.**
- Tout le reste (seuils, modèles par défaut, portées) : estimations à confronter au terrain.
