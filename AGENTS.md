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
- L'application est **100 % native** (v3.1) : plus de serveur Flask ni de JS à vérifier.
- Tests réels avec des scripts **jetables hors dépôt** (jamais committer) : lancer avec
  `QT_QPA_PLATFORM=offscreen` et `VINTED_DATA` dans un dossier temporaire (jamais le vrai
  `data/`), ou smoke natif : `VINTED_SMOKE_SECONDS=8` + `VINTED_NO_TRAY=1`, code de sortie 0.
- Toute modification du backend ou de l'interface : relancer les tests concernés et le smoke natif.
- Après un changement d'empaquetage : `powershell -NoProfile -File packaging\build.ps1`
  (utilise `.venv\Scripts\python.exe` s'il existe ; Inno Setup 7 requis) puis lancement de
  l'exe construit `dist\BordereauxVentes\BordereauxVentes.exe`.

## Empaquetage

- `packaging/BordereauxVentes.spec` : PyInstaller en mode « onefolder » (PySide6 + pypdf ;
  plus de webview, pystray ni PIL).
- `packaging/installer.iss` : Inno Setup 7, installation **par utilisateur** (sans admin),
  version 3.1.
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
- `gh.exe` vit dans `C:\Program Files\GitHub CLI\` ; `git.exe` dans `C:\Program Files\Git\cmd\` :
  les utiliser par leur chemin complet si le PATH d'un shell neuf ne les connaît pas encore.
- Dépendances Python : `.venv\Scripts\python.exe` dans le dépôt (ignoré par git) ; le Python
  système peut ne rien avoir d'installé.
- Instance unique : `QLockFile` sur `data/app.lock` (sous Windows, `QLocalServer` accepte
  plusieurs serveurs du même nom) ; `VINTED_DATA` différent = instance différente.

## Documentation

La carte du projet et l'historique détaillé restent dans `CONTEXT.md` ; le mode d'emploi utilisateur
dans `README.md`. Mettre `CONTEXT.md` à jour lors des modifications significatives.
