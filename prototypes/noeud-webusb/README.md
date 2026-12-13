# Nœud « téléphone seul » : RTL-SDR en WebUSB

Une page web statique. Chrome sur Android pilote la clé RTL-SDR branchée en OTG, calcule la FFT dans un Worker et parle le même protocole v1 que le nœud Python : `hello`, `ping`/`pong`, `spectrum`, `detection`, `amplitude`, `iq`, tâches `scan`/`amplitude`/`iq`. Plus besoin de PC ni de Raspberry Pi dans la poche de l'opérateur.

**État honnête.** Tout ce qui ne touche pas l'USB est testé : la page tourne de bout en bout avec la source simulée contre le serveur bouchon (spectre, détection ELRS à 13 canaux, amplitude, I/Q, reconnexion). La couche USB réelle (pilote webrtlsdr) n'a **pas** été essayée cette nuit : aucune clé branchée.

## En une commande, sans matériel

```bash
cd prototypes/noeud-webusb
python3 -m http.server 8080 --bind 127.0.0.1 &
(cd ../noeud-rtlsdr && .venv/bin/python serveur_bouchon.py --port 8765) &
open "http://127.0.0.1:8080/?auto=simule&serveur=ws://127.0.0.1:8765/ws&apparie=n-91bc"
```

Ce qu'on doit voir : l'état passe à « connecté », le spectre 863 à 870 MHz se dessine (moyenne en encre, max-hold en ocre, plancher en pointillé bleu), des lignes `elrs · saut-large · 866.43 MHz · 6833 kHz · SNR 26 dB · 13 canaux · 9.0 ms` arrivent, et le journal montre les tâches `amplitude` puis `iq` envoyées par le serveur bouchon. Relevé de cette nuit dans Chromium (largeur 400 px) : `spectrum 40 · detection 16 · amplitude 78 · iq 13 · perdus 0`.

Essayée aussi contre le serveur de l'app tactique (`../app-tactique`, sans modification de leur code) : nœud `n-web1` accepté, détection `elrs` transformée en piste, tâches `amplitude` reçues et servies, message `clock` (leur extension pour le décalage d'horloge) pris en compte.

Paramètres d'URL utiles : `serveur`, `nom`, `noeud`, `apparie`, `gain`, `ppm`, `auto=simule`. Les champs saisis sont gardés dans le navigateur.

Tests (Bun) du traitement du signal du Worker :

```bash
bun test tests
```

## Architecture

```
index.html ── js/app.js (interface, formulaire, tracé du spectre, verrou d'écran)
                 │
                 ├── js/client.js     WebSocket, hello, ping/pong et décalage d'horloge,
                 │                    reconnexion 1 à 10 s, abandon des spectres si le tampon déborde
                 ├── js/moteur.js     boucle des tâches scan / amplitude / iq, balayage en paliers,
                 │                    seau à jetons pour l'I/Q ; ne connaît qu'une interface RtlDevice
                 │      │
                 │      ├── js/sources.js  ouvrirRtlUsb()  → vendor/webrtlsdr-3.0.7.js (WebUSB)
                 │      │                  ouvrirSimule()  → AppareilSimule (même interface)
                 │      └── js/traitement.worker.js  FFT radix 2, plancher adaptatif, rafales,
                 │                                    signature, max-hold, décimation I/Q
                 └── js/protocole.js  messages du protocole v1
```

La couche USB est isolée derrière l'interface `RtlDevice` de webrtlsdr (`setSampleRate`, `setCenterFrequency`, `setGain`, `setFrequencyCorrection`, `resetBuffer`, `readSamples`, `close`). `AppareilSimule` implémente la même interface avec le même monde que le nœud Python (ELRS EU868 13 canaux, 100 Hz, 8,77 ms, LoRa 500 kHz, plus des rafales LoRaWAN) : passer de l'un à l'autre ne change rien d'autre dans la page. Le traitement est un portage fidèle du nœud Python (mêmes seuils, mêmes règles de signature).

## Bibliothèque WebUSB retenue

| Candidat | État vérifié cette nuit | Choix |
|---|---|---|
| jtarrio/webrtlsdr | dernier commit le 21 oct. 2026, v3.0.7, Apache 2.0, TypeScript, API bas niveau `RTL2832U_Provider` + tuners R820T et R828D, aucune dépendance pour la partie pilote. Moteur de radio.ea1iti.es | **retenu**, vendu dans `vendor/` (voir `vendor/LISEZMOI.md`) |
| sandeepmistry/rtlsdrjs | dernier commit le 1er avril 2018, Apache 2.0, dépend de `usb` (node) et browserify | écarté : abandonné |
| google/radioreceiver | ancêtre des deux, remplacé par le fork de jtarrio | écarté |

## Procédure de test demain, pas à pas

Matériel : téléphone Android avec Chrome à jour, câble ou adaptateur OTG, clé RTL-SDR (R820T ou R828D), PC portable avec `adb`, le faux drone HackRF ou une radiocommande ELRS.

WebUSB n'existe que dans un contexte sécurisé : HTTPS, ou `http://localhost`. Deux façons de servir la page au téléphone.

