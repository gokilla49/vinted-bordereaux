# AGENTS.md — consignes pour l'agent (lire avant toute action)

## Règle principale : commit + push après chaque modification testée

Après **chaque** modification du code (fichier, comportement, configuration, documentation) :

1. **Tester** la modification (voir « Tests » ci-dessous).
2. **Committer** immédiatement :
   ```powershell
   $p = '\\TRUENAS\projet-documents\vinted-bordereaux'
   git -C $p add -A
   git -C $p commit -m "<message court en français décrivant le changement>"
   ```
3. **Pousser** immédiatement vers GitHub (dépôt privé `gokilla49/vinted-bordereaux`, branche `main`) :
   ```powershell
   $gh  = 'C:\Program Files\GitHub CLI\gh.exe'
   $tok = (& $gh auth token).Trim()
   git -C $p -c credential.helper="!f() { echo username=x-access-token; echo password=$tok; }; f" push
   ```
   Le jeton reste **en mémoire seulement** : ne jamais l'écrire dans un fichier, ni l'afficher
   (le masquer avec `-replace [regex]::Escape($tok),'***'` si un log peut le contenir).

Un changement non testé ne se pousse pas. Un changement testé se pousse *toujours* : ne pas laisser
de commit en local sans push, et ne pas attendre la fin d'une série de modifications pour publier
(un commit + push par étape testée).

## Tests à passer avant commit

- `python -m py_compile app.py vinted/*.py` (obligatoire après toute édition Python).
- `node --check` sur le JS inline si `static/*.html` ou `static/*.js` a été modifié
  (Node est absent du PATH de l'agent : utiliser le Node fourni par le harnais si besoin).
- Réponse réelle de l'appli (test client Flask, `/api/health`, lancement de la fenêtre avec
  `VINTED_SMOKE_SECONDS=8`) quand la modification touche le backend ou l'interface.
- Après un changement d'empaquetage : `powershell -NoProfile -File packaging\build.ps1`
  puis lancement de l'exe construit.

## Empaquetage (Phase 2)

- `packaging/BordereauxVentes.spec` : PyInstaller en mode « onefolder ».
- `packaging/installer.iss` : Inno Setup 7, installation **par utilisateur** (sans admin).
- `packaging/build.ps1` : enchaîne PyInstaller → nettoyage de `dist\...\data` → Inno Setup.
- Sorties (`dist/`, `build/`, `packaging/Output/`) : **non versionnées**.
- `data/` ne doit **jamais** entrer dans le paquet ni dans l'installeur : il est exclu des deux.


## Interdits

- **Ne jamais** committer `data/` (mot de passe IMAP en clair, PDF bordereaux), `.env`,
  `__pycache__/`, les captures `*.png` ni les scripts de test : ils sont dans `.gitignore`.
  Ne pas contourner avec `git add -f`.
- Avant chaque commit, vérifier `git status --short --ignored` : `data/` doit apparaître en
  `!!` (ignoré) et rien de secret dans l'index.
- Ne jamais réécrire `app.py` en entier : modifications ciblées, fonction par fonction.
- Ne pas lire `data/` sans demande explicite.

## Pièges connus (environnement)

- Git exige `safe.directory` pour le partage réseau :
  `git config --global --add safe.directory '%(prefix)///TRUENAS/projet-documents/vinted-bordereaux'`.
- Passer le jeton en `http.extraHeader="AUTHORIZATION: bearer ..."` est **refusé** par GitHub :
  seul le credential helper « basique » ci-dessus fonctionne.
- `gh.exe` vit dans `C:\Program Files\GitHub CLI\` ; l'utiliser par son chemin complet si le
  PATH du shell n'a pas été relu.

## Documentation

La carte du projet et l'historique détaillé restent dans `CONTEXT.md` ; le mode d'emploi utilisateur
dans `README.md`. Mettre `CONTEXT.md` à jour lors des modifications significatives.
