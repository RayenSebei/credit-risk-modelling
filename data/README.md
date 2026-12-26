# Données source

## Fichier

Le fichier `base_SNI.xlsx` contient les données utilisées pour l’étude du risque de crédit et la construction d’une scorecard de probabilité de défaut à un an.

La feuille principale est **`base_sni`**. Dans la version de référence, elle contient 5 752 lignes d’observation et 29 colonnes. Une feuille complémentaire, `Projet`, contient des informations de contexte.

## Contenu

Chaque ligne décrit une observation d’un client à une date donnée. Les variables couvrent notamment :

- **Identification et période** : identifiant du tiers, code client et date d’observation.
- **Crédits et engagements** : encours, nombre et maturité des prêts, garanties, engagements et ratios associés.
- **Historique de paiement** : jours de retard sur 12 mois (`DPD 12M`) et indicateur d’interdiction de chèque.
- **Situation du client** : segment, profession, type de revenu, catégorie sociale et informations de relation bancaire.
- **Informations financières** : revenus, soldes et encours à la date d’observation.

Les observations sont annuelles, de 2018 à 2021.

## Utilisation dans le projet

Le pipeline lit la feuille `base_sni`. Le défaut est défini comme un retard strictement supérieur à 90 jours (`DPD 12M > 90`). Pour l’estimation de la PD à un an, les variables d’une observation servent à prédire le défaut constaté à l’observation annuelle suivante. La cohorte 2021 sert à l’application du modèle, car elle ne dispose pas d’une observation ultérieure dans le fichier.

## Confidentialité

Le classeur contient des identifiants et des informations financières au niveau client. Le conserver localement : il est exclu du contrôle de version par `.gitignore` et ne doit pas être téléversé sur GitHub ni partagé publiquement.

