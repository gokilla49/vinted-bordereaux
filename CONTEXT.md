# CONTEXT — Bordereaux & Ventes (lire avant toute action)

## 1. Règles
- **Commit + push après chaque modification testée** (procédure exacte : `AGENTS.md`).
- Ne **jamais** lire ni committer `data/` (mot de passe IMAP en clair, PDF clients) : ignoré par git.
- `app.py` : modifications **ciblées**, jamais de réécriture complète.
- Après édition : `python -m py_compile app.py vinted\*.py`, puis test réel (voir `AGENTS.md`).
- **Ne lire que le module concerné** (tableau §2) : le projet est découpé pour économiser les tokens.

## 2. Carte du code (où toucher pour…)
| Besoin | Fichier | Contenu |
|---|---|---|
| Routes web, `main()`, redémarrage | `app.py` (~610 l.) | 25 routes Flask, point d'entrée |
| Lire un mail, un PDF, un prix, une échéance | `vinted/parsing.py` | fonctions pures, sans état |
| Données d'affichage partagées web + natif | `vinted/services.py` | `label_rows` (photo), `sale_rows` (statut, `ship_hours`, `label_id`), `sales_csv`, `parse_amount` |
| Chemins, `.env`, base JSON, réglages | `vinted/storage.py` | `BASE`/`DATA`/`STATIC`, `db_load`/`db_save`, API `get_*`/`put_*` |
| Boîte mail, connexion IMAP, dossiers | `vinted/mailbox.py` | `imaplib`, lecture seule |
| Ventes, statuts, catégories | `vinted/sales.py` | `LAB_*`, `STATUS_*`, `label_categories`, `sale_statuses` |
| Transporteurs, suivi de colis | `vinted/tracking.py` | `CARRIERS`, laposte/Vinted Go, `tracking_refresh` |
| Vérification automatique en fond | `vinted/autotracking.py` | cycle horaire, état exposé par `/api/health` |
| Fenêtre Windows (web) | `vinted/desktop.py` | `pywebview` (WebView2) + `pystray` |
| Fenêtre Windows **native** (en cours) | `vinted/ui/` | `theme.py`, `main_window.py`, `labels_view.py`, `sales_page.py`, `charts.py` (graphiques QPainter), `settings_dialog.py`, `tracking_dialog.py`, `sync.py`, `actions.py`, `photos.py` (vignettes + cache) |
| Front | `static/index.html`, `ventes.html`, `settings.js`, `style.css` | 6 catégories, recherche, tri, vue compacte, modale Suivi, réglages |
| Empaquetage | `packaging/` | `BordereauxVentes.spec`, `installer.iss`, `build.ps1` |

