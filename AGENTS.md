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
- **Suite versionnée** : `python -m pytest -q` (dossier `tests/`, doit être **entièrement verte**).
  - `tests/conftest.py` isole tout : `VINTED_DATA` pointe vers un dossier temporaire (jamais le
    vrai `data/`), interface en `QT_QPA_PLATFORM=offscreen`, `QSettings` et états remis à zéro
    entre chaque test, vérification de mise à jour désactivée.
  - Toute correction ou fonctionnalité = **un test ajouté ou mis à jour dans le même commit**
     (tests du noyau dans `test_data.py`, `test_secrets.py`, `test_autosync.py`,
     `test_updates.py`, impression dans `test_printing.py` ; interface et fenêtre dans `test_ui.py` ;
     lancement réel dans `test_smoke.py`).
  - Ne jamais supprimer ni affaiblir un test pour faire passer un commit : corriger le code.
  - Dépendances de test : `pip install -r requirements-dev.txt` (pytest 8.x — pytest 9 plante
    avec Python 3.10.0).
- L'application est **100 % native** (v3.8) : plus de serveur Flask ni de JS à vérifier.
- En complément, smoke natif manuel si utile : `VINTED_SMOKE_SECONDS=8` + `VINTED_NO_TRAY=1`,
  code de sortie 0 (déjà couvert par `tests/test_smoke.py`).
- **CI** : `.github/workflows/tests.yml` lance `compileall` + `pytest` sur `windows-latest` à
  chaque push sur `main` et à chaque pull request ; vérifier qu'elle est verte après le push
  (`gh run list -R gokilla49/vinted-bordereaux`).
- Après un changement d'empaquetage : `powershell -NoProfile -File packaging\build.ps1`
  (utilise `.venv\Scripts\python.exe` s'il existe ; Inno Setup 7 requis) puis lancement de
  l'exe construit `dist\BordereauxVentes\BordereauxVentes.exe`.

## Empaquetage

- `packaging/BordereauxVentes.spec` : PyInstaller en mode « onefolder » (PySide6 + pypdf ;
  plus de webview, pystray ni PIL).
- `packaging/installer.iss` : Inno Setup 7, installation **par utilisateur** (sans admin),
  version 3.8.
- `packaging/build.ps1` : enchaîne PyInstaller → nettoyage de `dist\...\data` → Inno Setup.
- Sorties (`dist/`, `build/`, `packaging/Output/`) : **non versionnées**.
- `data/` ne doit **jamais** entrer dans le paquet ni dans l'installeur : il est exclu des deux.


## Interface responsive (obligatoire)

Toute nouveauté visible dans l'interface (dialogue, bouton, carte, panneau, liste, aperçu,
message) doit être **responsive** :

- s'ouvrir à une taille qui tient dans l'écran disponible (`_fit_to_screen`) et rester utilisable
  dans une fenêtre réduite (760 × 560) sans jamais déborder horizontalement ni couper un libellé
  (boutons, titres, légendes, « Page n » des vignettes…) ;
- se replier en une seule colonne ou en bande horizontale sous ~720–860 px (voir
  `SettingsDialog` et `PrintPreviewDialog._apply_responsive`), les grandes surfaces (aperçu,
  tableaux) s'adaptant à la place restante ;
- générer ses vignettes/icônes en double résolution (`QPixmap.setDevicePixelRatio(2.0)`) pour
  rester nettes à 125–200 % d'affichage ;
- être testée hors écran **en large et en étroit** (non-débordement, pas de troncature : voir
  `test_settings_dialog_responsive_cards` et `test_print_preview_dialog_is_responsive` dans
  `tests/test_ui.py`). Un ajout d'interface sans test large + étroit n'est pas prêt à committer.


## Interdits

- **Ne jamais** committer `data/` (mots de passe IMAP, PDF bordereaux), `.env`,
  `__pycache__/`, les captures `*.png` ni les scripts jetables de la racine
  (`/test_*.py`, `/dbg*.py`…) : ils sont dans `.gitignore`. Ne pas contourner avec `git add -f`.
  Les vrais tests, eux, sont versionnés dans `tests/`.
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
