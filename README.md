# PokéResell Bot V3

V3 est conçue pour être utilisable rapidement tout en évitant les scrapers qui contournent les protections des plateformes.

## Ce qui est inclus

- Parsing d'une requête Pokémon
- extraction nom / numéro / langue / grading / état
- recherche eBay Browse API
- connecteur générique pour APIs autorisées
- score de correspondance
- calcul coût / bénéfice / ROI
- filtre budget
- dédoublonnage SQLite
- alertes Telegram / Discord
- interface Streamlit

## Installation

```bash
pip install -r requirements.txt
streamlit run app.py
```

Puis renseigner les variables de `.env.example`.

## Requête exemple

`Pikachu 199/165 151 FR PSA 10`

Le moteur essaie de distinguer le nom, le numéro, la langue, le grading et l'état.

## Limite importante

Pour être réellement exhaustif sur toutes les cartes, il faut brancher une base structurée des cartes (sets, numéros, langues, raretés, variantes) et un ou plusieurs fournisseurs de prix/annonces autorisés. Le code est prévu pour recevoir ces connecteurs.

eBay Browse API prend en charge les recherches par mot-clé, catégorie, GTIN, produit et image, et fournit des détails d'annonce via getItem.
