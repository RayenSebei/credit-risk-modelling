# Système de notation interne — estimation de la PD à un an

Projet académique de modélisation du risque de crédit réalisé à l’ESSAI dans le cadre du cours *Introduction à la gestion des risques* (2026–2027).

**Auteur :** Rayen Sebei · **Encadrante :** Chaima Dakhlaoui

Ce projet construit une scorecard de probabilité de défaut (PD) à un an pour une population de banque de détail. Il couvre la préparation des cohortes, la sélection et la discrétisation des variables, l’estimation d’une régression logistique en WoE, la conversion en score et l’évaluation de la calibration et de la stabilité.

> **Livrables :** [rapport PDF](reports/Rapport_SNI_PD.pdf) · [rapport DOCX](reports/Rapport_SNI_PD.docx) · [notebook d’analyse](notebooks/01_scorecard_PD_SNI.ipynb) · [résultats agrégés](outputs/SNI_PD_Scorecard_Results.xlsx)

## Résultats en bref

| Indicateur | Résultat |
|---|---:|
| Échantillon de développement | 3 343 observations |
| Défauts observés | 30 (0,90 %) |
| AUC — validation croisée groupée | 0,72 |
| AUC — test aléatoire 70/30 | 0,58 (IC à 95 % : 0,37–0,79 ; 9 défauts dans le test) |
| AUC — validation hors période 2020 | 0,76 (IC à 95 % : 0,65–0,86 ; 18 défauts) |
| Application à la cohorte 2021 | 2 098 clients ; PD moyenne estimée : 0,77 % |

Les résultats sont sensibles au faible nombre de défauts. L’AUC du test aléatoire est incertaine et ne montre pas de pouvoir discriminant statistiquement significatif. En validation hors période, le classement est meilleur, mais le niveau de risque reste à surveiller : la PD moyenne estimée est de 0,59 % contre 1,19 % de défauts observés. Ces résultats décrivent un travail académique et ne constituent pas une validation pour un usage décisionnel.

## Analyse visuelle

### Cohortes et constitution de l’échantillon

![Taux de défaut par cohorte annuelle et entonnoir de constitution de la population](reports/figures/03_cohortes_entonnoir.png)

### Discrimination — séparation apprentissage/test

![Courbes ROC et KS sur les échantillons d’apprentissage et de test](reports/figures/08_roc_ks.png)

Le test contient seulement neuf défauts : son AUC de 0,58 doit donc être interprétée avec prudence.

### Calibration hors pli

![Calibration avant et après rétrécissement des coefficients](reports/figures/10_calibration.png)

### Échelle de PD et répartition des classes

![Échelle de PD et effectifs par classe de risque](reports/figures/12_echelle_pd.png)

## Méthodologie

- **Cible :** défaut si `DPD 12M` est strictement supérieur à 90 jours.
- **Temporalité :** observations annuelles du 31 décembre 2018 à 2021 ; la cohorte 2021 est réservée à l’application.
- **Population :** clients à risque à la date d’observation, avec une issue à un an disponible pour le développement.
- **Prévention des fuites :** séparation par client ; les étapes d’apprentissage des transformations et du modèle sont réalisées sur les données d’apprentissage.
- **Modèle :** régression logistique sur variables discrétisées et transformées en Weight of Evidence (WoE), avec sélection limitée à cinq variables et rétrécissement des coefficients.
- **Validation :** test 70/30 groupé par client, validation croisée, tests répétés de découpage et validation hors période.
- **Score :** 600 points à des odds de 50:1 ; 20 points doublent les odds.
- **Échelle de risque :** sept classes de PD, avec intervalles de confiance et contrôles de stabilité.

Les variables d’historique de paiement sont évaluées dans le modèle principal ; une variante sans cet historique est également analysée dans le notebook et le rapport.

## Structure du dépôt

```text
src/sni_scorecard/       préparation des données, cohortes, WoE, modèle et diagnostics
notebooks/               analyse exploratoire, modélisation et validation
tests/                   tests unitaires sur données synthétiques
outputs/                 résultats agrégés et indicateurs de synthèse
reports/                 rapport PDF/DOCX et graphiques
scripts/                 génération du rapport
data/                    emplacement local des données source (non versionnées)
```

## Installation et exécution

Python 3.10 ou plus récent est requis.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Déposer le fichier `base_SNI.xlsx` fourni pour le cours dans `data/`. Ce fichier n’est pas inclus dans le dépôt. Puis lancer les tests :

```powershell
python -m pytest -q
```

Pour réexécuter l’analyse complète avec les données source :

```powershell
jupyter nbconvert --to notebook --execute notebooks/01_scorecard_PD_SNI.ipynb --inplace
```

Le notebook utilise une graine fixe (`SEED = 42`) et régénère les résultats et figures. Le script `scripts/build_report.py` reconstruit le rapport ; la génération PDF nécessite LibreOffice.

## Données et limites

La base source contient des informations de clients et n’est pas publiée. Elle est exclue du contrôle de version ; les exports individuels sont également ignorés. Ne pas ajouter de données personnelles ou de résultats identifiants au dépôt.

Le nombre de défauts est faible, ce qui élargit l’incertitude des métriques et limite les conclusions sur la performance. Une dérive de calibration apparaît entre développement et validation hors période. Toute utilisation opérationnelle nécessiterait notamment une validation indépendante, une recalibration adaptée, une gouvernance du modèle et un suivi régulier.
