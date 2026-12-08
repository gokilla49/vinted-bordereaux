# CONTEXT — projet Vinted (lire avant toute action)

## 1. Règles (tokens)
- Ne JAMAIS lire ni scanner `data/` (privé, lourd) sauf demande explicite.
- Ne JAMAIS réécrire `app.py` en entier : modifications ciblées, fonction par fonction.
- Après édition : `python -m py_compile app.py`.

## 2. Carte du projet
- `app.py` (1480 l., Flask monolithique) :
  - 1-120 imports, `.env`, constantes (`CONFIRM_DELAY_DAYS`), stockage JSON (`db_load`/`db_save`)
  - 122-300 réglages IMAP (`settings_*`, `imap_*`, UTF-7, dossiers)
  - 300-350 parsing commun (`norm_key`, `body_lines`, `parse_price`, `parse_deadline`, `msg_dt`)
  - 350-415 bordereaux : `parse_label` (PDF, article, échéance, n° transaction)
  - 415-470 ventes : `parse_sales`, `store_sale`
  - 470-530 « La transaction est finalisée » : `parse_completed`, `store_completed`, puis `ingest`
  - 530-560 liaison vente↔bordereau (`sale_label_links`, délai `ship_hours`)
  - 560-585 : statut des ventes `sale_statuses` (finalisée / en attente / annulée, seuil `CONFIRM_DELAY_DAYS`, 14 j) et catégories `LAB_*`
  - **585-855 suivi de colis** : `CARRIERS`, `CARRIER_PATTERNS` (detection du transporteur d'après le n°),
    `label_carrier`, `tracking_url`, `laposte_tracking` (Colissimo + Chronopost), `vintedgo_tracking`,
    `tracking_check`, `tracking_refresh` (ThreadPool 6, 8 s de timeout), `label_categories`
  - routes métier : `/`, `/ventes`, `/api/labels` 1015 (servi par `label_categories`), `/api/sales`, PATCH, export, upload, sync 1150,
    `/pdf`, `/merge`, DELETE label 1225
  - **1235-1330 suivi** : `POST/DELETE /api/labels/<id>/sent` (marquage manuel), `PATCH /api/labels/<id>`
    (n° de suivi + transporteur), `POST /api/labels/<id>/tracking`, `POST /api/tracking/check`
  - **vérification automatique** : `AUTO_TRACKING`, `auto_tracking_config_load/state_load/state_save`, `tracking_changes`,
    `auto_tracking_cycle`, `ensure_tracking_fresh`, `auto_tracking_start` ; démarrée dans `main()`
  - 930-1082 réglages/test/état/redémarrage : `/api/settings`, `/api/health` (dont `auto_tracking`), `/api/restart`
  - `main()` : `make_server`, port `--port`/`PORT`, détachement
- `static/index.html` : page Bordereaux — 4 sections de catégories, regroupement par article, fusion, upload,
  boutons « Suivi » (modale n° + transporteur + événements) et « Marquer envoyé », « Vérifier les suivis »
- `static/ventes.html` : page Ventes (KPI, 5 graphiques Chart.js, tableau coûts, CSV)
- `static/settings.js` : modal Réglages (mail, test connexion, redémarrage)
- `static/style.css` : thème clair/sombre + modal ; `static/vendor/` Chart.js local
- `Lancer Vinted.bat` : lanceur Windows (trouve Python, installe deps, OK depuis UNC)
- `.env.example` : défauts facultatifs ; `data/settings.json` prioritaire

## 3. GitHub (source de vérité du code)

- Dépôt **privé** : https://github.com/gokilla49/vinted-bordereaux (compte `gokilla49`, branche `main`).
- La copie du NAS reste **la copie de travail** : c'est là que l'appli tourne, c'est donc là qu'on édite.
  GitHub n'est pas éditable directement par l'agent (pas d'upload de code par morceaux en binaire/PDF
  et pas de serveur de test), il sert de sauvegarde, de versionnage et d'historique.
- Après **chaque** modification dans `\\TRUENAS\projet-documents\vinted-bordereaux` :
  1. `python -m py_compile app.py` (+ `node --check` sur le JS si touché) ;
  2. commit : `git -C "\\TRUENAS\projet-documents\vinted-bordereaux" add -A` puis
     `git commit -m "..."` (message court, en français, décrivant le changement) ;
  3. push avec le jeton de `gh` **en mémoire seulement** (jamais dans un fichier) :
     `$tok = (& 'C:\Program Files\GitHub CLI\gh.exe' auth token).Trim()`, puis
     `git -c credential.helper="!f() { echo username=x-access-token; echo password=$tok; }; f" push`.
     (Le `credential.helper=manager` configuré n'obtient pas de jeton dans l'environnement de l'agent.)
- Règles de publication :
  - **Jamais** `data/` (mot de passe IMAP en clair, PDF bordereaux), ni `.env`, ni `__pycache__` :
    ces chemins sont dans `.gitignore` — ne pas le contourner avec `git add -f`.
  - Avant un commit, `git status --short --ignored` doit montrer `!! data/` et rien de secret dans l'index.
- Outils : `gh.exe` (`C:\Program Files\GitHub CLI\gh.exe`, dans le PATH machine ; connecté, jeton dans le
  coffre Windows — utiliser le chemin complet si le PATH du shell ne l'a pas encore relu).
  `git` est le 2.56.1 Microsoft fourni avec Git for Windows (backend TLS `schannel`).
- Pièges rencontrés :
  - `\\TRUENAS\...` était **inaccessible** à l'agent jusqu'à ce que les identifiants réseau soient
    redistribués (WinFsp) ; `net use` renvoyait *erreur 1219* (autre identité déjà connectée).
  - Git exige `safe.directory` pour le partage :
    `git config --global --add safe.directory '%(prefix)///TRUENAS/projet-documents/vinted-bordereaux'`.
  - Le jeton `gho_` passé en `http.extraHeader="AUTHORIZATION: bearer ..."` est **refusé** ;
    seul le mot de passe « basique » via credential helper fonctionne.

## 4. État & suite
- OK : sync IMAP lecture seule, bordereaux + fusion PDF, ventes/coûts/graphiques/CSV, réglages à chaud, test connexion, redémarrage UI.
- OK : statut de vente d'après le mail « La transaction est finalisée » (son n° de transaction = celui du bordereau) :
  finalisée → dans le CA ; sans confirmation après 14 j (`CONFIRM_DELAY_DAYS`) → annulée ; entre-temps → en attente.
  Rapprochement par montant seulement si la vente n'a pas de bordereau (sinon le n° de transaction est exigé).
- OK : sujet `transaction` ajouté au filtre IMAP ; 1re ouverture après MAJ vide `seen_uids` (relit l'historique une fois).
  Synchro du 07/12/2026 : 15 finalisées (CA 149 €), 6 en attente, 15 annulées. Vérifié : `py_compile`, parsing des 3 .eml,
  statuts en mémoire, syntaxe JS ; appli redémarrée.
- OK (07/12/2026) : page Bordereaux triée en 4 catégories distinctes par `label_categories` (une seule par bordereau) :
  - `TERMINE` « Commandes terminées » : le n° de transaction est dans les mails « transaction finalisée » ;
  - `A_ENVOYER` « À envoyer » : pas encore d'envoi confirmé ;
  - `ENVOYE` « Envoyés — commande en cours » : colis parti, transaction pas encore finalisée ;
  - `ANNULE` « Commandes annulées » : vente rattachée annulée (aucune finalisation après `CONFIRM_DELAY_DAYS`).
  `groups` reste servi dans `/api/labels` pour la fusion par article. Vérifié sur la base réelle : 5 à envoyer, 2 envoyés,
  15 terminés, 12 annulés ; `py_compile`, `node --check`, test client Flask, capture headless ; appli redémarrée.
  `since` est toujours une chaîne ISO (Flask sérialiserait un datetime en HTTP-date).
- **OK (08/12/2026) — marquage manuel + suivi de colis (v2.1)** : la catégorie `ENVOYE` a maintenant trois preuves,
  testées dans cet ordre après la finalisation : `manual_sent_at` (bouton « Marquer envoyé »), puis
  `tracking_state` parti (déposé / en transit / en livraison / en point / livré), puis échéance dépassée.
  Le marquage manuel et le suivi passent **avant** `ANNULE` (un colis réellement parti ne doit pas finir dans les annulées).
  - Transporteur déduit du n° de suivi (`CARRIER_PATTERNS`, calibré sur la base réelle) : Colissimo `8B…`/`8E…`/`…FR`,
    Chronopost `XW…TS`/`…JF`/`…JB`, Mondial Relay 8 chiffres, Vinted Go 16 chiffres commençant par 17/18, UPS `1Z…`.
  - Suivi **sans compte ni clé** : `https://www.laposte.fr/ssu/sun/back/suivi-unifie/<n°>?lang=fr` (Colissimo **et**
    Chronopost) et `https://carrier.vintedgo.com/public/v3/tracking_events/<n°>`. Mondial Relay renvoie 403/401 :
    pas de flux public → lien direct + marquage manuel (documenté dans l'UI et le README).
  - `_tracking_get` retente sans vérification TLS si le certificat est refusé (laposte.fr envoie une chaîne que
    Python/OpenSSL refuse) : pages publiques, aucun identifiant transmis.
  - Rafraîchissement : après chaque `/api/sync` (20 max, 6 en parallèle, 8 s de timeout, pas de re-vérif < 1 h,
    colis livrés ignorés) et via le bouton « Vérifier les suivis » (`POST /api/tracking/check`, re-vérif forcée).
  - Nouveaux champs dans `data/labels.json` : `carrier` (forçage manuel), `manual_sent_at`, `tracking_state`, `tracking_at`.
  - Vérifié : `py_compile`, 54 tests (détection, libellés→états, catégories, routes Flask, 3 appels réseau réels),
    `node --check` sur le JS inline, captures headless (liste + modale) sur une base de test.
- **OK (08/12/2026, soir) — vérification automatique des suivis** (option retenue : dans l'appli, pas de tâche planifiée) :
  - `main()` → `auto_tracking_config_load()`, `auto_tracking_state_load()`, `auto_tracking_start()` (fil démon horloge,
    `interval_min` = 60 par défaut) **et** un premier passage immédiat (`ensure_tracking_fresh`, dans un fil) :
    plus besoin de cliquer sur « Suivre » ni de garder la page ouverte.
  - `tracking_refresh(..., since=...)` renvoie `moved` (colis nouvellement partis) et `moved_states` (autres changements) ;
    fenêtre = 2 × intervalle (min 10 min), pour annoncer un départ même si un passage venait d'écrire l'état.
  - État persisté dans `data/auto_tracking.json` (`last_check`, `last_result`, `last_error`) et exposé par `/api/health`
    → `auto_tracking.{enabled, interval_min, last_check, last_error, changes:{shipped[], states[]}}`. Un état plus vieux
    que l'intervalle est ignoré au démarrage (le passage de démarrage fait foi).
  - Réglage optionnel dans `data/settings.json` : `"tracking": {"auto": true, "interval_min": 60}`.
  - Front : `load()` annonce les changements annoncés par `/api/health` (une fois par changement), et un `setInterval`
    de 5 min déclenche `ensure_tracking_fresh` via `POST /api/tracking/check` si le dernier passage date de > 45 min.
  - Vérifié : `py_compile`, `test_auto.py` (9/9 : serveur démarré sans navigateur, passage exécuté, état sauvegardé,
    Vinted Go en transit → ENVOYE tout seul, changement annoncé, Mondial Relay inchangé), 54 tests de régression OK,
    `node --check`, capture headless.
  - Piège rencontré : `timedelta` manquait dans l'import `datetime` (l'exception était avalée par le `try` du cycle).
- Copie active sur le NAS : `\\192.168.1.56\projet-documents\vinted-bordereaux` (lancée sur http://127.0.0.1:5173).
- Python local : `C:\Users\alicia\AppData\Local\Programs\Python\Python314\python.exe` (absent du PATH).
- Shell : le dossier de travail peut être injoignable (`Set-Location` / `cd` refusés) — toujours passer `workdir`.
- À faire : trier les 12 « annulées » (filtre Annulées) ; confirmer que le partage `projet-documents` est restreint ; `data/settings.json` = mot de passe IMAP en clair.
- Contrainte : une seule instance à la fois (`labels.json` réécrit en entier).
- Ancienne copie locale obsolète : `C:\Users\alicia\Documents\vinted-bordereaux (1)\vinted-bordereaux` (voir `LISEZ-MOI.txt`).
