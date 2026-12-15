import numpy as np
import pandas as pd
import streamlit as st

from utils import Flotte, prix_ttc

st.title("Locations de vélos")
agence = st.selectbox("Agence", ["Lyon", "Nantes"])
remise = st.slider("Remise (%)", 0, 30, 10)

# %% Les données
locations = pd.DataFrame({
    "agence": ["Lyon", "Lyon", "Nantes", "Lyon", "Nantes", "Lyon"],
    "modele": ["ville", "vtt", "ville", "électrique", "vtt", "cargo"],
    "heures": [2, 5, 3, 4, 1, 6],
    "tarif_h": [4.0, 6.5, 4.0, 9.0, 6.5, 7.0],
})

# %% Les calculs
locations["prix_ht"] = locations["heures"] * locations["tarif_h"]
locations = locations[locations["agence"] == agence]
locations.loc[locations["heures"] >= 5, "prix_ht"] *= 0.9
durees = np.array(locations["heures"])
moyenne = float(np.mean(durees))

# %% La flotte de l'agence
flotte = Flotte(agence)
tickets = {}
for ligne in locations.itertuples():
    flotte.ajouter(ligne.modele)
    montant = prix_ttc(ligne.prix_ht, remise / 100)
    tickets[ligne.modele] = montant
    flotte.encaisser(montant)

# %% L'affichage
st.metric("Recette TTC", f"{flotte.recette:.2f} €")
st.write(f"Durée moyenne : {moyenne:.1f} h")
st.dataframe(locations)
st.bar_chart(locations, x="modele", y="prix_ht")
