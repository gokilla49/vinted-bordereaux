#!/usr/bin/env python3
"""Bordereaux & Ventes — point d'entrée de l'application native (PySide6).

Lit les mails Vinted de ta boîte (IMAP, lecture seule) ou des .eml déposés :
- mails « Bordereau d'envoi Vinted »  -> PDF + article, regroupement et fusion
- mails « Ton article s'est vendu ! » -> prix, date, photo ; tu saisis tes coûts, l'appli
  calcule bénéfices et statistiques
- mails « La transaction est finalisée » -> confirment la vente : seule une vente confirmée
  entre dans le chiffre d'affaires ; sans confirmation après 14 jours, elle est annulée
- suivi de colis : transporteur déduit du n° (Colissimo, Chronopost, Mondial Relay,
  Vinted Go…), vérification automatique en fond ou marquage manuel « envoyé ».

Tout reste en local dans `data/` ; aucune connexion à Vinted, aucun serveur HTTP.
Usage : python app.py
"""
import argparse
import sys

from vinted import APP_VERSION


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bordereaux & Ventes")
    parser.add_argument("--version", action="version", version=f"%(prog)s {APP_VERSION}")
    parser.parse_args(argv)
    from vinted.ui.main_window import run as run_native
    return run_native()


if __name__ == "__main__":
    sys.exit(main())
