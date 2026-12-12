# Tableau de bord (React)

Sources du tableau de bord servi par `pf-fusion` sur `http://localhost:8000`. Le résultat compilé est versionné dans
`src/pf/ui/static/` : **Node n'est pas nécessaire pour faire tourner la chaîne**, seulement pour modifier l'interface.

```bash
cd web
npm install          # une fois
npm run dev          # http://localhost:5173/static/ — proxy /api et /ws vers pf-fusion sur :8000 (PF_FUSION=hôte:port)
npm run build        # vérifie les types puis réécrit src/pf/ui/static/ (à committer avec les sources)
```

Hors ligne par construction : polices embarquées (`@fontsource`), aucune URL externe (vérifié par `tests/test_dashboard.py`).

## Organisation

- `src/lib/live.ts` — WebSocket `/ws` (état + 120 s d'historique), reconnexion, appels REST.
- `src/lib/fftbuf.ts` — ce qui doit voir *chaque* trame de spectre : max-hold, lignes de la chute d'eau, décodeurs `PF_FFT`.
- `src/lib/alert.ts` — alarme sur la transition vers `confirmed` (WebAudio, réarmement après 10 s de RAS).
- `src/lib/store.ts` — état partagé (zustand) : flux, vue spectre, tiroir ouvert.
- `src/components/` — `ThreatPanel` (verdict, distance), `RangeChart`, `SpectrumPanel` (spectre + chute d'eau + ROI),
  tiroirs `SigintPanel` (canal, décodage, capture), `CalibrationPanel`, `DiagPanel`.
- `public/fft_plugins.js` — registre de plugins `window.PF_FFT` (décodeurs / puits d'exfiltration), copié tel quel.

Écran principal volontairement réduit : verdict, distance, tendance, spectre. Le reste est dans les tiroirs
(touches **S** SIGINT, **C** calibration, **D** diagnostic, **Échap** fermer).
