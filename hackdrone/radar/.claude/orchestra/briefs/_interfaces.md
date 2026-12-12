# Interfaces entre lots (fixées par l'orchestrateur — à respecter à la lettre)

Ces interfaces complètent `docs/SPEC.md` là où elle ne fixe pas les signatures. L4, L5 et L7 sont écrits en parallèle : ne les modifie pas.

## `radar.channelizer` (L4)

```python
@dataclass
class ChannelizerOutput:
    z: np.ndarray                 # complex64, shape (K, n_slow) : temps lent à cfg.slow_rate (1 kHz), un rang par ton (ordre de cfg.tones_hz)
    locked: np.ndarray            # bool, shape (K, n_slow) : état d'accrochage de chaque échantillon lent
    level_dbfs: tuple[float, ...] # par ton : 20*log10(mean|z_k|) sur ce bloc ; pleine échelle = amplitude complexe 1.0 ; -inf interdit (plancher -200.0)
    freq_offset_hz: tuple[float, ...]  # par ton : δ̂_k courant (écart mesuré au décalage nominal o_k, Hz)
    clip_fraction: float          # part des composantes I et Q avec |x| >= 1 - 1e-6 (≙ octets cu8 0 ou 255) dans le bloc d'entrée

class Channelizer:
    def __init__(self, cfg: RadarConfig): ...
    def process(self, x: np.ndarray) -> ChannelizerOutput   # x complex64, len(x) multiple de 2400 ; rend exactement len(x)//2400 échantillons lents par ton
    def reset(self) -> None
```

## `radar.doppler` (L5)

```python
class DopplerProcessor:
    def __init__(self, cfg: RadarConfig): ...
    def process_frame(self, z: np.ndarray, t: float, *, locked: bool = True,
                      clip_fraction: float = 0.0,
                      direct_dbfs: tuple[float, ...] = (),
                      freq_offset_hz: tuple[float, ...] = ()) -> Detection
        # z : complex, shape (K, cfg.frame_len) ; t : horodatage du centre de trame (fourni par l'appelant)
        # garde un état interne (dernier signe détecté et son instant, pour sign_source="prev")
    def reset(self) -> None
```
- `locked=False` ⇒ `detected=False`, `reason="unlocked"` ; `clip_fraction > 0.01` ⇒ `detected=False`, `reason="clipping"`. `snr_db` reste calculé et fourni dans ces cas.
- `Detection.tone_snr_db` = 10·log10(snr_k) au pic par ton ; `direct_dbfs` et `freq_offset_hz` recopiés depuis les arguments.
- Valeurs toujours finies (jamais NaN/inf) dans la `Detection` rendue.

## `radar.messages` (L1)

`detection_to_message(det: Detection) -> dict` applique les règles du §4 (arrondis, `0.0` si non détecté, `range_sigma_m` nul ssi `range_m` nul, jamais `-0.0`).
`UdpSender(host, port, mirrors=())`.

## `radar.sim` (L2)

`IQSimulator(cfg, params, targets).read(n) -> complex64` (len n, continu), `truth(t)`, `scenario(name) -> (SimParams, list[Target], duration_s)`.
Le temps du simulateur commence à 0 au premier échantillon lu.
