# PLAN NATIF — sortie complète du web (interface PySide6)

Objectif : l'application native (`python app.py`) couvre 100 % des fonctions de l'ancienne
interface web, avec le comportement Windows attendu (zone de notification, instance unique,
suivi automatique), puis supprimer Flask, pywebview et les fichiers `static/*.html|js|css`.

**Statut : phases 0 à 7 terminées (application 100 % native, v3.4 « Vinted classique » +
contrôles modernisés + améliorations 2, 3, 11, 13, 14, 16).** Releases GitHub v3.1 à v3.3
publiées puis v3.4 (voir `CONTEXT.md`). L'amélioration 16 = suite de tests versionnée dans
`tests/` (pytest) + GitHub Action `Tests` (`.github/workflows/tests.yml`).
**Refonte UI moderne & responsive (v3.5, terminée)** : voir `PLAN_UI.md` (phases A à F faites,
release v3.5 publiée avec l'installeur).

Décisions actées :
- l'ancienne interface web (`--ui web`) reste disponible jusqu'à la phase 6, puis est supprimée ;
- les scripts de test restent **jetables, hors dépôt** (règle `AGENTS.md` inchangée) ;
- les vignettes produits sont chargées par le réseau (URLs Vinted) avec cache local dans `data/`.

Règle : une phase terminée = tests réels + `CONTEXT.md` à jour + commit + push.

## Phase 0 — Prérequis et correctifs
- [x] Environnement de développement installé (`.venv`, ignoré par git)
- [x] `vinted/autotracking.py` : imports manquants `db_load`/`db_save` corrigés
- [x] Preset iCloud natif corrigé (`imap.mail.me.com`)
- [x] Coûts des ventes : case vide = `None` (non saisi), valeur invalide refusée avec message

## Phase 1 — Couche métier partagée
- [x] `vinted/services.py` : lignes bordereaux (photo de groupe), lignes ventes (statut,
      `ship_hours`, `label_id`, `photo`), export CSV complet, lecture des montants
- [x] `app.py` (web) et `vinted/ui/*` (fenêtre principale, page Ventes) consomment ces fonctions
- [x] Bonus : `label_dt` réparé dans `vinted/sales.py` (import `parsedate_to_datetime` manquant)

## Phase 2 — Parité « Bordereaux »
- [x] Vignettes photo asynchrones + cache disque `data/photos/` (`vinted/ui/photos.py`)
- [x] Chips urgence, texte de preuve d'envoi, état de suivi, transporteur non reconnu
- [x] « Fusionner le groupe », compteur de sélection, état vide contextuel
- [x] Barre d'outils : « Vérifier les suivis » (global), « Ajouter des .eml » (QFileDialog)
- [x] Dialog Suivi : bouton « Page du transporteur », messages de résultat
- [x] `QSettings` : tri, vue compacte, géométrie ; icône de fenêtre

## Phase 3 — Parité « Ventes & bénéfices »
- [x] Lignes enrichies (`services.sale_rows`) + coûts nullables
- [x] 9 KPI + bandeau « N ventes sans coût d'achat »
- [x] Période (30 j / 90 j / 12 mois / tout) + granularité (auto / jour / semaine / mois)
- [x] Graphiques QPainter (`vinted/ui/charts.py`) : CA/bénéfice, cumul, donut, jour de
      semaine, heure
- [x] « À savoir » + Top 5 articles
- [x] Tableau complet : photo, date+heure, badge statut, `listed_at`, point bordereau,
      filtres Toutes / À compléter / Annulées, suppression avec confirmation
- [x] Export CSV (`QFileDialog`, 12 colonnes identiques au web, via `services.sales_csv`)
- [x] Historique de synchro (30/90/365/3650 j) sur la page Ventes, `.eml` par glisser-déposer
- Décision utilisateur : le CA, le bénéfice et les graphiques ne comptent **que les ventes
  confirmées** (l'ancienne page web incluait à tort les ventes en attente).

## Phase 4 — Réglages & maintenance
- [x] « Tout oublier », état complet des boîtes, boîte active, dossiers proposés après test,
      aide mot de passe, confirmation avant suppression, colonne défilante si petite fenêtre
- [x] « Redémarrer l'application » (drapeau `vinted_restart` → relance détachée après la
      fermeture de la boucle Qt, journal `data/app.log`)
- [x] Réglage du suivi automatique (activer, intervalle) persisté dans `data/settings.json`
      sans toucher au reste (`autotracking.auto_tracking_config_set`)

## Phase 5 — Comportement Windows natif
- [x] `QSystemTrayIcon` (Ouvrir / Vérifier les suivis / Quitter), croix → zone de notification
      (notification une seule fois), `VINTED_NO_TRAY=1` pour les tests
- [x] Instance unique : verrou `QLockFile` dans `data/app.lock` (fait foi sous Windows) +
      canal `QLocalServer` pour réafficher la fenêtre de l'instance existante
- [x] Suivi automatique lancé dans le natif (`auto_tracking_*` + `ensure_tracking_fresh`),
      rafraîchissement UI toutes les 30 s, annonce des colis partis / états changés (barre
      d'état + notification tray)
- [x] Journalisation `data/app.log` (démarrage, erreurs non gérées), icône d'application
      (fenêtre + tray + AppUserModelID)

## Phase 6 — Décommissionner le web
- [x] `app.py` : routes Flask supprimées, point d'entrée CLI mince (`--version`), version 3.1
- [x] Suppression `vinted/desktop.py`, `static/index.html`, `ventes.html`, `settings.js`,
      `style.css`, `static/vendor/` (restent `static/icon.ico` et `icon.png`)
- [x] `requirements.txt` : pypdf, PySide6-Essentials, pyinstaller (flask, pywebview, pystray,
      pillow retirés)
- [x] `packaging/*` (spec sans webview/pystray/PIL, installeur 3.1 sans WebView2, build.ps1
      auto `.venv`) + `Lancer Vinted.bat` + README / CONTEXT / AGENTS à jour
- [x] Recette finale : build `build.ps1` OK (setup 3.1, 53,7 Mo), exe `dist\` lancé (smoke
      exit 0, journal `data/app.log`), installation silencieuse + exe installé + désinstallation
      testés (données utilisateur conservées, `data/` absent du paquet)

## Phase 7 — Confort et performances
- [x] Liste des bordereaux **virtualisée** : `QListView` + `_LabelsModel` + `LabelDelegate`
      (peinture QPainter, clics par hit-test : case à cocher, boutons Ouvrir / Suivi /
      Marquer envoyé / ✕, lien de suivi cliquable, « Fusionner le groupe ») — plus aucun widget
      par ligne. Mesuré au test avec 400 bordereaux (804 éléments plats) : reconstruction
      ~2–6 ms, recherche ~2–13 ms (contre une reconstruction complète de widgets auparavant).
- [x] Raccourcis clavier : **F5** synchroniser, **Ctrl+F** aller à la recherche (bascule sur
      Bordereaux), **Échap** effacer la recherche, **Ctrl+Q** quitter pour de bon
- [x] Clic sur une notification Windows (colis parti) → rouvre la fenêtre
      (`tray.messageClicked`) ; les notifications elles-mêmes datent de la phase 5
- [x] Cache photos : déjà en place (phase 2, `vinted/ui/photos.py`)
- [x] Thème sombre vérifié visuellement (rendus hors écran `VINTED_THEME=dark`) : Bordereaux,
      Ventes (KPI, 5 graphiques, À savoir, tableau) et Réglages — contrastes corrects, aucune
      couleur codée en dur à corriger
- [x] Correctif trouvé par les tests : le résumé de synchronisation / d'import `.eml` n'était
      plus écrasé par le rafraîchissement de la barre d'état
