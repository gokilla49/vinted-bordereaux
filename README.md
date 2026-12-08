# Vinted : bordereaux + ventes & bénéfices

Web app locale qui lit tes mails Vinted (ou des .eml que tu déposes) :

- **Bordereaux** : récupère le PDF joint, l'associe à l'article (avec la photo), regroupe les bordereaux d'un même article et les fusionne en un PDF.
- **Suivi de colis** : le transporteur est déduit du n° de suivi (Colissimo, Chronopost, Mondial Relay, Vinted Go…) et son service public est interrogé — sans compte ni clé — pour savoir si le colis est parti. Un bordereau peut aussi être marqué **« envoyé » à la main** (bouton), et son n° de suivi corrigé. Dès que le colis est parti, la commande passe dans « Envoyés ».
  **La vérification tourne toute seule** : au démarrage de l'appli puis toutes les heures, sans navigateur ouvert ; la page Bordereaux se met à jour et annonce les colis détectés comme partis. Le bouton « Vérifier les suivis » force un passage. Réglage facultatif dans `data/settings.json` : `"tracking": {"auto": true, "interval_min": 60}` (pour arrêter : `"auto": false`).
- **Ventes & bénéfices** : lit les mails « Ton article s'est vendu ! » (prix, date, photo). Tu saisis tes coûts (achat, livraison, autres) et l'appli calcule bénéfices, marge, graphiques et stats (rythme, meilleur jour, délais…). Export CSV (compatible Excel FR).
- **Boîte mail** : la connexion se configure directement dans l'appli (bouton « Réglages »), avec un test de connexion et la liste de tes dossiers. Aucun redémarrage nécessaire : les réglages s'appliquent immédiatement.

Elle ne se connecte jamais à Vinted : uniquement à ta boîte mail, en lecture seule.

## Lancer

Dans le dossier, deux commandes, l'une après l'autre :

```
pip install -r requirements.txt
python app.py
```

Puis ouvre http://127.0.0.1:5173

Sur Windows, tu peux aussi **double-cliquer sur `Lancer Vinted.bat`** : il trouve Python tout seul
et démarre l'appli. Il fonctionne aussi quand le dossier est sur un partage réseau
(chemin `\\NAS\...`) : il transmet le chemin complet du script à Python.
Port différent : `python app.py --port 8080`.

## Connecter la boîte mail

1. Clique sur **Réglages** dans l'en-tête.
2. Choisis ton fournisseur (Infomaniak par défaut), saisis ton adresse complète et ton mot de passe.
   Pour Infomaniak, génère un **mot de passe d'application** dans le Manager (Service Mail).
   Guide : https://www.infomaniak.com/fr/support/faq/2427/synchroniser-ses-mails-sur-tous-ses-appareils
3. Clique sur **Tester la connexion** : l'appli vérifie le serveur et te propose la liste de tes dossiers.
4. Choisis le dossier (INBOX par défaut), puis **Enregistrer**.
5. Clique sur **Synchroniser**.

Les réglages sont stockés dans `data/settings.json` (adresse, mot de passe, serveur, dossier).
Ils prennent le pas sur le fichier `.env`, qui reste facultatif.

Pour Gmail, il faut activer l'IMAP et utiliser un **mot de passe d'application** (validation en deux étapes).
Microsoft (Outlook/Hotmail) bloque souvent les mots de passe simples : la connexion peut échouer.

## Redémarrer l'appli depuis l'interface

Le bouton **Réglages → Maintenance → Redémarrer l'application** relance le serveur
(utile après une mise à jour du code ou s'il ne répond plus). La page attend le retour du serveur
et se recharge ; le journal du nouveau processus est écrit dans `data/app.log`.
Si le redémarrage échoue, relance `python app.py` dans le dossier.

Sans IMAP, tu peux glisser des fichiers `.eml` dans les pages.

## Données

Tout est dans le dossier `data/` (JSON + PDF), rien ne sort de ta machine. Les coûts que tu saisis ne sont jamais écrasés par une nouvelle synchronisation.

Le mot de passe est enregistré **en clair** dans `data/settings.json` : l'appli n'écoute que sur
`127.0.0.1`, mais si le dossier est posé sur un partage réseau, **le fichier devient lisible par
qui a accès au partage**. Réserve l'accès aux personnes de confiance, ou déplace la config hors du partage.

## Travailler depuis deux PC (partage réseau)

Le projet peut vivre sur un partage SMB et être ouvert depuis plusieurs ordinateurs. Exemple :

```
\\192.168.1.56\projet-documents\vinted-bordereaux
```

- Sur chaque PC, ouvre ce dossier comme espace de travail (ou mappe-le sur un lecteur réseau).
- Chaque PC a besoin de Python, et une fois des dépendances : `pip install -r requirements.txt`.
- Lance l'appli en double-cliquant `Lancer Vinted.bat` depuis le partage, puis ouvre http://127.0.0.1:5173.
- **Une seule instance à la fois** sur les données : `data/labels.json` est réécrit en entier à chaque
  modification, deux instances simultanées (deux PC) peuvent s'écraser mutuellement.
- Les données sont communes : bordereaux, ventes, coûts saisis et réglages de la boîte mail.
- Évite de poser ce dossier dans un dossier synchronisé (OneDrive, Dropbox…), qui créerait des conflits.

## Limites connues

- Seuls les mails « Bordereau d'envoi Vinted » et « Ton article s'est vendu ! » sont reconnus.
- Une vente annulée ou remboursée n'est pas détectée : retire-la avec la croix dans le tableau.
- Vente et bordereau sont associés par le titre de l'article, dans l'ordre chronologique.
- Suivi automatique : Colissimo et Chronopost passent par le flux public de laposte.fr, Vinted Go par
  celui de vintedgo.com. **Mondial Relay n'expose aucun suivi public sans compte** : pour ses colis,
  utilise le bouton « Suivi » → « Page du transporteur » puis « Marquer envoyé ».

