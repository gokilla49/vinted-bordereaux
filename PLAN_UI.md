# PLAN UI — refonte moderne & responsive (Vinted affirmé)

Décisions utilisateur :
- **Style A — Vinted affirmé** : barre latérale teal dégradée, cartes blanches sur fond teinté,
  accents aqua `#00BFAE` / ambre `#FFB000` / corail, icônes dessinées, ombres douces, toasts.
- **Navigation : barre latérale gauche** (Bordereaux, Ventes & bénéfices, Réglages), repliée en
  barre d'icônes en fenêtre étroite.
- **Responsive jusqu'à 760 × 560 px** (paliers : large ≥ 1280, moyen 980–1279, étroit < 980).
- **Livraison par phases**, démo relancée et écran montré après chaque phase.

Règle : chaque phase = tests (`python -m pytest -q`), commit + push, build exe, démo relancée
avec `demo-vinted-data` (hors dépôt), puis validation visuelle avant la phase suivante.

## Phase A — Fondations design
- [x] Palette v2 clair/sombre : fond teinté `#eef5f5`, tokens `RADIUS`, `RADIUS_CTRL`, `SPACE`,
      couleurs `accent2` (aqua), `highlight` (ambre), `bad`, `chart_ca/profit/cost/cost2/other`,
      couleurs `sidebar*` prêtes pour la navigation.
- [x] QSS v2 : cartes radius 14, boutons dégradés teal, boutons secondaires « soft », champs
      radius 11, popup/combos, barres de défilement, menus ; styles `QFrame#sidebar`,
      `QPushButton#nav`, `QLabel#side-brand`.
- [x] Bibliothèque d'icônes dessinées par code (`theme.icon` / `theme.icon_pixmap`) : chevrons,
      check, close, plus, recherche, refresh, réglages, upload, shield-check, copier, external,
      layers, truck, trash, calendar, tag, chart, trend, wallet, cart, clock, percent, ban,
      inbox, euro ; cache mémoire + PNG 2x.
- [x] `theme.add_shadow(widget)` (QGraphicsDropShadowEffect) ; appliqué aux cartes KPI et
      graphiques de la page Ventes.
- [x] Page Ventes : icônes colorées + valeurs colorées dans les KPI, icônes dans les titres de
      cartes, graphiques aux couleurs Vinted.
- [x] Diagramme en anneau : palette « Éditorial G1 » (ardoise `#2f4858` / `#6e8b99` / `#b7cdd2`
      + accent teal `#007782`), dégradé léger, filet blanc entre parts, total au centre ;
      barres/courbes CA en ardoise, bénéfice en teal.

## Phase B — Barre latérale + header + filtres responsive
- [x] `vinted/ui/sidebar.py` : barre latérale teal dégradée (pastille « V » + « Vinted /
      Bordereaux & ventes », nav Bordereaux / Ventes & bénéfices avec icônes recolorées,
      pied : dernière synchro, Réglages, version) ; repliée en icônes seules sous 1080 px
      (largeur 68 px, info-bulles).
- [x] `MainWindow` : header remplacé par sidebar + barre supérieure (titre + sous-titre de
      page, combo historique sur Ventes, boutons à icônes Ajouter des .eml / Vérifier les
      suivis / Synchroniser) ; en étroit (< 1080 px) : « Synchroniser » raccourci + menu « ⋯ »
      (Ajouter des .eml, Vérifier les suivis) ; sous 900 px : sous-titre et libellé de
      sélection masqués. Barre d'état déplacée dans la colonne de contenu (sidebar pleine hauteur).
- [x] Barre d'outils Bordereaux sur 2 rangées (recherche avec icône intégrée + boîte + tri /
      sélection + Fusionner + Vue compacte) ; `vinted/ui/flow_layout.py` (FlowLayout) pour le
      retour à la ligne.
- [x] `CategoryStrip` : chips colorées par catégorie (fond pastel, point coloré, compteur),
      **cliquables pour filtrer** la liste (re-clic = tout), repliées sur plusieurs lignes ;
      `LabelsView.set_category()` + état vide « Aucun bordereau dans cette catégorie. ».
- [x] Fenêtre minimale 760 × 560 px ; test ajouté (`test_sidebar_navigation_responsive_and_category_filter`)
      + rendus large 1320 / étroit 800 vérifiés.

## Phase C — Liste des bordereaux responsive & moderne
- [ ] Délégué : mode « ligne » (large) ↔ « carte 2 étages » (étroit), boutons icônes avec
      libellés adaptatifs, menu « ⋯ » en étroit, liseré de catégorie coloré, photo arrondie,
      pills « envoyé / bientôt », hover.
- [ ] États vides illustrés (icône + message + bouton d'action).
- [ ] Tests : hit-test des nouveaux boutons, bascule de mode à 760 px.

## Phase D — Page Ventes responsive
- [ ] Grilles adaptatives : KPI 5 → 3 → 2 colonnes ; graphiques 2 → 1 colonne ; « À savoir »
      2 → 1 colonne ; FlowLayout pour période/granularité/filtres/export.
- [ ] Tableau : colonnes secondaires masquées en étroit + défilement horizontal propre.
- [ ] Finitions cartes (valeurs, badges, bandeau ambre).

## Phase E — Dialogues & micro-interactions
- [ ] Réglages : 1 colonne en étroit, liste des boîtes en cartes, scroll, hiérarchie.
- [ ] Suivi : boutons avec icônes, présentation en cartes, responsive.
- [ ] Toasts (bas de fenêtre) pour les actions, transition fondu entre onglets.

## Phase F — Recette & livraison
- [ ] Vérification clair/sombre, 1440/1100/860/760 px, DPI 100/125/150 %.
- [ ] Tests ajoutés à `tests/`, captures avant/après dans `apercus-ui/` (hors dépôt).
- [ ] Mise à jour README/CONTEXT, build, release v3.5.
