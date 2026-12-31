# Vinted : bordereaux + ventes & bénéfices

Application Windows **native** (PySide6) qui lit tes mails Vinted (ou des `.eml` que tu déposes) :

- **Bordereaux** : récupère le PDF joint, l'associe à l'article (avec sa photo), regroupe les bordereaux d'un même article et les fusionne en un PDF.
- **Impression des bordereaux** : coche un ou plusieurs bordereaux puis clique sur **Imprimer** dans la barre d'outils : l'appli isole automatiquement la partie utile du bordereau (le cadre de l'étiquette, sans la notice ni les autres panneaux de la page A4), la redimensionne pour l'ajuster en **10 × 15 cm** et te montre d'abord un **aperçu avant impression** de chaque page finale (après recadrage et filigrane). L'envoi sur l'imprimante d'étiquettes (par exemple la file Windows « Y41BT Label ») n'a lieu qu'après confirmation, avec le **nom de l'article** en tout petit en filigrane gris clair **dans un espace vide** de l'étiquette (jamais sur un texte, un code-barres ou une bande noire). L'imprimante et le filigrane se règlent dans **Réglages → Impression des bordereaux** (voir la section dédiée ci-dessous).
- **Suivi de colis** : le transporteur est déduit du n° de suivi (Colissimo, Chronopost, Mondial Relay, Vinted Go…) et son service public est interrogé — sans compte ni clé — pour savoir si le colis est parti. Un bordereau peut aussi être marqué **« envoyé » à la main** (bouton), et son n° de suivi corrigé ; le bouton « Copier » copie le n° de suivi. Pour les transporteurs sans suivi public (Mondial Relay, GLS, DPD…), **« Ouvrir + marquer envoyé »** ouvre la page du transporteur et marque le colis envoyé en un clic. Dès que le colis est parti, la commande passe dans « En transit » / « Livré ».
  **La vérification tourne toute seule** : au démarrage de l'appli puis à l'intervalle choisi (60 min par défaut), sans navigateur ouvert ; la liste se met à jour et annonce les colis détectés comme partis (barre d'état et notification). Réglable dans **Réglages → Suivi automatique des colis** (ou `data/settings.json` : `"tracking": {"auto": true, "interval_min": 60}`). Le bouton « Vérifier les suivis » force un passage.
- **Ventes & bénéfices** : lit les mails « Ton article s'est vendu ! » (prix, date, photo). Tu saisis tes coûts (achat, livraison, autres) et l'appli calcule bénéfices, marge, graphiques et statistiques (rythme, meilleur jour, délais…). Seules les ventes **confirmées** (« La transaction est finalisée ») entrent dans le chiffre d'affaires. Export CSV (compatible Excel FR).
- **Boîte mail** : la connexion se configure directement dans l'appli (bouton « Réglages »), avec un test de connexion et la liste de tes dossiers. Aucun redémarrage nécessaire : les réglages s'appliquent immédiatement.

Elle se connecte à ta boîte mail (IMAP, lecture seule), aux pages publiques de suivi des transporteurs, aux images produits Vinted (vignettes, mises en cache) et à GitHub pour la vérification de version. En option, si tu enregistres un **jeton Vinted** (`access_token_web`) dans **Réglages → Compte Vinted**, elle lit ton propre profil et demande à Vinted le bordereau d'envoi d'une vente (que Vinted envoie ensuite par e-mail) — jamais de recherche d'articles, jamais de scraping.

## Installer l'application (Windows 10 22H2 / 11)

1. Double-clique sur **`BordereauxVentes-Setup-4.0.2.exe`**.
2. Suis l'assistant (aucun droit administrateur demandé, installation pour ton compte).
   Tu peux cocher « raccourci sur le Bureau » et « démarrer avec Windows ».
3. Lance **Bordereaux & Ventes** depuis le raccourci : la fenêtre s'ouvre, comme n'importe
   quelle application Windows. Aucun navigateur, aucune console, aucun Python à installer.

La croix de la fenêtre ne quitte pas l'application : elle continue dans la **zone de
notification** (icône près de l'horloge) pour surveiller les colis. Clic droit sur l'icône →
*Ouvrir*, *Vérifier les suivis*, *Quitter*. Désinstallation : Paramètres → Applications.

L'application est en **instance unique** : si elle est déjà ouverte (ou cachée dans la zone de
notification), la relancer réaffiche simplement sa fenêtre. Un clic sur une notification de
colis parti rouvre aussi la fenêtre. Les erreurs sont journalisées dans `data/app.log`.

**Raccourcis clavier** : `F5` synchroniser · `Ctrl+F` aller à la recherche (page Bordereaux) ·
`Échap` effacer la recherche (page Bordereaux) · `Ctrl+Q` quitter pour de bon.

**Interface (v3.9)** : refonte « Vinted affirmé » — barre latérale de navigation (Bordereaux,
Ventes & bénéfices, Réglages), cartes à ombres douces, boutons et titres à icônes dessinées,
notifications discrètes en bas de fenêtre après chaque action. La fenêtre s'adapte de **760 × 560**
à un grand écran : sous ~1250 px la barre latérale se replie en icônes, la liste des bordereaux
passe en cartes à deux étages, les KPI et graphiques de la page Ventes se réorganisent et les
colonnes secondaires du tableau s'effacent ; les Réglages s'ouvrent à la taille de l'écran
disponible et passent en une colonne sous 860 px, sans contenu coupé à droite. L'aperçu avant
impression suit la même règle : il s'ouvre à la taille de l'écran et, sous 720 px, les vignettes
passent en bande horizontale au-dessus de l'aperçu, sans libellé coupé.
Le format des mails et la base de données sont inchangés (mise à jour sans perte).
La v3.6 corrige aussi le fond de la carte « Meilleurs articles » et rend les cases d'édition
des coûts et de la date de mise en vente visibles même sur une ligne sélectionnée.
La v3.8 ajoute l'impression des bordereaux en 10 × 15 cm sur imprimante d'étiquettes
(file Windows « Y41BT Label »…), l'aperçu avant impression après recadrage automatique, le
filigrane du nom d'article placé dans un espace vide et un dialogue d'impression responsive.

La v3.9 ajoute la carte **Réglages → Compte Vinted** : connexion avec ton jeton
`access_token_web` (profil affiché et mis en cache 24 h dans `data/vinted_api/`, jeton
chiffré DPAPI) et la **demande automatique du bordereau d'envoi** à Vinted quand la synchro
e-mail détecte une nouvelle vente — Vinted envoie ensuite le bordereau par e-mail, que
l'appli importe comme d'habitude. Aucune recherche d'articles ni scraping ; requêtes
espacées, pause automatique après blocage.

La **v3.9.1** corrige la synchronisation iCloud (une réponse vide du serveur IMAP provoquait
l'erreur « 'NoneType' object has no attribute 'split' » : elle est désormais traitée comme une
recherche sans résultat), affiche le **vrai fournisseur** d'une boîte dans les Réglages et
attribue **serveur et port ensemble** au fournisseur choisi (iCloud : `imap.mail.me.com`,
port 993, avec un mot de passe d'application Apple). Les Réglages sont plus responsives : cartes
de boîtes dont le nom et l'état (erreur comprise) reviennent à la ligne sans être tronqués, titres
et cases à cocher sur plusieurs lignes, bouton **Fermer** toujours visible, dialogue utilisable
jusqu'à 400 × 400.

La **v4.0.0** rétablit la synchronisation des mails : la recherche IMAP ne combine plus `SUBJECT`
et `SINCE` (iCloud renvoyait zéro résultat alors que les mails existaient) et reconnaît le
bordereau au sujet **« shipping label »** (anglais) ou au nom de son PDF `Bordereau-Vinted-….pdf`.
Si le dossier de données est inaccessible au démarrage (partage réseau pas monté…), l'application
bascule sur un dossier local (`%LOCALAPPDATA%\Bordereaux & Ventes\data`) au lieu de s'arrêter.

La **v4.0.1** corrige le rapprochement vente ↔ bordereau : une vente qui survient après une
pause se rattache désormais à son propre bordereau (le plus proche dans le temps) au lieu d'une
vieille vente orpheline, ce qui pouvait la classer à tort en « Commandes annulées ».

La **v4.0.2** corrige la fenêtre « Historique » : quand tu augmentes le nombre de jours relus,
les mails déjà vus mais restés hors fenêtre sont désormais relus et importés.

**Thème** : l'interface suit le thème clair/sombre de Windows — palette Vinted v2 (fond teinté
`#eef5f5`, teal `#007782` / aqua `#00bfae`, ambre `#ffb000` en clair ; anthracite et teal clair en
sombre). `VINTED_THEME=dark|light` permet de forcer.

## Lancer depuis les sources (développement)

Dans le dossier, deux commandes, l'une après l'autre :

```
pip install -r requirements.txt
python app.py
```

La fenêtre s'ouvre automatiquement (`--version` affiche la version ; `--help` liste les options).

Sur Windows, tu peux aussi **double-cliquer sur `Lancer Vinted.bat`** : il trouve Python tout
seul et démarre l'application. Il fonctionne aussi quand le dossier est sur un partage réseau
(chemin `\\NAS\...`).

**Tests** : la suite versionnée (`tests/`, pytest) utilise une base temporaire et une interface
hors écran — elle ne touche jamais à ton dossier `data/` :

```
pip install -r requirements-dev.txt
python -m pytest -q
```

Elle est aussi lancée automatiquement par GitHub Actions (workflow `Tests`) à chaque push.

Variables d'environnement utiles : `VINTED_DATA=<dossier>` (emplacement des données),
`VINTED_THEME=dark|light` (force le thème), `VINTED_SMOKE_SECONDS=8` (ferme la fenêtre au bout
de N secondes, pour les tests), `VINTED_NO_TRAY=1` (désactive l'icône de notification),
`VINTED_NO_UPDATE_CHECK=1` (désactive la recherche de mise à jour), `VINTED_PLAIN_SECRETS=1`
(mots de passe des boîtes en clair, pour un dossier `data/` partagé entre plusieurs PC).

**Mises à jour** : au démarrage, l'application compare sa version à la dernière release GitHub
du dépôt et affiche un bandeau « Mise à jour disponible » avec un bouton **« Mettre à jour
maintenant »** : l'installeur de la release est téléchargé (progression en %, empreinte SHA-256
vérifiée), lancé en mode silencieux, puis l'application se ferme et se relance automatiquement
dans la nouvelle version. « Voir la version » ouvre la release sur GitHub, « Plus tard » ne plus
être relancé pour cette version. Le dépôt étant privé, la lecture passe par le jeton de GitHub
CLI (`gh auth token`) ou les variables `GH_TOKEN` / `GITHUB_TOKEN` ; sans jeton ou sans réseau,
la vérification est simplement ignorée.

## Reconstruire l'exécutable et l'installeur

```powershell
powershell -NoProfile -File packaging\build.ps1
```

- `dist\BordereauxVentes\BordereauxVentes.exe` : le programme (mode « dossier », démarrage rapide).
- `packaging\Output\BordereauxVentes-Setup-4.0.2.exe` : l'installeur à distribuer.

Prérequis sur la machine de compilation : `pip install -r requirements.txt` (inclut PyInstaller)
et Inno Setup 7. Le script utilise automatiquement `.venv\Scripts\python.exe` s'il existe.

## Connecter une ou plusieurs boîtes mail

1. Clique sur **Réglages** dans l'en-tête.
2. Choisis ton fournisseur (Infomaniak par défaut), saisis ton adresse complète et ton mot de passe.
   Chaque fournisseur (Infomaniak, Gmail, Outlook/Hotmail, Yahoo, **iCloud**, Free, Orange) règle
   ensemble le serveur IMAP **et son port** (993 en SSL) ; en saisissant une adresse connue
   (par exemple `@icloud.com`), le fournisseur et le serveur sont choisis automatiquement.
   Pour Infomaniak, génère un **mot de passe d'application** dans le Manager (Service Mail).
   Guide : https://www.infomaniak.com/fr/support/faq/2427/synchroniser-ses-mails-sur-tous-ses-appareils
   Pour iCloud, utilise un **mot de passe d'application** (compte Apple → Connexion et sécurité →
   Mots de passe des apps) ; serveur `imap.mail.me.com`, port 993.
3. Clique sur **Tester la connexion** : l'appli vérifie le serveur et te propose la liste de tes dossiers.
4. Choisis le dossier (INBOX par défaut), puis **Enregistrer**.
5. Recommence pour chaque compte Vinted : **plusieurs boîtes coexistent** dans la même liste.
   Un champ « Nom de la boîte » (Vinted A, Vinted B…) aide à les distinguer ; une boîte peut être
   désactivée sans être supprimée ; un filtre apparaît sur la page Bordereaux dès qu'il y en a plusieurs.
6. Clique sur **Synchroniser les boîtes mail** : toutes les boîtes actives sont lues, les
   bordereaux arrivent ensemble. Une boîte en erreur (mot de passe expiré) n'empêche pas les autres.
   Sur la page Ventes, le sélecteur « Historique » permet de choisir combien de jours relire.
7. **Synchronisation automatique** (facultative, désactivée par défaut) : dans **Réglages →
   Synchronisation automatique des boîtes mail**, coche l'option et choisis l'intervalle
   (15 min à 24 h, 60 min par défaut).
   Au démarrage puis à cet intervalle, toutes les boîtes actives sont lues en arrière-plan (IMAP,
   lecture seule) et les nouveaux bordereaux / ventes / finalisations sont annoncés (barre d'état
   + notification). Réglage dans `data/settings.json` : `"mail_sync": {"auto": true, "interval_min": 60}`.

Chaque mot de passe est stocké séparément dans `data/mail/<compte>/secret` (jamais dans la base
de données, jamais affiché), **chiffré avec DPAPI** sur Windows (voir « Données »). Les réglages
historiques de `data/settings.json` deviennent automatiquement la première boîte.

Pour Gmail, il faut activer l'IMAP et utiliser un **mot de passe d'application** (validation en deux étapes).
Microsoft (Outlook/Hotmail) bloque souvent les mots de passe simples : la connexion peut échouer.
Pour iCloud, le mot de passe d'application est obligatoire ; l'application affiche désormais le
fournisseur réellement enregistré (iCloud pour `imap.mail.me.com`) et le port attribué avec le serveur.

## Redémarrer l'appli depuis l'interface

Le bouton **Réglages → Maintenance → Redémarrer l'application** relance proprement l'application
(utile après une mise à jour du code ou si elle ne répond plus). Le journal du nouveau processus
est écrit dans `data/app.log`. Si le redémarrage échoue, relance `python app.py` dans le dossier.

Sans IMAP, tu peux glisser des fichiers `.eml` dans la fenêtre ou utiliser **Ajouter des .eml**.

## Imprimer les bordereaux sur une imprimante d'étiquettes (10 × 15 cm)

1. Branche l'imprimante d'étiquettes en USB et installe son pilote Windows (pour la Y41BT :
   `LabelPrinter-Windows-Driver-Latest`, qui crée la file **« Y41BT Label »**). Une imprimante
   déclarée en Bluetooth sur Windows fonctionne de la même façon : elle apparaît comme une file.
2. Dans **Réglages → Impression des bordereaux**, choisis l'imprimante — par défaut
   « Automatique » préfère une imprimante d'étiquettes (Y41BT Label, Dymo, Brother QL, Zebra…)
   puis l'imprimante par défaut de Windows. L'option « Nom de l'article en filigrane discret sur
   chaque bordereau » est cochée d'origine.
3. Page **Bordereaux**, coche les bordereaux voulus puis clique sur **Imprimer (n)**.
   Chaque bordereau part sur une page de **100 × 150 mm**, un bordereau par page. L'appli repère
   automatiquement le **cadre de l'étiquette utile** dans le PDF, même quand la page A4 contient
   aussi une notice, la preuve de dépôt, la fiche destinataire ou les points de proximité : elle
   ne garde que ce cadre, le remet droit s'il est tourné (Chrono Relais / Chronopost), l'agrandit
   pour occuper la plus grande place possible sur l'étiquette **sans le déformer** et le centre.
   Formats constatés sur les bordereaux Vinted : Mondial Relay / InPost 100 × 150 mm (pleine
   page), Vinted Go, Colissimo 100 × 120 mm (centré) et Chrono Relais / Chronopost (pivoté).
   Si aucun cadre n'est détecté, l'appli se rabat sur le recadrage des marges blanches. Une page
   contenant plusieurs étiquettes produit une page 10 × 15 par étiquette. Le nom de l'article est
   ajouté en tout petit et en gris clair, **dans un espace vide** de l'étiquette (de préférence
   vers le bas, centré dans la zone libre) : il ne recouvre jamais un texte, un code-barres, un
   cadre ni une bande noire ; s'il ne reste aucune place libre, il n'est pas ajouté plutôt que
   de gêner l'impression.
