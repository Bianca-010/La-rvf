"""Outils de la boutique de location de vélos (exemple inventé)."""

TVA = 0.20


def prix_ttc(prix_ht, remise=0.0):
    """Prix payé par le client : la remise d'abord, la TVA ensuite."""
    net = prix_ht * (1 - remise)
    return round(net * (1 + TVA), 2)


class Flotte:
    """Les vélos loués par une agence, et ce qu'ils ont rapporté."""

    def __init__(self, agence):
        self.agence = agence
        self.velos = []
        self.recette = 0.0

    def ajouter(self, modele):
        self.velos.append(modele)

    def encaisser(self, montant):
        self.recette = round(self.recette + montant, 2)
        return self.recette
