# Cerbère

Repérer et localiser un drone par trois sens : la radio, ce que le drone annonce de lui-même, et l'image.
L'écoute et l'image sont passives. Seul le radar Doppler de `hackdrone/radar` émet.

```mermaid
flowchart LR
    sdr["Poste SDR<br/>2,4 et 5,8 GHz"]
    tel["Téléphones Android<br/>Wi-Fi, Bluetooth, Remote ID"]
    cam["Trois caméras"]

    sdr --> hackdrone["hackdrone<br/>détection radio"]
    hackdrone --> relais["noeud-large-bande<br/>relais"]
    relais --> serveur
    tel --> agent["agent-telephone<br/>application Android"]
    agent --> serveur

    serveur["app-tactique<br/>fusion et localisation"] --> carte["Carte tactique<br/>pistes, zones probables, journal"]

    cam --> video["multi-cam<br/>trajectoire 3D"]
    carte -.->|"drone dans le champ :<br/>vidéo à récupérer"| video
```

## Où est quoi

| Dossier | Rôle | Avec quoi |
|---|---|---|
| [`app-tactique/`](app-tactique) | Serveur de fusion, simulateur, carte tactique | Bun, TypeScript, MapLibre |
| [`agent-telephone/`](agent-telephone) | Le téléphone devient un capteur | Kotlin, Android 8+ |
| [`hackdrone/`](hackdrone) | Détection radio au SDR, radar Doppler | Python |
| [`noeud-large-bande/`](noeud-large-bande) | Relais entre le poste SDR et le serveur | Python |
| [`multi-cam/`](multi-cam) | Suivi vidéo à plusieurs caméras : synchronisation, calibration, détection, triangulation | Python, OpenCV, YOLO |
| [`catalogue-drones/`](catalogue-drones) | Fiches des protocoles, identification des signaux | JSON, Python |
| [`prototypes/`](prototypes) | Essais : nœuds RTL-SDR, WebUSB et Wi-Fi, radar HackRF, simulations | Python, TypeScript |
| [`docs/`](docs) | Études et protocole commun | HTML, Markdown |

## Démarrer

```bash
cd app-tactique && bun install && bun run demo
```

La carte est servie sur `http://localhost:8780`, avec un scénario simulé.

```bash
cd multi-cam && pip install -r requirements.txt && python main.py
```

Le suivi vidéo lit les vidéos déclarées dans `config.py`, à poser dans `multi-cam/`, et écrit dans `multi-cam/outputs/`.

```bash
cd hackdrone/passive-fusion && uv sync --extra rsa && bash scripts/demo_sim.sh
```

La détection radio tourne sans matériel sur `http://localhost:8000`.

## Aller plus loin

- Études : ouvrir [`docs/index.html`](docs/index.html) dans un navigateur.
- Protocole entre capteurs, serveur et écrans : [`docs/PROTOCOLE.md`](docs/PROTOCOLE.md).