4. Une fenêtre **Aperçu avant impression** s'ouvre avant tout envoi : vignettes de toutes les
   pages à gauche, grand aperçu de la page sélectionnée à droite (« Page n / N ») et nom de
   l'imprimante qui recevra le travail. Ce que tu vois est exactement ce qui sera imprimé
   (recadrage, rotation et filigrane compris). Clique sur **Imprimer** pour lancer l'impression,
   ou sur **Annuler** pour ne rien imprimer. Si aucune imprimante n'est détectée, le bouton
   Imprimer de l'aperçu est désactivé et un message te renvoie vers **Réglages → Impression des
   bordereaux**. La fenêtre d'aperçu s'adapte à l'écran et, en mode étroit, affiche les vignettes
   en bande horizontale au-dessus de l'aperçu ; les vignettes restent nettes en 125–200 %
   d'affichage.
5. Après confirmation, l'impression est envoyée au pilote Windows et un message (barre d'état +
   notification) confirme le nombre de bordereaux envoyés. L'étiquette est rendue en haute
   définition (600 dpi pour l'impression, 300 dpi pour l'aperçu) puis réduite proprement à la
   résolution du pilote, pour des codes-barres et des textes nets. Les bordereaux sans PDF
   lisible sont ignorés avec un message, également rappelé dans l'aperçu.

