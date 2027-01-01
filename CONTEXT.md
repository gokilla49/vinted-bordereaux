# CONTEXT — Bordereaux & Ventes (lire avant toute action)

## 1. Règles
- **Commit + push après chaque modification testée** (procédure exacte : `AGENTS.md`).
- Ne **jamais** lire ni committer `data/` (mots de passe IMAP en clair, PDF clients) : ignoré par git.
- `app.py` est un point d'entrée mince ; le code vit dans `vinted/`. Modifications **ciblées**, jamais de réécriture complète d'un gros module.
- Après édition : `python -m py_compile app.py vinted\*.py` puis `python -m pytest -q`
  (suite versionnée dans `tests/`, verte obligatoire ; voir `AGENTS.md`).
- **Ne lire que le module concerné** (tableau §2) : le projet est découpé pour économiser les tokens.
- **Toute nouveauté d'interface doit être responsive** (règle détaillée : `AGENTS.md`, section
  « Interface responsive ») : dialogue qui tient dans l'écran, repli en une colonne ou bande
  horizontale en étroit, aucun débordement ni libellé coupé, testé en large et en étroit dans
  `test_ui.py` ; vignettes/icônes en double résolution.

## 2. Carte du code (où toucher pour…)
| Besoin | Fichier | Contenu |
|---|---|---|
| Point d'entrée, version | `app.py` (~30 l.) | `APP_VERSION = "4.0.2"` (défini dans `vinted/__init__.py`), lance `vinted.ui.main_window.run()` |
| Routes → non : plus de serveur web | — | l'application est 100 % native PySide6 depuis la v3.1 |
| Lire un mail, un PDF, un prix, une échéance | `vinted/parsing.py` | fonctions pures, sans état |
| Données d'affichage | `vinted/services.py` | `label_rows` (photo), `sale_rows` (statut, `ship_hours`, `label_id`), `sales_csv`, `parse_amount`, `STATUS_FR` |
| Chemins, `.env`, base SQLite, réglages | `vinted/storage.py` | `BASE`/`DATA`/`STATIC`, `db_load`/`db_save`, API `get_*`/`put_*` |
| Boîte mail, connexion IMAP, dossiers | `vinted/mailbox.py` | `imaplib`, lecture seule (+ réglages historiques `settings.json`) |
| Comptes mail multiples | `vinted/accounts.py` | collection `accounts`, secrets `data/mail/<compte>/secret`, `public_account`, `upsert_account`, `migrate_secrets()` |
| Mots de passe (chiffrement) | `vinted/secrets.py` | DPAPI Windows (`CryptProtectData`), format `dpapi:<base64>`, ancien clair lisible, `VINTED_PLAIN_SECRETS=1` |
| Synchro auto des boîtes mail | `vinted/autosync.py` | réglage `mail_sync` dans `settings.json`, état `data/auto_sync.json`, `auto_sync_due()` |
| Mise à jour | `vinted/updates.py` | dernière release GitHub (dépôt privé → jeton `gh`/`GH_TOKEN`), `is_newer`, `check_for_update`, `latest_release` (assets), `installer_asset`, `download_update` (téléchargement en flux + vérification SHA-256/taille), `launch_installer` (`/SILENT`) |
| API Vinted (compte) | `vinted/vinted_api.py` | profil : `GET /api/v2/users/current`, jeton `access_token_web` envoyé **uniquement en `Authorization: Bearer`** (le cookie déclenche le challenge Cloudflare), requête via **curl_cffi** (`impersonate="chrome"`, empreinte TLS navigateur ; un urllib nu reçoit une page HTML 403 Cloudflare), `fetch_current_user`, `normalize_user`, `account_summary`, `VintedApiError` (`missing`/`auth`/`blocked`/`cooldown`/`network`/`unexpected` + `no_label`/`needs_choice` pour le bordereau) ; jeton chiffré DPAPI dans `data/vinted_api/secret` (`token_get`/`token_set`/`has_token`) ; aucune recherche d'articles, aucune écriture hors de l'action demandée « Obtenir le bordereau d'envoi ». **Anti-blocage** : écart minimal entre requêtes (`VINTED_API_MIN_INTERVAL`, 5 s par défaut), pause persistante dans `data/vinted_api/state.json` après 429 (15 min) ou 403 HTML anti-bot (1 h, `Retry-After` respecté), verrou une requête à la fois, jeton caviardé dans les erreurs, aucun retry sur 429/403. **Cache** du profil dans `data/vinted_api/cache.json` (TTL 24 h via `VINTED_API_CACHE_TTL`, lié à l'empreinte SHA-256 du jeton, jamais le jeton ; `cache_get`/`cache_save`/`cache_clear`/`cache_age`), servi avant toute requête. **Bordereau d'envoi (corrigé le 01/01/2027)** : `fetch_transaction(tid)` lit `GET /api/v2/transactions/<id>` (bloc `shipment`, `status_title`) ; `fetch_label_options(shipment_id)` lit `GET /api/v2/shipments/<shipment_id>/label_options` (`label_types` `printable`/`digital`/`code`, `drop_offs` avec `point`/`home` et options `parcel_shop`/`locker`, téléphone expéditeur) ; `request_shipping_label(tid)` fait la **vraie** action du bouton « Obtenir le bordereau d'envoi » = **POST** `https://api.vinted.fr/escrow-order-fulfilment/app/v1/escrow_orders/<transaction_id>/shipment/order` (base `VINTED_ESCROW_API_BASE`, corps JSON `{drop_off_type, label_type: "printable", reusable_package_selected?, pick_up_date?}`, réponse `200` à corps vide ; calqué sur le frontend Vinted : `drop_off_type: null` quand un seul mode de dépôt — cas Mondial Relay —, `"point"` si plusieurs modes et point choisi) — Vinted génère alors le bordereau et l'envoie **par e-mail** (le flux e-mail existant le récupère) ; `GET /api/v2/shipments/<shipment_id>/label_url` ne fait que **lire** l'URL (S3) d'un bordereau déjà généré (elle restait `null` avant le POST, l'ancien code ne déclenchait donc rien) ; types imprimables uniquement, sinon `no_label` ; date de collecte ou choix d'envoi requis → `needs_choice` sans rien commander ; `find_orders_to_ship` lit la messagerie `api.<domaine>/messaging/main` (`inbox?filter=orders_todo` puis détail de conversation → `order_id`) ; `request_pending_labels` demande les bordereaux sans doublon (`data/vinted_api/label_requests.json`, 12 h par transaction, 5 max/appel, arrêt sur 401/403/429) |
| Ventes, statuts, catégories | `vinted/sales.py` | `LAB_*`, `STATUS_*`, `label_categories`, `sale_statuses`, `label_dt` |
| Transporteurs, suivi de colis | `vinted/tracking.py` | `CARRIERS`, laposte/Vinted Go, `tracking_refresh` |
| Suivi automatique en fond + réglage | `vinted/autotracking.py` | cycle horaire, `auto_tracking_config_set`, état dans `data/auto_tracking.json` |
| Impression des bordereaux | `vinted/printing.py` | **10 × 15 cm** : `available_printers`/`resolve_printer` (choix enregistré, sinon imprimante d'étiquettes type « Y41BT Label », sinon défaut Windows) ; **détection automatique du cadre d'étiquette** (`_label_candidate_regions` sur les objets vectoriels/images pdfium dont les deux côtés sont entre 70 et 175 mm : plus grande surface, cadres ≥ 85 % de celle-ci, dédoublonnage par recouvrement > 50 %, ordre `_reading_order`) ; `_render_region` rend **directement le cadre** (+0,5 mm) via `page.render(crop=…)` à **`LABEL_DPI = 600`** sans rasteriser la page A4 (repli page entière plafonné à `FALLBACK_DPI = 400`), `_region_image_to_canvas` applique un quart de tour -90° si cadre paysage (Chronopost), `_fit_on_canvas` centre sans déformer sur 100 × 150 mm (canvas 2362 × 3543 px à 600 dpi) ; repli `_sheet_to_canvas` = marges blanches (`content_bbox`, seuil 245), pages `/Rotate` ≠ 0 au repli, page multi-étiquettes = plusieurs pages 10 × 15 ; familles réelles de l'app installée (17 PDF) : Mondial Relay/InPost 100,1 × 150,1 mm, Vinted Go 96,7 × 139,7 mm, Colissimo 100,5 × 120,5 mm, Chrono Relais/Chronopost 145,3 × 111,5 mm paysage pivoté ; **filigrane** `draw_watermark` : gris clair semi-transparent (7 pt, 6 puis 5 pt), placé par `_find_watermark_spot` dans une **bande blanche** (analyse 480 px, seuil 245, balayage bas→haut, centré dans la plage libre, marges 2,5 mm / 1 mm) — ne recouvre jamais l'encre, s'abstient si aucune place ; impression `QPrinter` (QtPrintSupport) : canvas réduit en douceur à la taille du viewport (pilote Y41BT 203 dpi), un bordereau par page, `output_path` pour un PDF de contrôle |
| Fenêtre native | `vinted/ui/main_window.py` | fenêtre, **barre latérale** (`sidebar.py`) + barre supérieure responsive (menu ⋯ en étroit), page Bordereaux (toolbar 2 rangées, chips de catégories cliquables via `flow_layout.py`, bouton **Imprimer (n)** à côté de Fusionner), tray, instance unique (`data/app.lock`), suivi auto annoncé, synchro auto des mails (`_maybe_auto_sync`), bannière « mise à jour disponible », raccourcis clavier, journal, `run()` |
| Barre latérale / flux | `vinted/ui/sidebar.py`, `flow_layout.py` | nav teal dégradée (étendue 226 px / icônes 68 px ; repli dès que la barre supérieure ne tient plus : `width < 1080` ou `width - 226 < TOPBAR_MIN 1030` ≈ 1256 px), `FlowLayout` (retour à la ligne des chips) |
| Liste des bordereaux | `vinted/ui/labels_view.py` | **virtualisée** : `_LabelsModel` (modèle plat catégorie → groupe → ligne) + `LabelDelegate` (peinture QPainter + hit-test : case, boutons à icônes, lien, fusion de groupe) ; mode ligne (≥ 760 px) ↔ carte 2 étages (< 760 px) ↔ boutons icônes seules (< 520 px) ; liseré de catégorie, pills, états vides illustrés ; filtre catégorie, recherche, tri, compact |
| Page Ventes & bénéfices | `vinted/ui/sales_page.py` | KPI, période/granularité (FlowLayout), tableau éditable (cases coût/date dessinées par `_FieldDelegate`, visibles même sur une ligne sélectionnée, clic simple pour éditer), filtres, « À savoir », export CSV ; responsive : KPI 5/3/2 colonnes, graphiques et insights 2→1 colonne, colonnes secondaires masquées < 780 px |
| Graphiques natifs | `vinted/ui/charts.py` | `BarChart`, `LineChart`, `DonutChart` (QPainter) |
| Vignettes photos | `vinted/ui/photos.py` | `PhotoCache` (réseau asynchrone + cache `data/photos/`), `Thumb`, `rounded_pixmap` ; le délégué de la liste et la page Ventes dessinent via le cache |
| Dialogues | `vinted/ui/settings_dialog.py`, `tracking_dialog.py`, `toast.py` | réglages en cartes (boîte mail, suivi auto, synchro auto, **Impression des bordereaux** : imprimante + filigrane, **Compte Vinted**, maintenance) + liste des boîtes en cartes-widgets `_AccountRow`/`_AccountList` (nom et état **repliés sur plusieurs lignes**, hauteur recalculée à chaque largeur, jamais tronqués) ; dialogue 400 × 360 mini, dimensionné à l'écran, 1 colonne < 860 px, marges réduites et liste à hauteur proportionnelle en étroit, formulaire jamais débordant (FlowLayout, `WrapLongRows`), titres et cases à cocher `_CheckRow` qui reviennent à la ligne, bouton **Fermer** toujours visible sous la zone défilante ; préréglages fournisseur `(serveur, port)` : `_apply_preset` règle serveur ET port, `_show_preset_for_host` affiche le fournisseur réel du compte édité, `PROVIDERS_BY_DOMAIN` choisit le fournisseur d'après l'adresse (nouvelle boîte seulement, jamais un serveur saisi à la main), aide iCloud ajoutée ; suivi d'un colis en cartes à icônes (« Copier », « Ouvrir + marquer envoyé ») ; toast flottant de confirmation |
| Aperçu avant impression | `vinted/ui/print_preview.py` | `PrintPreviewDialog(pages, printer_name, message, parent)` : **responsive** — `_fit_to_screen` (taille écran), `_apply_responsive` : ≥ 720 px vignettes à gauche (154 px) + grand aperçu à droite, < 720 px vignettes en bande horizontale au-dessus (`QBoxLayout` basculé) ; **vignettes 2×** (icônes 84 × 126, `devicePixelRatio 2`), hauteur de case calculée avec `fontMetrics` (libellé « Page n » jamais coupé), grand aperçu recalculé sur `resizeEvent` **et** `eventFilter` de la zone d'aperçu (DPR respecté, jamais tronqué) ; légende « Page n / N », imprimante (ou avertissement ambre), boutons **Annuler** / **Imprimer** (désactivé sans page ou sans imprimante ; Entrée = Imprimer, Échap = annuler) ; aucun envoi avant acceptation |
| Synchro IMAP, actions | `vinted/ui/sync.py`, `actions.py` | `sync_all`, marquer envoyé, suivi, suppression, fusion PDF, `_label_print_jobs` (bordereaux → couples PDF + article, compte des ignorés), `preview_labels` (mêmes transformations que l'impression, **rendu 300 dpi** `PREVIEW_DPI` → liste de `QImage`), `print_labels` (→ `printing.print_labels`), import `.eml`, relance |
| Thème | `vinted/ui/theme.py` | palette v2 « Vinted affirmé » (fond `#eef5f5`, carte `#ffffff`, encre `#0e2226`, gris `#42565a`, teal `#007782`, aqua `#00bfae`, ambre `#ffb000`, sidebar `#006b75`/`#00808c`, palette graphiques ardoise/teal), thème sombre équivalent, police de base 11 pt, QSS v2 (cartes radius 14, boutons dégradés, sidebar, `accountList`, `events`), icônes dessinées `icon`/`icon_pixmap`, `add_shadow` |
| Empaquetage | `packaging/` | `BordereauxVentes.spec`, `installer.iss` (4.0.2), `build.ps1` |
| Tests versionnés + CI | `tests/`, `.github/workflows/tests.yml` | pytest : `test_data.py`, `test_secrets.py`, `test_autosync.py`, `test_updates.py`, `test_printing.py` (sélection d'imprimante, rendu 10 × 15 cm, filigrane **jamais sur l'encre** et omis sans place, rendu haute définition, sortie PDF, action, détection du cadre d'étiquette, aperçu), `test_ui.py` (Qt offscreen, dont bouton Imprimer avec aperçu, dialogue d'aperçu **réactif large/étroit**, carte Réglages, **fournisseur/port iCloud** et texte replié non tronqué jusqu'à 400 × 400), `test_sync.py` (réponses IMAP `[None]` d'iCloud, fetch sans corps), `test_smoke.py` (lancement réel) ; `conftest.py` isole `VINTED_DATA`/QSettings ; CI `windows-latest` sur push/PR |
| Ressources | `static/` | `icon.ico`, `icon.png` uniquement |

## 3. Fonctionnement (l'essentiel)
- **Interface native PySide6 uniquement** (v3.1) : aucun serveur HTTP, aucun navigateur, aucune
  dépendance Flask/webview. `python app.py` ou l'exe ouvre la fenêtre.
  - `main_window.py` : pages Bordereaux / Ventes via la barre latérale (fondu léger à l'arrivée), toasts de confirmation, synchronisation en QThread, vérification
    globale des suivis, import `.eml` (bouton + glisser-déposer), préférences `QSettings`
    (tri, vue compacte, géométrie).
  - **Comportement Windows** : `QSystemTrayIcon` (Ouvrir / Vérifier les suivis / Quitter) ; la
    croix masque la fenêtre dans la zone de notification (notification une seule fois) ; un
    clic sur une notification rouvre la fenêtre (`messageClicked`) ;
    instance unique par dossier de données (`QLockFile` sur `data/app.lock` + canal
    `QLocalServer` pour réafficher la fenêtre) ; `VINTED_NO_TRAY=1` et `VINTED_SMOKE_SECONDS`
    pour les tests ; erreurs non gérées et démarrage journalisés dans `data/app.log`.
  - **Raccourcis clavier** : F5 synchroniser, Ctrl+F recherche (bascule sur Bordereaux),
    Échap effacer la recherche (page Bordereaux seulement), Ctrl+Q quitter pour de bon.
  - **Suivi automatique** : `auto_tracking_config_load/state_load/start` +
    `ensure_tracking_fresh` au démarrage dans un fil de fond ; l'UI regarde toutes les 30 s
    (`_poll_auto_tracking`) et annonce colis partis / états changés (barre d'état + tray).
  - **Synchro automatique des boîtes mail** : réglage dans Réglages (désactivée par défaut) +
    `settings.json` (`mail_sync.auto`, `mail_sync.interval_min` 15–1440) ; toutes les 30 s
    `_background_tick` → `_maybe_auto_sync` lance `_SyncWorker` si dû ; au démarrage aussi
    (singleShot 1,5 s). État dans `data/auto_sync.json` (mis à jour aussi par les synchros
    manuelles) ; si du nouveau → statut + notification tray « Nouveautés Vinted », sinon silencieux.
  - **Mise à jour** : bannière dans la fenêtre si `updates.check_for_update()` trouve une release
    plus récente (thread, 2,5 s après le démarrage ; ignorée en `offscreen` ou
    `VINTED_NO_UPDATE_CHECK=1`) ; bouton **« Mettre à jour maintenant »** (actif si la release
    contient l'installeur `BordereauxVentes-Setup-<version>.exe`) : téléchargement de l'asset en
    tâche de fond (`_UpdateDownloadWorker`, progression en %, `updates.download_update` avec
    vérification SHA-256 et taille), puis lancement silencieux de l'installeur
    (`/SILENT /CLOSEAPPLICATIONS /NORESTART /SUPPRESSMSGBOXES`) et fermeture de l'application ;
    l'installeur la relance (entrée `[Run]` `skipifnotsilent` dans `installer.iss`). En cas
    d'échec (pas d'installeur joint, réseau, empreinte), message dans la bannière et boutons
    réactivés. « Voir la version » ouvre la release, « Plus tard » mémorise la version ignorée
    dans `QSettings` (`updates/dismissed`). Dépôt privé → jeton `gh auth token`.
  - **Liste des bordereaux virtualisée** : `QListView` + modèle plat (éléments `category`,
    `group`, `row`, `empty`) + délégué qui peint et teste les clics ; `set_query`/`set_sort`/
    `set_rows` ne reconstruisent qu'une liste Python (ms), aucun widget par ligne.
  - **Impression des bordereaux sélectionnés** : bouton **Imprimer (n)** dans la barre d'outils
    (activé dès qu'au moins un bordereau est coché). `MainWindow._print_ids` lit QSettings
    `printing/printer` et `printing/watermark`, puis affiche **d'abord** `PrintPreviewDialog` avec
    les pages rendues par `actions.preview_labels` (300 dpi, mêmes transformations que
    l'impression) et le nom de l'imprimante résolue ; curseur d'attente pendant les rendus.
    **Rien n'est envoyé avant « Imprimer »** dans l'aperçu ; « Annuler » n'imprime rien. Après
    acceptation seulement, `actions.print_labels` transmet à `printing.print_labels` le PDF et le
    nom d'article de chaque bordereau. Rendu `pypdfium2` **à 600 dpi pour l'impression**
    (uniquement la zone de l'étiquette, `crop`) et 300 dpi pour l'aperçu ; **redimensionnement
    automatique** : sur une page A4, seul le cadre de l'étiquette de transport est gardé
    (notice, preuve de dépôt, fiche destinataire et points de proximité sont écartés), il est
    pivoté s'il est en paysage (Chronopost) puis ajusté sans déformation et centré sur la page
    **100 × 150 mm** ; repli sur le contenu non blanc si aucun cadre ; page envoyée via `QPrinter`
    (QtPrintSupport) et son pilote Windows (réduction soignée 600 → 203 dpi), un bordereau par
    page ; filigrane = nom d'article en gris clair semi-transparent (7 pt, réduit à 6 puis 5 pt
    si besoin), placé automatiquement dans une **zone blanche** de l'étiquette (de préférence
    vers le bas, centré dans la plage libre) : il ne recouvre jamais texte, cadre, code-barres
    ni bande noire, et n'est pas ajouté s'il n'y a aucune place libre. L'aperçu s'ouvre à la
    taille de l'écran et passe en bande de vignettes horizontale sous 720 px. Carte
    **Réglages → Impression des bordereaux** : file d'impression (défaut « Automatique » =
    préfère une imprimante d'étiquettes, sinon défaut Windows) et case de filigrane, écrites
    immédiatement dans QSettings. Les bordereaux sans PDF sont ignorés et signalés.
- **Page Bordereaux** : 6 catégories (`A_ENVOYER_URGENT` < 48 h, `A_ENVOYER`, `EN_TRANSIT`,
  `LIVRE`, `TERMINE`, `ANNULE`) ; preuve d'envoi : marquage manuel > suivi transporteur >
  échéance dépassée. Chips « expiré / bientôt », lien de suivi cliquable, fusion par groupe
  ou sélection, photos en cache.
- **Page Ventes** : le CA, le bénéfice, la marge et les graphiques ne comptent **que les ventes
  confirmées** (« La transaction est finalisée ») ; les ventes en attente et annulées sont
  affichées à part (KPI dédiés, filtres). Coûts : `None` = non saisi (bandeau « sans coût
  d'achat »), `0` = explicitement nul ; `listed_at` (AAAA-MM-JJ) éditable ; suppression
  confirmée. Export CSV 12 colonnes via `services.sales_csv`.
- **Ventes** : statut = mail « La transaction est finalisée » ; sans confirmation après
  `CONFIRM_DELAY_DAYS` (14 j) → annulée. Rapprochement vente ↔ bordereau
  (`sales.sale_label_links`) : même boîte + même titre, vente antérieure au bordereau ; quand
  une finalisation existe, son **montant** départage les articles vendus plusieurs fois
  (vente du même prix prioritaire), sinon la vente antérieure la plus proche dans le temps
  (Vinted envoie le bordereau juste après la vente ; résiste aux pauses entre deux séries).
- **Mots de passe** : `data/mail/<compte>/secret` chiffré DPAPI sur Windows (compte Windows
  courant, machine) ; ancien clair lu tel quel et converti au démarrage (`accounts.migrate_secrets`).
- **Suivi** : transporteurs sans suivi public (Mondial Relay, GLS, DPD, UPS, Relais Colis) →
  dans le dialog Suivi, bouton « Ouvrir + marquer envoyé » (ouvre la page + `mark_sent`) et
  « Copier » le n° ; Colissimo/Chronopost/Vinted Go/Colis Privé gardent « Vérifier maintenant ».
- **Suivi** : `laposte.fr` (Colissimo, Chronopost), `carrier.vintedgo.com` ; Mondial Relay
  n'expose rien de public → « Page du transporteur » + « Marquer envoyé ».
- **Base SQLite** `data/vinted.db` (table `records` : collection + clé + JSON, et `meta`).
  `db_load()` renvoie toujours le même dictionnaire (`labels`, `sales`, `completed`,
  `accounts`, `seen_uids`) ; `db_save()` n'écrit **que les lignes modifiées**.
  `data/settings.json` reste un petit JSON (réglage `tracking` du suivi auto, anciens réglages).
- **Données** : `VINTED_DATA=<dossier>` force le dossier ; sinon `data/` à côté de l'exe ou du code.
  Mots de passe dans `data/mail/<compte>/secret` (jamais dans la base).

## 4. Commandes utiles
```powershell
# lancer en développement (fenêtre)
.\.venv\Scripts\python.exe app.py
# suite de tests versionnée (données temporaires, interface hors écran)
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # une fois (pytest 8.x)
.\.venv\Scripts\python.exe -m pytest -q
# test rapide : fermeture automatique après 8 s, sans icône de notification
$env:VINTED_SMOKE_SECONDS="8"; $env:VINTED_NO_TRAY="1"; .\.venv\Scripts\python.exe app.py
# reconstruire exe + installeur (utilise .venv s'il existe, Inno Setup 7 requis)
powershell -NoProfile -File packaging\build.ps1
```
- Programme : `dist\BordereauxVentes\BordereauxVentes.exe`
- Installeur : `packaging\Output\BordereauxVentes-Setup-4.0.2.exe` (par utilisateur, sans admin)
- Dépendances : `pypdf`, `pypdfium2` (rendu des PDF pour l'impression), `PySide6-Essentials`
  (dont QtPrintSupport), `pyinstaller`, `curl_cffi` (empreinte TLS navigateur pour l'API Vinted,
  collectée par `collect_all("curl_cffi")` dans le spec ; voir `requirements.txt`) ;
  tests : `pytest>=8.0,<9` (`requirements-dev.txt` — pytest 9 plante avec Python 3.10.0).
  `.venv/` local est ignoré par git ; Inno Setup 7 : `%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe`.
- Tests versionnés : `python -m pytest -q` depuis la racine (config `pytest.ini`,
  `testpaths = tests`). Scripts jetables éventuels : racine uniquement (ignorés par git).

## 5. Pièges connus
- **Instance unique** : sous Windows, `QLocalServer.listen()` accepte plusieurs serveurs avec le
  même nom ; c'est `QLockFile` (`data/app.lock`) qui garantit l'instance unique.
- **Tray** : `QSystemTrayIcon.isSystemTrayAvailable()` est faux en `offscreen` ; en test, la
  croix ne masque que si `win._tray` est renseigné.
- **Photos** : URLs Vinted distantes, chargées en tâche de fond (`QThreadPool`) et mises en
  cache dans `data/photos/` ; hors ligne la vignette reste un carré neutre.
- `gh.exe` : `C:\Program Files\GitHub CLI\gh.exe` (chemin complet si le PATH n'est pas relu) ;
  `git.exe` : `C:\Program Files\Git\cmd\git.exe` (pas toujours dans le PATH d'un shell neuf).
- L'icône de notification et le thème suivent Windows (`VINTED_THEME=dark|light` pour forcer).
- Le dossier de travail NAS peut être lent : les builds (`dist/`, `build/`) restent hors git.
- **DPAPI** : un secret chiffré n'est lisible que par le même compte Windows sur la même machine ;
  sur un `data/` partagé entre PC, ressaisir le mot de passe sur chaque PC ou définir
  `VINTED_PLAIN_SECRETS=1` (stockage en clair volontaire, migration DPAPI désactivée).
- **Mise à jour** : dépôt privé → sans jeton `gh`/`GH_TOKEN`, `latest_release()` renvoie None
  silencieusement ; la vérification est sautée si `QT_QPA_PLATFORM=offscreen` ou
  `VINTED_NO_UPDATE_CHECK=1` (tests).

## 6. État
- **Correctif API bordereau (main, 01/01/2027, non publié — aucune release ni installeur)** :
  le bouton « Obtenir le bordereau d'envoi » de Vinted ne passe pas par
  `GET /api/v2/shipments/<id>/label_url` (lecture seule : renvoie `{"label_url": null,
  "code": 0}` sans rien générer) mais par **`POST https://api.vinted.fr/escrow-order-fulfilment/app/v1/escrow_orders/<transaction_id>/shipment/order`**
  avec `{drop_off_type, label_type}` ; relevé dans le chunk JS du site et vérifié en réel le
  01/01/2027 sur la transaction `25756960905` (Mondial Relay, jour même) : `drop_off_type:
  null` + `label_type: "printable"` → `200` corps vide, puis statut expédition
  `label_sent` / transaction « Bordereau envoyé au vendeur » et `label_url` S3 non nul.
  `drop_off_type: "point"` et `reusable_package_selected: false` (envoyés à tort par des
  essais) ont donné `label_failed` : le site omet ces champs quand ils ne s'appliquent pas.
  `vinted_api.request_shipping_label` utilise désormais ce POST (lecture des options par
  `label_options`, refus clairs `no_label`/`needs_choice`, puis lecture de `label_url`),
  `_api_json_post` accepte le corps vide ; tests mis à jour/ajoutés (**98 tests verts**, CI
  verte run `53163678431`, commit `25605b7`). Vérification de bout en bout : la synchro auto
  de l'appli installée (01/01 à 17:07) a importé `25756960905.pdf` dans `data/pdfs/`
  (54 PDFs), le statut Vinted affichant « Bordereau envoyé au vendeur ». L'appli installée
  reste en v4.0.2 (ancien appel GET) tant qu'une version n'est pas publiée/installée.
- **v4.0.2 (31/12/2026, release publiée)** : release « Latest »
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v4.0.2 — asset
  `BordereauxVentes-Setup-4.0.2.exe` (66 621 081 octets, SHA-256
  `4EDEDC1AADACB510D091DF3276A4B3C26544D6D72D6342B0F26807AD4C58900C`), tag `v4.0.2` sur le commit
  `ec39899`. Correctif de la **fenêtre « Historique »** : la synchro retient le nombre de jours
  utilisés (`seen_days` par compte) ; quand on élargit la fenêtre (ex. 90 → 365 j), les mails déjà
  vus mais restés hors fenêtre sont **relus et importés** au lieu d'être ignorés. 95 tests verts,
  CI verte.
- **v4.0.1 (31/12/2026, release publiée)** : release « Latest »
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v4.0.1 — asset
  `BordereauxVentes-Setup-4.0.1.exe` (66 621 108 octets, SHA-256
  `02FFCF4689C817463C91F48EABA65BF9CA48E819DFEE9B30C8180D73D1177187`), tag `v4.0.1` sur le commit
  `a0c087b`. Correctif du **rapprochement vente ↔ bordereau** : quand une nouvelle vente survient
  après une pause (plusieurs semaines), son bordereau se rattache désormais à sa propre vente
  (la plus proche dans le temps) au lieu d'une vieille vente orpheline — ce qui le classait à tort
  en « Commandes annulées » au lieu de « À envoyer ». 94 tests verts, CI verte.
- **v4.0.0 (31/12/2026, release publiée)** : release « Latest »
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v4.0.0 — asset
  `BordereauxVentes-Setup-4.0.0.exe` (66 630 299 octets, SHA-256
  `DE237DA5F4A5009BE037DFBE4F330B399F171C49CAAD206831DF420DC0FE6164`), tag `v4.0.0` sur le commit
  `e61b043`. Contenu : synchronisation des mails rétablie et robustesse du démarrage.
  **Synchro rétablie** : (1) **iCloud** — la recherche IMAP qui combine `SUBJECT` et `SINCE`
  renvoyait zéro résultat (`[None]`) sur iCloud alors que les mails existaient (0 mail importé,
  `seen_uids` jamais rempli) ; la recherche (`search_criteria()` dans `vinted/ui/sync.py`)
  n'utilise plus `SINCE`, la fenêtre `days` est appliquée côté client sur la date du mail
  (`_mail_datetime`). (2) **bordereau « shipping label »** — Vinted envoie désormais le bordereau
  avec ce sujet (anglais) et un PDF `Bordereau-Vinted-….pdf` ; `parse_label` le reconnaît par le
  sujet (« bordereau », « shipping label ») **ou** par le nom du PDF joint (le PDF reste
  obligatoire, les mails « transaction finalisée »/« transfert » n'en ont pas). **Robustesse
  démarrage** : `storage.py` bascule sur un dossier local (`%LOCALAPPDATA%\Bordereaux &
  Ventes\data`) si le dossier de données est inaccessible (partage réseau pas monté, emplacement
  en lecture seule…) au lieu de s'arrêter sur une `PermissionError`. **93 tests verts**
  (9 nouveaux), CI verte (runs `52859591544`, `52859866713`, `52860767989`, `52861746765`).
  Vérifié en réel : boîte iCloud 0 → 53 mails trouvés, bordereau « shipping label » reconnu,
  bascule de secours testée en bout en bout. Build PyInstaller + Inno Setup 7 OK, absence de
  `data/` dans `dist` vérifiée, `--version` → 4.0.0.
- **v3.9.1 (30/12/2026, release publiée)** : release « Latest »
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.9.1 — asset
  `BordereauxVentes-Setup-3.9.1.exe` (66 617 960 octets, SHA-256
  `B7960CF733C7081F8F9F312FC844940ABCBE1019F1A7857FDECD014DED36CDAC`), tag `v3.9.1` sur le commit
  `f7b0a13` (« Version 3.9.1 : correctifs iCloud, fournisseur/port et Reglages responsives »),
  documentation `99c29b7` puis mise à jour de cette fiche. Contenu : les trois correctifs
  ci-dessous (synchro iCloud `[None]`, fournisseur/port des préréglages, Réglages responsifs),
  84 tests verts, CI verte (runs `52757100216`, `52757311353`, `52757796752`, `52758325789`,
  `52758439661`). Build PyInstaller + Inno Setup 7 OK (étapes lancées directement avec le `.venv`
  et `ISCC.exe` : `build.ps1` sous PowerShell 5 s'arrête sur les lignes INFO que PyInstaller
  écrit sur stderr avec `$ErrorActionPreference=Stop`), absence de `data/` dans `dist` vérifiée.
  Smoke de l'exe construit OK : `--version` → 3.9.1, lancement hors écran sur un `VINTED_DATA`
  temporaire via Python (code 0, journal de démarrage écrit) ; `Start-Process -Wait` de PowerShell
  reste bloqué dans cette session de build comme pour la v3.9. Asset retéléchargé depuis GitHub :
  taille et SHA-256 identiques. La bannière de mise à jour 3.9 → 3.9.1 fonctionne (installeur
  relancé en silencieux par `[Run] skipifnotsilent`), `data/` conservé.
- **Détail des correctifs du 30/12/2026 (inclus dans la v3.9.1)** : commits sur `main`, poussés et CI verte :
  - `1493f77` **synchro IMAP** : `UID SEARCH` peut répondre `(OK, [None])` (iCloud, aucun mail
    correspondant) ; `sync._search_uids()` traite `None`/vide comme une liste vide, les entrées
    `fetch` sans corps sont ignorées sans erreur. Fini `'NoneType' object has no attribute 'split'` ;
    la boîte est marquée synchronisée et l'erreur effacée. Vérifié sur le compte iCloud réel
    (lecture seule : `SEARCH OK`, brut `None`) et par `sync_all` sur une **copie** de ses données
    (deux boîtes lues, 0 erreur, API Vinted non appelée). `tests/test_sync.py` (2 tests).
  - `d718bff` **Réglages fournisseur/port** : `PRESETS` porte `(nom, serveur, port)` ; changer de
    fournisseur règle le serveur ET le port ; éditer une boîte affiche son vrai fournisseur
    (iCloud pour `imap.mail.me.com`, « Autre serveur » pour un hôte inconnu, au lieu d'Infomaniak) ;
    en création, taper une adresse connue (`icloud.com`, `me.com`, `mac.com`, `gmail.com`,
    `outlook/hotmail/live`, `yahoo`, `free.fr`, `orange/wanadoo`, `infomaniak/ik.me`) choisit
    fournisseur + serveur + port sans écraser un serveur saisi à la main ; aide iCloud (mot de
    passe d'application, port 993) ; `test_settings_dialog_provider_preset_and_port`.
  - `63ae172` **Réglages responsives** : cartes de boîtes en widgets repliés (`_AccountRow`,
    `_AccountList` recalcule la hauteur des cartes à chaque largeur ; l'erreur iCloud complète est
    lisible), cases à cocher `_CheckRow` et titres/section à retour à la ligne, marges réduites en
    étroit, liste à hauteur proportionnelle (24 %, 96–170 px), taille mini 400 × 360, bouton
    **Fermer** sorti de la zone défilante (toujours visible). Test responsive étendu : large 980,
    700 × 760, 600 × 620, **400 × 400**, texte complet (hauteur `heightForWidth`), « Fermer » visible.
  - **84 tests verts** ; CI verte : runs `52757100216` (`1493f77`), `52757311353` (`d718bff`),
    `52757796752` (`63ae172`). Captures de contrôle large/étroit hors dépôt (`apercus-settings-reel/`).
- **v3.9 (28/12/2026, release publiée)** : **API Vinted en lecture seule** — nouvelle carte
  **Réglages → Compte Vinted** : colle le jeton `access_token_web` (récupéré dans le navigateur),
  se connecte à `GET /api/v2/users/current` et affiche le profil (pseudo, note, avis, abonnés,
  articles, localisation, badges). Aucune recherche d'articles, aucune messagerie, aucune
  écriture, aucun bot. Jeton chiffré DPAPI dans `data/vinted_api/secret` (jamais affiché, jamais
  en base). Client `vinted/vinted_api.py` (erreurs `VintedApiError`), icône « user » dans
  `theme.py`. **Correctif connexion (28/12/2026)** : Vinted/Cloudflare répondait une page de
  challenge 403 « Enable JavaScript and cookies » à toute requête `urllib` ; le module passe à
  **curl_cffi** (`impersonate="chrome"`, empreinte TLS navigateur) et envoie le jeton
  **uniquement via `Authorization: Bearer`** (le cookie `access_token_web` redéclenchait le
  challenge) — vérifié : sans jeton / jeton invalide, l'API répond 401 JSON et non plus 403 HTML.
  `curl_cffi>=0.7` ajouté à `requirements.txt` et collecté dans le spec. **Protections anti-ban** :
  écart minimal de 5 s entre requêtes (`VINTED_API_MIN_INTERVAL`), verrou une requête à la fois,
  pause persistante (`data/vinted_api/state.json`) après 429 (15 min) ou 403 HTML anti-bot
  (1 h, `Retry-After` respecté), aucune rafale ni retry sur 429/403, jeton caviardé dans les
  erreurs, requêtes uniquement à la demande (aucun appel en arrière-plan).
  **Cache local du profil (28/12/2026)** : `data/vinted_api/cache.json` (dans `data/`, donc
  conservé aux mises à jour et réinstallations) ; `fetch_current_user` sert d'abord le cache
  (`cache_get`/`cache_save`/`cache_clear`/`cache_age`) et n'appelle Vinted que s'il est absent
  ou expiré (TTL 24 h, `VINTED_API_CACHE_TTL` ; `force=True` pour ignorer) ; le cache est lié à
  l'empreinte SHA-256 du jeton (jamais le jeton) et effacé quand on oublie le jeton ;
  l'interface ouvre directement le profil en cache et indique « aucune requête envoyée ».
  **Bordereau d'envoi automatique (28/12/2026)** : quand la synchro e-mail détecte une nouvelle
  vente (mail « vendu ») et qu'un jeton Vinted est enregistré, `sync_all` appelle
  `vinted_api.request_pending_labels()` : la messagerie Vinted (`inbox?filter=orders_todo`)
  donne les commandes à expédier, puis `request_shipping_label` fait le GET
  `/api/v2/shipments/<shipment_id>/label_url` (équivalent du bouton « Obtenir le bordereau
  d'envoi » de Vinted) ; Vinted génère alors le bordereau et l'envoie **par e-mail**, que la
  synchro suivante importe comme d'habitude (pas de nouveau téléchargement dans l'appli).
  Anti-doublon : `data/vinted_api/label_requests.json` (12 h par transaction, 5 demandes max
  par appel, arrêt sur 401/403/429), même temporisation/pause que le reste. Vérifié en réel :
  `fetch_transaction` lit les transactions de ton compte (shipment id) et `GET .../label_url`
  répond `code 0` (GET seul ; POST/PUT → 404) ; la demande effective sera confirmée à la
  prochaine vente. Vue « data » de la version installée : 17 bordereaux et 19 ventes
  (transactions lues avec succès, toutes déjà livrées — donc aucun bordereau à redemander).
  Tests : **81 pytest verts** (23 dans `tests/test_vinted_api.py` — stockage du jeton,
  normalisation du profil, appel réussi via Bearer + curl_cffi, erreurs 401/403/429/réseau,
  pause persistante, temporisation, caviardage, réponse illisible, cache réutilisé sans réseau,
  expiration/forçage, effacement du cache, transaction/expédition lue, action label_url,
  découverte des commandes à expédier, anti-doublon, arrêt sur blocage, déclenchement par
  synchro d'une nouvelle vente — et 3 dans `test_ui.py` : connexion réussie + échec sans
  enregistrement, carte réactive large/étroit, affichage depuis le cache sans requête).
  **Release GitHub v3.9 publiée** (28/12/2026, « Latest ») :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.9 — asset
  `BordereauxVentes-Setup-3.9.exe` (66 612 391 octets, SHA-256
  `19E24CABCE4B76C474CC0E9573E68EB4598B31089F4018EEFD69F157C6E19EB1`), tag `v3.9` sur le commit
  `1eac655` (« Version 3.9 : API Vinted (compte, cache, bordereau d'envoi automatique) et
  documentation »). Build PyInstaller + Inno Setup 7 OK (`curl_cffi` + `libcurl-impersonate`
  présents dans `_internal`, absence de `data/` dans `dist` vérifiée). Smoke de l'exe construit
  non exécuté : Windows SmartScreen a bloqué le lancement (fenêtre non visible dans la session
  de build) ; le lancement hors écran reste couvert par `test_smoke.py`, 81 tests verts, CI
  verte (run `52395733963`). Le passage 3.8 → 3.9 se fait par la bannière de mise à jour en un
  clic (l'installeur 3.9 relance l'application).
- **v3.5 : refonte UI « Vinted affirmé » terminée** (phases A à F de `PLAN_UI.md`, 27 tests) —
  palette v2 (fond teinté, aqua/ambre, tokens), QSS v2 (cartes radius 14, boutons dégradés),
  icônes dessinées (`theme.icon`), ombres, anneau « Éditorial G1 » ; barre latérale gauche teal
  dégradée (repliée en icônes quand la barre supérieure ne tient plus, ≈ 1256 px ; menu ⋯ en
  étroit), barre supérieure titre + actions, toolbar Bordereaux sur 2 rangées, chips de
  catégories cliquables (`FlowLayout`), liste des bordereaux responsive (cartes 2 étages < 760 px,
  boutons à icônes, états vides illustrés) ; page Ventes responsive (KPI 5/3/2 colonnes,
  graphiques et insights 2→1, colonnes secondaires masquées < 780 px, pastilles KPI, bandeau
  ambre à icône) ; Réglages en cartes + 1 colonne < 860 px, Suivi du colis en cartes à icônes,
  toasts de confirmation (`toast.py`), fondu entre pages (`MainWindow._fade_stack`) ; contraste
  renforcé (gris `#42565a`, encre `#0e2226`, police 11 pt). Recette clair/sombre 1440/1100/860/760
  et DPI (captures `apercus-ui/` hors dépôt) ; fenêtre min 760×560.
- **v3.4 : contrôles modernisés** — boutons (arrondis, survol/appui/focus, primaires avec
  variantes clair/sombre), listes déroulantes et compteurs avec chevrons dessinés et popup
  stylée, cases à cocher personnalisées (QSS + délégué de la liste des bordereaux), champs
  avec états survol/focus, listes et barres de défilement plus douces. Icônes PNG générées
  dans `data/cache/icones/` selon la palette (`theme._icons`).
- **v3.8 (28/12/2026)** : **impression
  des bordereaux cochés en 10 × 15 cm** sur imprimante d'étiquettes, filigrane discret du nom
  d'article en bas à gauche, choix de l'imprimante et du filigrane dans **Réglages → Impression
  des bordereaux**, bouton **Imprimer (n)** dans la barre d'outils. Rendu PDF par `pypdfium2`
  (ajouté à `requirements.txt`, récupéré par PyInstaller via les hooks
  `pypdfium2`/`pypdfium2_raw`), `QPrinter` + `PySide6.QtPrintSupport`.
  **Redimensionnement automatique (28/12/2026)** : analyse des 17 bordereaux PDF réels du
  dossier `data/pdfs/` de l'application installée (lu sur demande explicite de l'utilisateur,
  jamais commité) — quatre mises en page A4 : Colissimo 100,5 × 120,5 mm (pochette + notice
  135 × 188 mm à côté, preuve de dépôt), Chrono Relais/Chronopost 145,3 × 111,5 mm en paysage
  dans le bas de page (à pivoter), Mondial Relay/InPost 100,1 × 150,1 mm (fiche destinataire à
  droite), Vinted Go 96,7 × 139,7 mm. La détection du cadre d'étiquette ignore notices et
  autres panneaux, pivote les cadres paysage, remplit 100 × 150 mm sans déformation et gère
  plusieurs étiquettes sur une page ; repli sur le recadrage des marges blanches. Sortie PDF
  de contrôle des 17 réels : 17 pages en 99,8 × 149,9 mm ; planche contact des 17 sorties
  contrôlée visuellement (hors dépôt).
  **Aperçu avant impression (28/12/2026)** : au clic sur **Imprimer (n)**, `MainWindow._print_ids`
  rend d'abord les pages finales avec `actions.preview_labels` (300 dpi, mêmes recadrage,
  rotation et filigrane) et ouvre `PrintPreviewDialog` (`vinted/ui/print_preview.py`) : vignettes
  de toutes les pages, grand aperçu de la page choisie, « Page n / N », imprimante qui recevra
  le travail. L'impression réelle (`actions.print_labels` → `printing.print_labels`) n'est
  lancée qu'après **Imprimer** ; **Annuler** n'imprime rien ; sans imprimante détectée, le
  bouton Imprimer de l'aperçu est désactivé. `printing.render_labels` factorise le rendu sans
  impression.
  **Qualité, filigrane et responsive (28/12/2026)** : impression rendue à **600 dpi** uniquement
  sur la zone de l'étiquette (`page.render(crop=…)`, repli page entière à 400 dpi maxi), aperçu
  à **300 dpi**, vignettes 2× ; filigrane placé automatiquement dans une zone blanche
  (`_find_watermark_spot`, 7 → 6 → 5 pt, centré, jamais sur l'encre, omis sans place libre) —
  vérifié sur les 17 PDF réels de l'app installée : 0 pixel encré modifié pour chacun (planche
  contact hors dépôt) ; dialogue d'aperçu responsive (large : vignettes à gauche ; < 720 px :
  bande horizontale au-dessus, aperçu entier sans troncature, libellés « Page n » complets,
  `_fit_to_screen`, vignettes DPR 2). Règle « toute nouveauté d'interface doit être responsive,
  testée en large et en étroit » ajoutée dans `AGENTS.md` (section dédiée) et `CONTEXT.md` §1.
  Tests : **55 pytest verts** (17 nouveaux depuis la v3.7 : 13 dans `tests/test_printing.py` —
  imprimante, 10 × 15, filigrane dont 2 tests « jamais sur l'encre / omis sans place », haute
  résolution, sortie PDF, action, 4 détections de cadre, aperçu — et 4 dans `test_ui.py` : flux
  du bouton Imprimer avec aperçu/annulation/échec, dialogue d'aperçu, dialogue responsive,
  carte Réglages), CI verte : runs `52190380048` (`5970be6`), `52190636671` (`47bf40f`),
  `52190863690` (`6870123`), `52193008347` (`4c8bac8`), `52194835560` (`5215a30`), `52195484118`
  (`1bae889`, vignettes « Page n » entières) et `52196858973` (`2aeea90`, qualité 600/300 dpi,
  filigrane dans un espace vide, dialogue responsive). Recettes réelles du 28/12/2026
  avec une étiquette synthétique de test (« BORDEREAU DE TEST », aucune donnée client) :
  la première (étiquette simple) a été envoyée par `printing.print_labels` à la file Windows
  **« Y41BT Label »** (pilote LabelPrinter 1.1.3.1, USB001, format du ticket 100 × 150 mm,
  203 dpi) : `True, « 1 bordereau(x) envoyé(s) à "Y41BT Label". », 1 page`, file vide et
  imprimante « Normal » après 3 s ; la seconde (page A4 type Colissimo avec notice noire à
  droite, exclue par la détection de cadre) a été acceptée dans la file (1 page) puis
  l'imprimante est passée hors ligne (`WorkOffline = True`) avant l'impression : le travail
  de test a été annulé pour ne pas s'imprimer plus tard. La release v3.8 a ensuite été
  construite et publiée (détails ci-dessous).
- **v3.7 (27/12/2026)** : **mise à jour en un clic** — bouton « Mettre à jour maintenant » dans la
  bannière → télécharge l'installeur de la dernière release GitHub (asset, progression, taille et
  SHA-256 vérifiés), le lance en mode silencieux puis l'application se ferme ; l'installeur
  relance l'application (entrée `[Run]` `skipifnotsilent`). Erreurs affichées dans la bannière,
  boutons réactivés. Tests : 37 pytest verts.
- **v3.6 (27/12/2026)** : dialogue Réglages ouvert à une taille qui tient dans
  l'écran et sans débordement horizontal (colonnes/étiquettes adaptatives, boutons en flux,
  colonne unique < 860 px) ; carte « Meilleurs articles » sur fond de carte (widget hôte
  transparent, plus de rectangle sombre à angles carrés) ; tableau « Mes ventes » avec cases
  d'édition encadrées visibles même sur la ligne sélectionnée (`_FieldDelegate`) et édition au
  clic simple. Tests : 29 pytest verts (dont débordement Réglages, pixels fond/champ).
  Tests isolés avec QSettings en INI temporaire (`conftest.py`).
- **v3.3 : application 100 % native, plan complet (phases 0 à 7), palette Vinted classique +
  améliorations 2, 3, 11, 13, 14, 16** — synchro auto des boîtes mail (Réglages, état
  `auto_sync.json`), rapprochement vente ↔ bordereau par montant de finalisation, bannière de
  mise à jour GitHub, Mondial Relay « Ouvrir + marquer envoyé » + copie du n° de suivi,
  mots de passe chiffrés DPAPI (migration auto des anciens secrets en clair), **suite de tests
  versionnée `tests/` (21 tests pytest) + GitHub Action `Tests` sur windows-latest**.
  Détail des tests : noyau (`test_data.py`), DPAPI (`test_secrets.py`), synchro auto
  (`test_autosync.py`), mises à jour (`test_updates.py`), interface Qt hors écran
  (`test_ui.py`), lancement réel CLI + smoke (`test_smoke.py`). CI vérifiée verte sur
  `windows-latest` (21 passed) : https://github.com/gokilla49/vinted-bordereaux/actions/runs/51992483606
  — le jeton `gh` a le scope `workflow` (nécessaire pour pousser `.github/workflows/`).
  l'ancienne interface web (Flask, HTML/JS, pywebview, pystray) et `vinted/desktop.py` ont été
  supprimés après parité complète.
- Fait : réglages complets (boîtes multiples, suivi auto, redémarrage), page Ventes complète
  (9 KPI, 5 graphiques QPainter, « À savoir », top 5, tableau éditable, CSV), tray + instance
  unique + suivi auto annoncé + journal, base SQLite, vignettes en cache, **liste des
  bordereaux virtualisée** (400 bordereaux : reconstruction ~2–6 ms, recherche ~2–4 ms),
  raccourcis clavier, thème sombre vérifié (Bordereaux, Ventes, Réglages). **Palette « Vinted
  classique »** choisie par l'utilisateur (teal `#007782` sur blanc/gris clair ; sombre :
  anthracite + teal clair `#3fb8c4`) — aperçus dans `apercus-couleurs/` (hors dépôt).
- Corrections notables : imports manquants réparés dans `autotracking.py` (`db_load`/`db_save`)
  et `sales.py` (`parsedate_to_datetime`), preset iCloud, coûts nullables, résumé de synchro
  qui n'est plus écrasé par la barre d'état.
- **Release GitHub v3.8 publiée** (28/12/2026, « Latest ») :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.8 — asset
  `BordereauxVentes-Setup-3.8.exe` (64 353 765 octets, SHA-256
  `70170CFC391A6CD421D75A529D13DBBDB1698E1535AFD2EEFEFEA3E89FF50F7D`), tag `v3.8` sur le commit
  `7f9e31d` (« Version 3.8 : impression etiquettes 10x15, apercu avant impression, filigrane
  intelligent et qualite 600 dpi »). Contenu : impression des bordereaux en 10 × 15 cm sur
  imprimante d'étiquettes (file « Y41BT Label »), détection automatique du cadre utile du
  bordereau (Mondial Relay/InPost, Vinted Go, Colissimo, Chrono Relais/Chronopost), aperçu avant
  impression avec confirmation, filigrane du nom d'article placé dans un espace vide (jamais sur
  l'encre, omis sans place), rendu 600 dpi pour l'impression et 300 dpi pour l'aperçu, vignettes
  en double résolution, dialogue d'impression responsive (repli sous 720 px), règle de
  responsivité ajoutée dans `AGENTS.md` et `CONTEXT.md`. 55 tests pytest verts, CI verte (run
  `52283726265`), build PyInstaller + Inno Setup 7 OK (`pypdfium2_raw\pdfium.dll`,
  `PySide6\Qt6PrintSupport.dll` et plugin d'impression présents dans `_internal`), absence de
  `data/` dans `dist` vérifiée, smoke test de l'exe construit OK (lancement, fenêtre « Bordereaux
  & Ventes », journal de démarrage écrit, fermeture automatique après 8 s), asset retéléchargé
  depuis GitHub et SHA-256 vérifié. Le passage 3.7 → 3.8 se fait par la mise à jour en un clic
  de la bannière (l'installeur 3.8 relance l'application).
- **Release GitHub v3.7 publiée** (27/12/2026, « Latest ») :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.7 — asset
  `BordereauxVentes-Setup-3.7.exe` (61 165 789 octets, SHA-256
  `945D11567456FE7C32337F1815129913BBE49DB16C872D261F9B2D041B8C818A`), tag `v3.7` sur le commit
  `3be7bc9`. Contenu : mise à jour en un clic (bouton « Mettre à jour maintenant », téléchargement
  vérifié de l'installeur de la release, installation silencieuse et relance automatique),
  38 tests pytest verts, CI verte (run `52183359668`), build PyInstaller + Inno Setup 7 et smoke
  test de l'exe OK, asset retéléchargé depuis GitHub et SHA-256 vérifié. La v3.6 ne contient pas
  le bouton : le passage 3.6 → 3.7 se fait avec l'installeur 3.7 ; la mise à jour en un clic sert
  à partir de la v3.7.
- **Release GitHub v3.6 publiée** (27/12/2026) :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.6 — asset
  `BordereauxVentes-Setup-3.6.exe` (61 164 264 octets, SHA-256
  `CCE764284C0CA2BD46381FAE9858AAF291D39CAE16DD6C361A07FE69CCC7471B`), tag `v3.6` sur le commit
  `cd019cf`. Contenu : les trois correctifs UI ci-dessus (Réglages, carte « Meilleurs
  articles », champs d'édition des ventes), 29 tests, CI verte. Build PyInstaller +
  Inno Setup 7, smoke test de l'exe OK.
- **Release GitHub v3.1** (26/12/2026) : https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.1
  — installeur `BordereauxVentes-Setup-3.1.exe` (look d'avant la palette Vinted).
- **Release GitHub v3.5 publiée** (26/12/2026, « Latest ») :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.5 — asset
  `BordereauxVentes-Setup-3.5.exe` (56 477 350 octets, SHA-256
  `1D01AA9195E3E3C204D7912A391A2ABE5163C6587C6373FC05F33BD3FBFAABB1`), tag `v3.5` sur le commit
  `4ab3b6e`. Contenu : refonte UI « Vinted affirmé » (phases A à F de `PLAN_UI.md`), 27 tests,
  CI verte. Correctif de test : nettoyage du dossier `data/` des tests plus robuste sous Windows
  (`conftest._wipe_data_dir`, échec intermittent du run CI de la phase E). Dernier ajustement de
  recette : liste des boîtes à 196 px (`Toutes les boîtes` lisible à 860 px).
- **Release GitHub v3.4 publiée** (26/12/2026, « Latest ») :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.4 — asset
  `BordereauxVentes-Setup-3.4.exe` (56 464 397 octets, SHA-256
  `4D2A282942857EAD4741CE7A6FCEFF896EBA5BCAA664A40D9B8B5DB50F284D9F`), tag `v3.4` sur le commit
  `68aad78`. Contenu : contrôles modernisés (boutons, listes déroulantes, compteurs, cases à
  cocher, champs, listes, barres de défilement, menus) en thème clair et sombre.
- **Release GitHub v3.3 publiée** (26/12/2026) :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.3 — asset
  `BordereauxVentes-Setup-3.3.exe` (56 374 720 octets, SHA-256
  `BECACE0A7EC602D52592470A829A585AB9F050C4E59CCFC3A17E79C924994B03`), tag `v3.3` sur le commit
  `d9956e5`. Contenu : synchro auto des mails, rapprochement par montant, bannière MAJ GitHub,
  Mondial Relay « Ouvrir + marquer envoyé » + copie du n°, mots de passe chiffrés DPAPI.
- **Release GitHub v3.2 publiée** (26/12/2026) :
  https://github.com/gokilla49/vinted-bordereaux/releases/tag/v3.2 — asset
  `BordereauxVentes-Setup-3.2.exe` (56 352 500 octets, SHA-256
  `6D27F7D254771AE9CC36AFCF44FE9522EC8CB5C17F81E6BB324BB7E9E3344561`), tag `v3.2` sur le commit
  `cd4f7fd`. Contenu : palette « Vinted classique » + thème sombre assorti.
  Pour une prochaine version : `build.ps1` puis
  `gh release create vX.Y <setup.exe>#<setup.exe> --target <commit> --notes-file ... --latest`.
