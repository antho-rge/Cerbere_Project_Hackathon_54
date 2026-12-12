You are worker `l4-chan`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l4-chan`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L4 « Découpage en canaux » (spec §5.3, §5.4, §8 L4) — cœur DSP
Fichiers : `src/radar/channelizer.py`, `tests/test_channelizer.py`. Interface **imposée** : voir `_interfaces.md` (`Channelizer`, `ChannelizerOutput`).
Tes tests fabriquent leurs signaux **eux-mêmes en numpy** (pas d'import de `sim.py`, écrit en parallèle).

Algorithme : exactement §5.4 (étage 1 table précalculée périodique sur 2 400 échantillons + moyenne par 24 → 100 kHz ; acquisition FFT Hann zéro-complétée à 32 768, pic dans ±40 kHz, interpolation parabolique ; étage 2 NCO à phase continue + moyenne par 100 → 1 kHz ; suivi `δ̂ += 0.5·f_res` ; perte d'accrochage > 20 dB de chute ou |f_res| > 300 Hz ⇒ réacquisition au bloc suivant, `locked=False`).
Décisions imposées pour l'invariance au découpage (§5.4 dernier paragraphe) :
- `process(x)` rend **toujours** `len(x)//2400` échantillons lents par ton (lève `ValueError` si `len(x) % 2400`).
- Le « bloc » de suivi est un bloc **interne fixe** de 100 échantillons lents (0,1 s), compté globalement depuis le début ; les sommes partielles (Σ z[n+1]·conj z[n], niveau) sont reportées d'un appel à l'autre, si bien que traiter 1 s en 1 appel ou en 10 donne le même résultat (à 1e-4 relatif hors transitoire). Ne mets à jour δ̂ qu'aux frontières de bloc interne.
- L'acquisition a besoin de 0,1 s de flux à 100 kHz (10 000 échantillons) : bufferise entre appels si nécessaire ; avant la première acquisition, sors des échantillons nuls avec `locked=False`. Avec des appels de 240 000 (cas nominal), l'acquisition se fait sur le premier bloc et ce bloc sort déjà accroché.
- Niveau de référence pour la perte d'accrochage = niveau moyen |z| du bloc d'acquisition.
Performance : vectorisé numpy (pas de boucle Python par échantillon) ; ≥ 5× temps réel sur PC avec K=2.

## Done when
Tests §8 L4 (signal = deux tons aux `rx_offsets_hz` du profil `wide` + écart commun de 7,3 kHz + dérive 2 Hz/s + bruit) : forme `(2, n/2400)` ; δ̂ à ±10 Hz de la vérité après acquisition ; |z_k| constant à ±1 % ; niveau rapporté à ±0,5 dB ; modulation d'amplitude de 1 % à 30 Hz retrouvée dans |z_k| à ±10 % ; découpage indifférent (1×2 400 000 vs 10×240 000 vs blocs de 24 000) ; chute de 30 dB d'un ton ⇒ `locked=False` puis réaccrochage quand il revient ; `clip_fraction` correct ; test `@pytest.mark.slow` débit ≥ 5× temps réel. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