Le choix de l'imprimante et du filigrane est mémorisé par utilisateur (réglages Qt de
l'application) ; il ne dépend pas du dossier `data/`. À l'installation, `pip install -r
requirements.txt` installe aussi `pypdfium2` (rendu des PDF en images avant impression).

## Données

Tout est dans le dossier `data/` : une base **SQLite** (`vinted.db`), les PDF des bordereaux
(`pdfs/`), les photos d'articles mises en cache (`photos/`), les réglages (`settings.json`), les
mots de passe des boîtes (`mail/`), l'état de la synchro automatique (`auto_sync.json`), l'état
du suivi automatique (`auto_tracking.json`), le journal (`app.log`) et le verrou d'instance
unique (`app.lock`). Rien ne sort de ta machine, hormis les requêtes réseau indispensables :
vérification de version vers GitHub, pages publiques de suivi des transporteurs et téléchargement
des photos produits Vinted. Les coûts que tu saisis ne sont jamais écrasés par une nouvelle
synchronisation.

La base s'écrit **enregistrement par enregistrement** : modifier un bordereau n'écrit plus tout
le fichier, et une coupure ne peut pas corrompre l'ensemble des données.

Migration : au premier lancement après mise à jour, un ancien `labels.json` est importé
automatiquement ; une sauvegarde `labels.json.avant-sqlite-<date>` est créée et le JSON est
laissé intact. Pour revenir en arrière, il suffit de supprimer `data/vinted.db`.

