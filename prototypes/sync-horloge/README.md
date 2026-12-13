# sync-horloge

POC de synchronisation d'horloge nœud ↔ serveur pour le protocole v1 (`ping` / `pong`). Il estime l'offset et le délai, filtre la gigue avec la règle du délai minimal sur une fenêtre glissante, compense la dérive, et affiche le tout en direct dans une page web. Un mode simule la gigue et l'asymétrie d'un réseau 4G ou 5G, pour voir l'erreur qui reste.

Étude associée : `docs/03-synchronisation/index.html`.

## Lancer

Bun 1.4, aucune dépendance.

```sh
bun run start
```

Ouvrir http://localhost:8787. Le port se change avec `PORT=9000 bun run start`.

Autres commandes :

```sh
bun test
bun run bench
PINGS=120 INTERVAL_MS=1000 bun run bench
```

`bun test` lance les tests du module d'estimation. `bun run bench` fait tourner tous les profils de réseau sans navigateur (300 pings à 100 ms) et écrit les résultats dans `resultats/`. La troisième ligne fait de même au rythme réel d'un ping par seconde, et dure 2 min.

## Ce qu'on doit voir

La page fausse volontairement l'horloge du nœud. Par défaut : −1234,5 ms de décalage et 40 ppm de dérive. On connaît donc la vérité. Pour chaque profil (local, Wi-Fi, 5G, 4G, 4G dégradée), la page montre :

- l'offset estimé, environ +1234,5 ms ;
- l'erreur résiduelle par rapport à la vérité ;
- la borne garantie (± délai / 2) ;
- la gigue ;
- deux graphes en direct : l'erreur de chaque ping brut et de l'estimation filtrée, puis le délai aller-retour.

Le serveur affiche dans son terminal le rapport `clock` reçu de chaque page toutes les 5 s.

Résultats de cette nuit (`resultats/bench-100ms.txt`) :

| Profil | RTT médian | Erreur d'un ping seul, p95 | Erreur filtrée, p50 | Erreur filtrée, max | Borne |
|---|---|---|---|---|---|
| local | 0,10 ms | 0,04 ms | 0,01 ms | 0,07 ms | ±0,14 ms |
| 4G | 47 ms | 16 ms | 3,4 ms | 5,2 ms | ±20 ms |
| 4G dégradée | 102 ms | 189 ms | 9,4 ms | 11,6 ms | ±39 ms |

Dans le navigateur (Chromium, contre Bun sur la même machine), on a mesuré 0,46 ms d'erreur en local et 5,3 ms en 4G simulée.

L'erreur filtrée tend vers la moitié de l'asymétrie simulée entre aller et retour : 4 ms pour le profil 4G. Aucun filtre ne peut la supprimer.

## Réutiliser dans l'application

`src/clockSync.ts` ne dépend de rien et tourne dans un navigateur, sous Bun ou sous Node.

```ts
import { ClockSync, schedulePings } from "./clockSync";

const sync = new ClockSync();
const stop = schedulePings(() => socket.send(JSON.stringify(sync.makePing(Date.now()))));
socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "pong") sync.onPong(message, Date.now());
});
const serverTime = sync.toServerTime(Date.now());
const estimate = sync.estimate();
```

Il faut utiliser la même fonction d'horloge pour `makePing`, `onPong` et `toServerTime`. Pour avoir une résolution sous la milliseconde, prendre `performance.timeOrigin + performance.now()`.

Côté serveur, le `pong` doit noter `t1` à la réception et `t2` juste avant l'envoi (voir `src/server.ts`).

## Fichiers

- `src/clockSync.ts` : module d'estimation (formules RFC 5905, filtre délai minimal, correction de dérive, borne d'erreur).
- `src/netSim.ts` : profils de réseau simulés. Ce sont des hypothèses : délai de base, gigue exponentielle et pics, différents à l'aller et au retour.
- `src/server.ts` : serveur Bun (page plus WebSocket `/ws?sim=4g`).
- `src/client.ts`, `src/index.html` : page de visualisation.
- `src/bench.ts` : banc sans navigateur.
- `src/time.ts` : horloge système et horloge faussée pour les tests.
- `resultats/` : sorties du banc.

## Reste à faire

- Mesurer une vraie 4G : déployer sur le serveur public, ouvrir la page sur un téléphone en 4G avec le profil `local`, puis recaler les profils simulés.
- Envoyer le message `clock` (ajout proposé au protocole) depuis l'application principale, et stocker `clockOffsetMs` et `clockErrMs` dans `state`.
- Ignorer dans la fusion les nœuds dont la borne dépasse 50 ms.
- La simulation retarde les messages par des minuteries. Elle ne reproduit pas le blocage en tête de file de TCP après une perte.
