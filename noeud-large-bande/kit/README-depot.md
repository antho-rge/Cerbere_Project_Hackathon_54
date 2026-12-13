# relais-sdr : hackdrone vers la plateforme de l'équipe

Envoie à la carte tactique en ligne ce que `passive-fusion` détecte, en un lancement. Écoute seule : aucune émission.

```bash
git pull                     # récupérer la dernière version
./relais-sdr/demarrer.sh     # lance passive-fusion (scripts/run_live.sh) puis le relais ; Ctrl-C arrête les deux
```

- Le jeton de la plateforme est demandé une seule fois, en saisie masquée, puis gardé dans `relais-sdr/jeton.txt` (ignoré par git).
- La plateforme et la position de l'antenne sont dans `relais-sdr/relais.env`. Changer `POSITION` si l'antenne est ailleurs.
- Si `passive-fusion` tourne déjà, seul le relais démarre.
- HackRF : `./relais-sdr/demarrer.sh --source hackrf`. Sans récepteur : `--source sim` (un drone simulé apparaît alors sur la carte de l'équipe).
- Capture I/Q et analyse de la famille de signal : `./relais-sdr/demarrer.sh --iq` (désactivée par défaut, voir `passive-fusion/docs/IQ.md`).

Ce qui part vers la plateforme : une détection par émetteur et par seconde (fréquence, largeur, niveau, distance et son origine, vitesse radiale, famille de signal quand elle est mesurée), le spectre en continu par bande, et un extrait I/Q par émetteur et par minute quand la capture est active.

Notice complète : [LISEZMOI.md](LISEZMOI.md). Prompt prêt à donner à Claude sur ce PC : [PROMPT-CLAUDE.md](PROMPT-CLAUDE.md).

Vérifier sans matériel : `cd relais-sdr && uv run --python 3.12 --extra dev pytest -q`.