L'emplacement de `data/` suit le programme : à côté de l'exécutable pour une version installée,
à côté du code en développement. Pour partager une même base entre plusieurs PC (ou entre une
version installée et le dossier du NAS), définis la variable d'environnement `VINTED_DATA` :

```
setx VINTED_DATA "\\TRUENAS\projet-documents\vinted-bordereaux\data"
```

Mises à jour et désinstallation ne touchent jamais à `data/` : seuls les fichiers du programme
sont remplacés ou supprimés.

Les mots de passe des boîtes ne sont plus stockés en clair : sur Windows ils sont **chiffrés
avec DPAPI** dans `data/mail/<compte>/secret`. Seul le compte Windows qui les a enregistrés,
sur cette machine, peut les relire ; un ancien fichier en clair est converti automatiquement au
démarrage. Conséquence pour un dossier `data/` partagé entre plusieurs PC : le mot de passe
chiffré sur un PC n'est pas lisible sur un autre — ressaisis-le sur chaque PC, ou définis
`VINTED_PLAIN_SECRETS=1` sur tous les PC pour revenir volontairement à un stockage en clair
(lisible par quiconque a accès au partage). Réserve l'accès au partage aux personnes de confiance.

## Travailler depuis deux PC (partage réseau)

Le projet peut vivre sur un partage SMB et être ouvert depuis plusieurs ordinateurs. Exemple :

