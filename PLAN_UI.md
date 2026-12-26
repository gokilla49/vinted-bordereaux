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
- [x] Délégué : mode « ligne » (carte ≥ 760 px) ↔ « carte 2 étages » (texte puis rangée de
      boutons, < 760 px) ; en dessous de 520 px les boutons passent en icônes seules.
- [x] Boutons à icônes dessinées : Ouvrir (external), Suivi (truck), Marquer envoyé (check) /
      Annuler l'envoi (close), suppression (corbeille, rouge au survol) ; hover teinté.
- [x] Liseré coloré de catégorie à gauche des cartes (rayon 12), étiquette de boîte en pill
      teintée, badges de groupe en pill, compteurs de catégorie en pastilles colorées,
      en-tête de groupe : photo 48 px arrondie + « Fusionner le groupe » avec icône (libellé
      raccourci « Fusionner » sous 600 px).
- [x] États vides illustrés : pastille + icône (inbox / search / layers), titre, texte d'aide
      (« Aucun résultat », « Rien dans cette catégorie », « Rien dans cette boîte »,
      « Aucun bordereau pour l'instant »).
- [x] Test ajouté (`test_labels_list_tall_layout_and_empty_state`) : bascule 2 étages ↔ ligne,
      hit-test des boutons à icônes, états vides — 24 tests au total.
- [x] Lisibilité renforcée (retour utilisateur) : gris secondaires assombris (`#42565a` clair /
      `#abc2c4` sombre), texte encre `#0e2226`, police de base 11 pt, petits libellés du délégué
      agrandis, textes de la barre latérale éclaircis (`#e3f5f6`), pastilles boîte/groupe en
      texte foncé, couleur des placeholders de champs harmonisée.

## Phase D — Page Ventes responsive
- [x] Grilles adaptatives (`SalesPage._apply_responsive` sur `resizeEvent`) : KPI 5 colonnes
      (≥ 980 px) → 3 (≥ 720) → 2 ; graphiques 2 → 1 (seuil 860) ; « À savoir » 2 → 1 (seuil
      760) ; meilleurs articles + heures 2 → 1 (seuil 860).
- [x] Barre période/granularité dans un `FlowLayout` (passe à la ligne), bouton Exporter en CSV
      à droite avec icône.
- [x] Tableau : colonnes « Mis en vente le » et « Bord. » masquées sous 780 px, défilement
      horizontal propre, bouton Rafraîchir avec icône.
- [x] Finitions cartes : pastille d'icône colorée 28 px dans les KPI, valeur 21 px, bandeau
      ambre avec icône horloge (plus de « ⚠ » texte), titres de section renforcés.
- [x] Test ajouté (`test_sales_page_responsive_layouts_and_table`) : bascule 5/3/2 colonnes,
      2/1 graphiques, 2/1 insights, masquage des colonnes à 800 px et retour large — 25 tests.

## Phase E — Dialogues & micro-interactions
- [x] Réglages : formulaire en cartes (Boîte mail, Suivi automatique, Synchronisation
      automatique, Maintenance) avec titres à icônes ; liste des boîtes en cartes (point d'état
      coloré, bordure accent à la sélection) ; boutons à icônes ; **1 colonne sous 800 px**
      (liste au-dessus, formulaire dessous, intro masquée, liste limitée à 170 px) ;
      `setDirection` du QBoxLayout + largeur de colonne gauche 360 px en large.
- [x] Suivi du colis : carte « N° de suivi / Transporteur » (libellés alignés, bouton Copier à
      icône), carte « État du colis » à icône (état en texte riche + événements dans un encadré
      doux), boutons à icônes sur 2 rangées (Vérifier / Ouvrir + marquer envoyé / Page du
      transporteur puis Marquer envoyé / Enregistrer / Fermer), min 600 px.
- [x] **Toasts** (`vinted/ui/toast.py`) : notification flottante en bas à droite (teal pour
      succès, carte pour info, ambre/rouge pour alerte/erreur), fondu entrée/sortie, texte
      tronqué au-delà de 110 caractères, au-dessus de la barre d'état. Branchés sur : marquer
      envoyé / annuler, suppression de bordereau, fusion PDF, import `.eml`, vérification des
      suivis, synchro manuelle, annonce du suivi automatique.
- [x] **Fondu** léger (170 ms, opacité 0,45 → 1) au changement de page ; l'effet
      `QGraphicsOpacityEffect` est retiré dès la fin de l'animation (aucun surcoût).
- [x] Tests ajoutés (`test_settings_dialog_responsive_cards`, `test_toast_and_page_fade`) —
      27 tests au total.

## Phase F — Recette & livraison
- [x] Recette clair/sombre à 1440 / 1100 / 860 / 760 px (captures hors dépôt dans
      `apercus-ui/` : `{light,dark}_{1440,1100,860,760}_{bordereaux,ventes}.png`, + DPI 125/150 %).
- [x] Corrections issues de la recette :
      - barre latérale déployée seulement si la barre supérieure complète tient dans la largeur
        restante (`TOPBAR_MIN = 1030` → repli sous ~1256 px ; plus de chevauchement titre /
        actions à 1100 px) ; bouton « Synchroniser les mails » en large, « Synchroniser » en étroit ;
      - « & » doublé dans le bouton de navigation (« Ventes & bénéfices » ne devient plus un
        raccourci clavier) ;
      - tri « Plus urgent » (au lieu de « Urgence (échéance) ») et listes déroulantes de la
        barre d'outils à 180 px minimum (plus de texte tronqué) ;
      - ombres des cartes KPI contenues (flou 18, décalage 4, grille à 14 px) : plus d'artefact
        entre les rangées en fenêtre étroite.
- [x] Documentation : README (interface v3.5, thème v2, installeur 3.5), CONTEXT, AGENTS,
      PLAN_NATIF ; version `APP_VERSION = "3.5"` + `installer.iss` 3.5.
- [x] Tests : 27 tests pytest verts (recette visuelle couverte par
      `test_sidebar_navigation_responsive_and_category_filter`,
      `test_sales_page_responsive_layouts_and_table`, `test_settings_dialog_responsive_cards`,
      `test_toast_and_page_fade`).
- [x] Build exe + installeur `BordereauxVentes-Setup-3.5.exe`, release GitHub **v3.5** publiée.