## 3. Fonctionnement (l'essentiel)
- **Interface native PySide6 par défaut** (`python app.py` ou l'exe) : aucun serveur HTTP,
  aucun navigateur possible. L'ancienne interface web reste disponible avec `--ui web`.
  - `vinted/ui/main_window.py` : fenêtre, onglets Bordereaux / Ventes, synchronisation en QThread
  - `vinted/ui/labels_view.py` : 6 catégories, groupes par article, recherche, tri, actions
  - `vinted/ui/sales_page.py` : coûts éditables, KPI, graphique (QPainter), export CSV
  - `vinted/ui/settings_dialog.py` : boîtes mail multiples, test IMAP, dossier de données
  - `vinted/ui/tracking_dialog.py` : n° de suivi, transporteur, événements, vérification réseau
  - `vinted/ui/sync.py` : synchronisation IMAP multi-boîtes, hors fil d'interface
  - `vinted/ui/actions.py` : ouverture PDF, marquage envoyé, suppression, fusion, import .eml
- Thème (`vinted/ui/theme.py`) : palette douce, suit le thème Windows (`VINTED_THEME=dark|light`).
- `STATIC` = ressources embarquées (web uniquement) ; `BASE`/`DATA` = à côté de l'exécutable.
  `VINTED_DATA=<dossier>` force le dossier de données (ex. partage NAS).
- **Plusieurs boîtes mail** (`vinted/accounts.py`) : collection `accounts` dans la base,
  mot de passe par boîte dans `data/mail/<compte>/secret` (jamais dans la base). Chaque
  bordereau/vente porte son `account` ; le rapprochement vente↔bordereau se fait **dans une
  même boîte**. `/api/sync` lit toutes les boîtes actives, isole les erreurs par boîte, et
  garde un `seen_uids` par compte. L'ancien `settings.json` devient le compte `default`.
- `STATIC` = ressources embarquées (lues dans `_MEIPASS` une fois empaqueté) ;
  `BASE`/`DATA` = **à côté de l'exécutable** (ou du code en développement).
  `VINTED_DATA=<dossier>` force le dossier de données (ex. partage NAS).
- **Catégories** (6, dans cet ordre) : `A_ENVOYER_URGENT` (échéance < 48 h), `A_ENVOYER`,
  `EN_TRANSIT`, `LIVRE` (livré, en attente de finalisation), `TERMINE`, `ANNULE`.
  La preuve d'envoi reste : marquage manuel > suivi transporteur > échéance dépassée.
- Statut d'une vente = mail « La transaction est finalisée » ; sans confirmation après
  `CONFIRM_DELAY_DAYS` (14 j) → annulée.
- Suivi : `laposte.fr` (Colissimo, Chronopost), `carrier.vintedgo.com` ; Mondial Relay n'expose
  rien de public → lien + « Marquer envoyé ».
- **Base SQLite** `data/vinted.db` (table `records` : collection + clé + JSON, et `meta`).
  `db_load()` renvoie toujours le même dictionnaire (`labels`, `sales`, `completed`, `seen_uids`) ;
  `db_save()` n'écrit **que les lignes modifiées** (plus de réécriture intégrale).
  `settings.json` reste un JSON (petit, modifié à la main).

## 4. Commandes utiles
```powershell
# lancer en développement (fenêtre)
python app.py
# serveur seul, sans fenêtre (tests)
python app.py --no-gui --port 5180
# reconstruire exe + installeur
powershell -NoProfile -File packaging\build.ps1
```
- Programme : `dist\BordereauxVentes\BordereauxVentes.exe`
- Installeur : `packaging\Output\BordereauxVentes-Setup-3.0.exe` (par utilisateur, sans admin)

## 5. Pièges connus
- Git exige `safe.directory` pour le partage ; GitHub refuse le jeton en `http.extraHeader`
  → credential helper basique (voir `AGENTS.md`).
- `gh.exe` : `C:\Program Files\GitHub CLI\gh.exe` (chemin complet si le PATH n'est pas relu).
- WebView2 : présent sur Windows 10 22H2+/11 ; l'installeur prévient s'il manque.
- Une seule instance à la fois : `labels.json` est réécrit en entier (SQLite prévu, Phase 4).
- Le dossier de travail NAS peut être lent : les builds (dist/, build/) restent hors git.

## 6. État
- v3.0 : application Windows + **base SQLite**. Migration automatique de `labels.json`
  (sauvegarde `labels.json.avant-sqlite-<date>`, JSON conservé, **retour arrière** = supprimer
  `data/vinted.db`).
- Fait : découpage `vinted/` (app.py 1686 → ~610 l.), fenêtre/tray/exe/installeur, docs compactes.
- Mesure de la migration : 50 bordereaux, 55 ventes, 48 transactions, 53 UID — routes en 200.
- À faire : Release GitHub avec l'installeur, comptes/multi-PC si le projet s'étend.
- **Migration native (en cours)** : plan détaillé et cases cochées dans `PLAN_NATIF.md`.
  Phase 0 faite : suivi auto réparé (imports `db_load`/`db_save`), preset iCloud, coûts
  des ventes nullables (`None` = non saisi). Phase 1 faite : `vinted/services.py` (source
  unique des lignes bordereaux/ventes, CSV, montants) consommé par `app.py` et le natif ;
  `label_dt` réparé (`parsedate_to_datetime` manquant). Phase 2 faite : parité Bordereaux
  (vignettes photo `vinted/ui/photos.py` + cache `data/photos/`, chips urgence, preuves
  d'envoi, lien suivi cliquable, fusion de groupe, « Vérifier les suivis », « Ajouter des
  .eml », page transporteur dans le dialog Suivi, `QSettings` tri/compact/géométrie, icône).
  Phase 3 faite : page Ventes complète (9 KPI, période/granularité, 5 graphiques QPainter,
  « À savoir », Top 5, tableau éditable + filtres + suppression, export CSV, historique de
  synchro sur l'onglet Ventes). Règle : CA/bénéfice/graphiques = **ventes confirmées
  uniquement** (l'ancienne page web comptait aussi les ventes en attente). Phase 4 faite :
  réglages complets (état des boîtes, boîte active, dossiers après test, aide mot de passe,
  suppression confirmée, « Tout oublier », suivi auto activable/intervalle, « Redémarrer
  l'application »). Phase 5 faite : tray Qt (croix → zone de notification), instance unique
  (`data/app.lock` + canal `QLocalServer`), suivi automatique réellement lancé dans le natif
  avec annonce des changements, journal `data/app.log`, icône. L'ancienne UI web reste
  jusqu'à la phase 6.
