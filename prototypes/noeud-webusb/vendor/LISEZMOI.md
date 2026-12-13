# Bibliothèque vendue : webrtlsdr 3.0.7

- Origine : https://github.com/jtarrio/webrtlsdr, commit `9b3f5872750fa119bddd07a2bd4984b4b6716a4c` (21 oct. 2026), version 3.0.7 du `package.json`.
- Licence : Apache 2.0, texte complet dans `LICENSE-webrtlsdr.txt`. Copyright 2024 Jacobo Tarrío Barreiro.
- Contenu : uniquement la partie pilote (`src/rtlsdr.ts` : RTL2832U + tuners R820T et R828D), sans démodulation. Aucune dépendance externe.
- Construit cette nuit, sans modification du code source :

```bash
git clone https://github.com/jtarrio/webrtlsdr.git && cd webrtlsdr
bun build src/rtlsdr.ts --format esm --target browser --outfile webrtlsdr-3.0.7.js
```