```
\\192.168.1.56\projet-documents\vinted-bordereaux
```

- Sur chaque PC, ouvre ce dossier comme espace de travail (ou mappe-le sur un lecteur réseau).
- Chaque PC a besoin de Python, et une fois des dépendances : `pip install -r requirements.txt`.
- Lance l'appli en double-cliquant `Lancer Vinted.bat` depuis le partage.
- **Une seule instance à la fois** sur un même dossier de données : le verrou `data/app.lock`
  l'impose (relancer l'appli réaffiche la fenêtre déjà ouverte).
- Les données sont communes : bordereaux, ventes, coûts saisis et réglages de la boîte mail.
  Les mots de passe des boîtes étant chiffrés par PC (DPAPI), chaque PC doit ressaisir le sien
  (ou utiliser `VINTED_PLAIN_SECRETS=1` sur tous les PC pour un stockage en clair partagé).
- Évite de poser ce dossier dans un dossier synchronisé (OneDrive, Dropbox…), qui créerait des conflits.

## Limites connues

- Seuls les mails « Bordereau d'envoi Vinted », « Ton article s'est vendu ! » et « La transaction est finalisée » sont reconnus.
- Une vente annulée ou remboursée n'est pas détectée : retire-la avec la croix dans le tableau.
- Vente et bordereau sont associés par le titre de l'article, dans l'ordre chronologique ; quand
  un mail « La transaction est finalisée » existe, son montant départage les articles vendus
  plusieurs fois (le bordereau est relié en priorité à la vente du même prix).
- Suivi automatique : Colissimo, Chronopost et Colis Privé passent par le flux public de laposte.fr,
  Vinted Go par celui de vintedgo.com. **Mondial Relay, GLS, DPD, UPS et Relais Colis n'ont pas de
  suivi public intégré** : dans le bouton « Suivi », utilise **« Ouvrir + marquer envoyé »** (ouvre
  la page du transporteur et marque le colis envoyé en un clic) ; « Copier » copie le n° de suivi.
- Les photos d'articles sont chargées depuis les URLs Vinted (Internet nécessaire la première fois,
  puis cache local dans `data/photos/`).
