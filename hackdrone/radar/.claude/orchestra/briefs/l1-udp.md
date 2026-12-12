You are worker `l1-udp`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l1-udp`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L1 « Contrat UDP » (spec §4, §6.6, §8 L1) — c'est le MVP-1, priorité absolue
Fichiers : `src/radar/messages.py`, `src/radar/fake_udp.py`, `src/radar/listen.py`, `fixtures/radar_messages.jsonl`, `fixtures/rsa_message_example.jsonl`, `tests/test_messages.py`, `tests/test_fake_udp.py`.
- Les fixtures : exactement les lignes du §4 (copier-coller, `\n` final).
- `detection_to_message` : ordre des clés `KEYS`, arrondis du §4, `doppler_hz = v_radial_mps = 0.0` si non détecté, `range_sigma_m` nul ssi `range_m` nul (si l'un manque, les deux à null), jamais `-0.0` (ajoute `+ 0.0` après arrondi), valeur non finie : `range`→null, autres→0.0.
- `validate` strict : clés exactes et dans l'ordre, types (bool pour detected ; int ou float pour les nombres mais pas bool), `src=="radar"`, pas de NaN/inf, règles null.
- `UdpSender` ne lève jamais sur erreur réseau (compte les erreurs, journalise une fois par minute maxi sur stderr). Option `mirrors`.
- `radar fake` : §6.6 complet, formule locale `snr_db = 16 + 40·log10(22/R)` (pas d'import de `link.py`, qui est écrit en parallèle), σ_R du §3.3 avec Δf du profil, `t` = time.time() (en `--no-realtime`, avance de 1/rate par message à partir de l'heure courante). `--stdout` écrit les lignes. Scénarios du §6.6 (`flyby` : 45 m → 6 m à −5 m/s, 3 s stationnaire non détecté, retour à +5 m/s). Bruit gaussien avec `--seed`. Accepte aussi les options communes via `add_common_args` si pratique (au minimum `--host`, `--port`, `--profile`).
- `radar listen` : §6.6, `SO_REUSEADDR`, affiche chaque ligne, `--validate` ne valide que les `src:"radar"` (les messages `rsa` sont affichés sans erreur), code 1 si un radar invalide, code 0 sinon (y compris timeout atteint après au moins... : décide et note — défaut : timeout ⇒ code 0 si aucun message invalide).
- **Port de démo réservé à toi : 5601** (pas 5599, qui peut être pris par un autre dépôt). Les tests utilisent des ports éphémères.

## Done when
- `uv run pytest -q tests/test_messages.py tests/test_fake_udp.py` vert, et tout le dépôt vert. Tests du §8 L1 (fixture 1 reproduite octet pour octet, toutes fixtures radar valident, refus clé manquante / en trop / NaN / range null avec sigma non nul, non détecté ⇒ doppler 0.0), plus un test listen+fake en boucle locale sur port éphémère.
- Démo qui sort en 0 : `uv run radar listen --port 5601 --count 5 --timeout 10 --validate & uv run radar fake --scenario flyby --duration 3 --port 5601 --no-realtime ; wait`.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
