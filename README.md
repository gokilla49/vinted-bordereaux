# Vinted : bordereaux + ventes & bénéfices

Application Windows **native** (PySide6) qui lit tes mails Vinted (ou des `.eml` que tu déposes) :

- **Bordereaux** : récupère le PDF joint, l'associe à l'article (avec sa photo), regroupe les bordereaux d'un même article et les fusionne en un PDF.
- **Suivi de colis** : le transporteur est déduit du n° de suivi (Colissimo, Chronopost, Mondial Relay, Vinted Go…) et son service public est interrogé — sans compte ni clé — pour savoir si le colis est parti. Un bordereau peut aussi être marqué **« envoyé » à la main** (bouton), et son n° de suivi corrigé. Dès que le colis est parti, la commande passe dans « En transit » / « Livré ».
  **La vérification tourne toute seule** : au démarrage de l'appli puis à l'intervalle choisi (60 min par défaut), sans navigateur ouvert ; la liste se met à jour et annonce les colis détectés comme partis (barre d'état et notification). Réglable dans **Réglages → Suivi automatique des colis** (ou `data/settings.json` : `"tracking": {"auto": true, "interval_min": 60}`). Le bouton « Vérifier les suivis » force un passage.
- **Ventes & bénéfices** : lit les mails « Ton article s'est vendu ! » (prix, date, photo). Tu saisis tes coûts (achat, livraison, autres) et l'appli calcule bénéfices, marge, graphiques et statistiques (rythme, meilleur jour, délais…). Seules les ventes **confirmées** (« La transaction est finalisée ») entrent dans le chiffre d'affaires. Export CSV (compatible Excel FR).
- **Boîte mail** : la connexion se configure directement dans l'appli (bouton « Réglages »), avec un test de connexion et la liste de tes dossiers. Aucun redémarrage nécessaire : les réglages s'appliquent immédiatement.

Elle ne se connecte jamais à Vinted : uniquement à ta boîte mail, en lecture seule, et aux pages publiques de suivi des transporteurs.

## Installer l'application (Windows 10 22H2 / 11)

1. Double-clique sur **`BordereauxVentes-Setup-3.2.exe`**.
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
`Échap` effacer la recherche · `Ctrl+Q` quitter pour de bon.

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

Variables d'environnement utiles : `VINTED_DATA=<dossier>` (emplacement des données),
`VINTED_THEME=dark|light` (force le thème), `VINTED_SMOKE_SECONDS=8` (ferme la fenêtre au bout
de N secondes, pour les tests), `VINTED_NO_TRAY=1` (désactive l'icône de notification).

## Reconstruire l'exécutable et l'installeur

```powershell
powershell -NoProfile -File packaging\build.ps1
```

- `dist\BordereauxVentes\BordereauxVentes.exe` : le programme (mode « dossier », démarrage rapide).
- `packaging\Output\BordereauxVentes-Setup-3.2.exe` : l'installeur à distribuer.

Prérequis sur la machine de compilation : `pip install -r requirements.txt` (inclut PyInstaller)
et Inno Setup 7. Le script utilise automatiquement `.venv\Scripts\python.exe` s'il existe.

## Connecter une ou plusieurs boîtes mail

1. Clique sur **Réglages** dans l'en-tête.
2. Choisis ton fournisseur (Infomaniak par défaut), saisis ton adresse complète et ton mot de passe.
   Pour Infomaniak, génère un **mot de passe d'application** dans le Manager (Service Mail).
   Guide : https://www.infomaniak.com/fr/support/faq/2427/synchroniser-ses-mails-sur-tous-ses-appareils
3. Clique sur **Tester la connexion** : l'appli vérifie le serveur et te propose la liste de tes dossiers.
4. Choisis le dossier (INBOX par défaut), puis **Enregistrer**.
5. Recommence pour chaque compte Vinted : **plusieurs boîtes coexistent** dans la même liste.
   Un champ « Nom de la boîte » (Vinted A, Vinted B…) aide à les distinguer ; une boîte peut être
   désactivée sans être supprimée ; un filtre apparaît sur la page Bordereaux dès qu'il y en a plusieurs.
6. Clique sur **Synchroniser les boîtes mail** : toutes les boîtes actives sont lues, les
   bordereaux arrivent ensemble. Une boîte en erreur (mot de passe expiré) n'empêche pas les autres.
   Sur la page Ventes, le sélecteur « Historique » permet de choisir combien de jours relire.

Chaque mot de passe est stocké séparément dans `data/mail/<compte>/secret` (jamais dans la base
de données, jamais affiché). Les réglages historiques de `data/settings.json` deviennent
automatiquement la première boîte.

Pour Gmail, il faut activer l'IMAP et utiliser un **mot de passe d'application** (validation en deux étapes).
Microsoft (Outlook/Hotmail) bloque souvent les mots de passe simples : la connexion peut échouer.

## Redémarrer l'appli depuis l'interface

Le bouton **Réglages → Maintenance → Redémarrer l'application** relance proprement l'application
(utile après une mise à jour du code ou si elle ne répond plus). Le journal du nouveau processus
est écrit dans `data/app.log`. Si le redémarrage échoue, relance `python app.py` dans le dossier.

Sans IMAP, tu peux glisser des fichiers `.eml` dans la fenêtre ou utiliser **Ajouter des .eml**.

## Données

Tout est dans le dossier `data/` : une base **SQLite** (`vinted.db`), les PDF des bordereaux
(`pdfs/`), les photos d'articles mises en cache (`photos/`), les réglages (`settings.json`), les
mots de passe des boîtes (`mail/`), le journal (`app.log`) et le verrou d'instance unique
(`app.lock`). Rien ne sort de ta machine. Les coûts que tu saisis ne sont jamais écrasés par une
nouvelle synchronisation.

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

Les mots de passe des boîtes (et l'ancien réglage éventuel de `settings.json`) sont enregistrés
**en clair** dans `data/mail/<compte>/secret`. Si le dossier est posé sur un partage réseau,
**ces fichiers deviennent lisibles par qui a accès au partage**. Réserve l'accès aux personnes
de confiance, ou déplace la configuration hors du partage.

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
- Évite de poser ce dossier dans un dossier synchronisé (OneDrive, Dropbox…), qui créerait des conflits.

## Limites connues

- Seuls les mails « Bordereau d'envoi Vinted », « Ton article s'est vendu ! » et « La transaction est finalisée » sont reconnus.
- Une vente annulée ou remboursée n'est pas détectée : retire-la avec la croix dans le tableau.
- Vente et bordereau sont associés par le titre de l'article, dans l'ordre chronologique.
- Suivi automatique : Colissimo et Chronopost passent par le flux public de laposte.fr, Vinted Go par
  celui de vintedgo.com. **Mondial Relay n'expose aucun suivi public sans compte** : pour ses colis,
  utilise le bouton « Suivi » → « Page du transporteur » puis « Marquer envoyé ».
- Les photos d'articles sont chargées depuis les URLs Vinted (Internet nécessaire la première fois,
  puis cache local dans `data/photos/`).