**A. Par câble USB avec `adb reverse` (le plus simple, recommandé pour le premier essai).** Le téléphone voit le PC comme `localhost`, donc pas besoin de certificat.

1. Sur le téléphone : Options pour les développeurs → Débogage USB activé. Brancher au PC.
2. Sur le PC :
   ```bash
   cd prototypes/noeud-webusb && python3 -m http.server 8080 --bind 127.0.0.1
   adb reverse tcp:8080 tcp:8080
   adb reverse tcp:8765 tcp:8765     # si le serveur (bouchon ou app-tactique) tourne sur le PC, port 8765
   ```
3. Dans Chrome sur le téléphone : `http://localhost:8080/?serveur=ws://localhost:8765/ws`.
4. Bouton « Source simulée » : vérifier que tout marche sur le téléphone lui-même (FFT dans le Worker, débit, chauffe).
5. « Arrêter ». Débrancher le câble du PC, brancher la clé RTL-SDR en OTG. Le téléphone n'a qu'un port : avec la méthode A, il faut un hub OTG alimenté pour garder le câble PC **et** la clé ; sinon passer à la méthode B.
6. « Brancher le RTL-SDR » → Chrome affiche la liste des appareils USB → choisir la clé (RTL2838 / RTL2832U) → accepter.
7. Attendu : le spectre bouge, le journal dit `récepteur rtlsdr-webusb prêt`. Allumer le faux drone à 2 m : détections `elrs`.

**B. En HTTPS par un tunnel (pas de câble, sur le terrain en 4G).**

```bash
cloudflared tunnel --url http://localhost:8080
```

Ouvrir l'URL `https://….trycloudflare.com` affichée dans Chrome Android. Le serveur WebSocket doit alors être en `wss://` (même tunnel côté serveur, ou serveur déjà en HTTPS). Une page HTTPS ne peut pas ouvrir un `ws://` en clair. Toute page HTTPS statique convient aussi (GitHub Pages, ou le serveur de l'app tactique s'il sert ces fichiers).

**Points à vérifier pendant l'essai, dans l'ordre :**

| Test | Résultat attendu | Si ça échoue |
|---|---|---|
| La clé apparaît dans la liste WebUSB | oui | Câble OTG non OTG, ou téléphone sans hôte USB : essayer un autre téléphone |
| `rtlsdr-webusb prêt`, spectre qui bouge | plancher vers −70 à −80 dBFS à 30 dB de gain | Lire l'erreur dans le journal ; `chrome://inspect` depuis le PC pour la console |
| Débit réel | `spectrum` à environ 2 à 3 par seconde | Passer le palier à 200 ms ou la FFT à 512 points |
| Détection du faux drone à 2 m | `elrs`, SNR > 20 dB, rafale ≈ 9 ms | Vérifier le gain, l'antenne, la fréquence |
| Écran éteint | l'acquisition s'arrête : Chrome suspend la page | Garder l'écran allumé (la page demande un verrou d'écran) |
| Chauffe et batterie sur 15 min | à noter | Réduire le débit ou le temps de palier |

## Limites connues

- Chrome uniquement (Chrome, Edge, Opera, Chrome Android). Pas de Firefox, pas d'iOS (aucun WebUSB sur iPhone).
- Page en arrière-plan ou écran éteint : Chrome ralentit ou suspend la page, donc le nœud se tait. La page demande un verrou d'écran (Wake Lock) ; il faut quand même la garder au premier plan.
- Sur Linux, le module noyau `dvb_usb_rtl28xxu` doit être écarté pour que WebUSB puisse prendre la clé. Sur Windows, il faut installer WinUSB avec Zadig. Android et macOS marchent en général sans rien faire (d'après l'aide de Radio Receiver, non vérifié ici).
- Clé RTL-SDR Blog V4 (tuner R828D) : gérée par webrtlsdr d'après son code, non essayée.
- Les polices B612 viennent de Google Fonts ; sans réseau, la page retombe sur une police système (cela s'est produit cette nuit, sans conséquence).
- Les lectures USB se font dans la page principale et le calcul dans le Worker : entre deux paliers la clé n'est pas lue, c'est voulu (balayage par paliers), mais l'I/Q n'est pas un flux continu.

## Sources vérifiées cette nuit

- webrtlsdr, README (Chrome, Edge, Opera, ordinateurs et Android) : https://raw.githubusercontent.com/jtarrio/webrtlsdr/main/README.md
- Radio Receiver, aide sur les pilotes par système : https://raw.githubusercontent.com/jtarrio/radioreceiver/main/apps/radioreceiver/help.html
- WebUSB réservé aux contextes sécurisés : https://developer.mozilla.org/en-US/docs/Web/API/WebUSB_API et https://developer.chrome.com/docs/capabilities/usb
- `http://localhost` est un contexte sécurisé : https://developer.mozilla.org/en-US/docs/Web/Security/Secure_Contexts
- rtlsdrjs (écarté) : https://raw.githubusercontent.com/sandeepmistry/rtlsdrjs/master/README.md
