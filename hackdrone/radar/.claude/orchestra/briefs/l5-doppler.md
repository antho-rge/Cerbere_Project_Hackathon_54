You are worker `l5-doppler`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l5-doppler`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L5 « Détection, Doppler, distance, signe » (spec §5.3, §5.5, §5.6, §8 L5) — cœur DSP
Fichiers : `src/radar/doppler.py`, `tests/test_doppler.py`. Interface **imposée** : voir `_interfaces.md` (`DopplerProcessor.process_frame`).
Tes tests construisent directement `z_k[n] = e^{jφ[n]}·(A_k + B·e^{jψ_k[n]}) + bruit` à 1 kHz (pas d'import de `sim.py` ni `channelizer.py`, écrits en parallèle), avec `ψ_k[n] = −2π·f_k·(2R(t) − L)/c`, `arg A_k = −2π f_k L / c` (cohérent avec le simulateur) et `φ` = marche aléatoire forte (0,01 rad par échantillon lent).

Algorithme : exactement §5.5 et §5.6 (enveloppe, détrend linéaire, Hann, rfft nfft=1024, bruit médian/ln 2, spectre combiné, règle anti-fouillis lent sur la bande élargie, interpolation parabolique sur log S, distance par Δθ entre tons extrêmes, `range_m = R + baseline_m/2 + range_offset_m`, σ_R, conditions de publication, signe `mt` → `iq` → `prev` (< 1 s) → `default`, `doppler_hz = s·f̂`, `v_radial_mps = −doppler_hz·λ/2`). Profil `cw` (K=1) : pas de distance. Utilise `cfg.effective_max_range_m` si présent (sinon `max_range_m or unambiguous_range_m/2`).
Raisons (`reason`) : "" si détecté, sinon "below_threshold", "slow_clutter", "unlocked", "clipping". `sign_source="none"` si non détecté.
Précalcule fenêtre, bandes et indices dans `__init__` (≈ 8 trames/s sur une Pi : reste léger).
Si un cas de test échoue alors que l'implémentation suit la spec, vérifie d'abord ton générateur de test (convention de signe §2.11 : approche ⇒ doppler_hz > 0 ⇒ v_radial < 0) avant de toucher l'algorithme ; s'il faut dévier de la spec, note-le dans `docs/DECISIONS.md` avec la raison.

## Done when
Tous les cas du §8 L5 en tests (approche −5 m/s R=25 ; éloignement +6 m/s R=20 ; `legal` R=25 ±6 m ; SNR≈8 dB non détecté ; un ton sous 10 dB ⇒ range None ; bruit seul 2 000 trames ⇒ 0 détection ; 1,4 m/s fort ⇒ `slow_clutter` ; `cw` signe `iq` sans bruit de phase et pas d'exception avec ; `range_offset_m=3` décale de 3 m), plus `locked=False` ⇒ unlocked et clipping. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
