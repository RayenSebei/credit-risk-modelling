# SNI – Système de Notation Interne : modèle de PD à 1 an

Projet de la matière **Introduction à la gestion des risques** — ESSAI, année universitaire 2026/2027
**Encadrante :** Chaima Dakhlaoui · **Auteur :** Rayen Sebei

Construction d'un système de notation interne pour une banque de détail à partir de la base `base_SNI.xlsx` :
variable cible de défaut, cohortes de PD à un an, régression logistique sur variables discrétisées (WoE),
grille de score et échelle de PD finale (7 classes).

> **Rapport complet :** [`reports/Rapport_SNI_PD.pdf`](reports/Rapport_SNI_PD.pdf) (version modifiable : `.docx`)
> **Analyse commentée et exécutée :** [`notebooks/01_scorecard_PD_SNI.ipynb`](notebooks/01_scorecard_PD_SNI.ipynb)

## Démarche

| Étape | Choix |
|---|---|
| Variable cible | `flag_defaut = 1` si `DPD 12M` > 90 jours |
| Fréquence | **Annuelle** : un seul arrêté par an (31/12/2018 à 2021) ; trois cohortes complètes 2018→19, 2019→20, 2020→21 |
| Population | Clients sains uniquement : les clients déjà flaggés sont retirés ; l'arrêté 2021 sert de cohorte d'application |
| Échantillon de modélisation | 3 343 observations, **30 défauts** (0,90 %) |
| Découpage | 70/30 **par client** (aucun client commun à l'apprentissage et au test) |
| Rééchantillonnage | SMOTE, sous-échantillonnage et BOTH comparés par validation croisée ; aucun gain significatif → non retenu |
| Sélection | Information Value, filtre de dépendance (Spearman), élimination descendante, 5 variables maximum |
| Modèle | Régression logistique sur WoE, coefficients rétrécis (pente de calibration) |
| Score | 600 points = odds 50:1 ; +20 points = odds ×2 |
| Échelle de PD | 7 classes géométriques, plancher 0,03 %, intervalles de Wilson |

## Résultats principaux

| Évaluation | Résultat |
|---|---|
| Découpage 70/30 exigé (9 défauts en test) | AUC test 0,58 — IC95 % [0,37 ; 0,79] |
| Validation croisée groupée 10 × 5 | AUC 0,72 · Gini 0,45 |
| 200 découpages 70/30 aléatoires | AUC moyen 0,73 |
| **Validation hors période** (apprentissage 2018-19, test 2020) | **AUC 0,76** [0,65 ; 0,86] · Gini 0,52 |
| Sans historique de paiement (M1) | Gini CV 0,37 · AUC hors période 0,73 |
| Calibration | pente hors-pli 0,68 → 0,84 après rétrécissement (Hosmer-Lemeshow p : 0,007 → 0,74) |
| Application 31/12/2021 | 2 098 clients notés, PD moyenne 0,77 %, ≈ 16 défauts attendus |

**Points d'attention** (détaillés dans le rapport) : le très faible nombre de défauts limite la précision de toutes les
estimations ; le classement des clients se maintient sur une cohorte future mais le **niveau** des PD dérive (PD prédite
0,59 % contre 1,19 % observé en 2020), d'où une recalibration annuelle recommandée.

## Organisation du dépôt

```
credit-risk-modelling/
├── src/sni_scorecard/      paquet Python : données et cohortes, variables, discrétisation WoE, modèle, métriques, validation
├── notebooks/              01_scorecard_PD_SNI.ipynb — analyse complète, commentée, exécutée
├── tests/                  tests unitaires sur données synthétiques
├── outputs/                SNI_PD_Scorecard_Results.xlsx (résultats agrégés), key_results.json
├── reports/                rapport (PDF / DOCX) et figures
├── data/                   à compléter avec base_SNI.xlsx (non versionné)
├── pyproject.toml · requirements.txt · .github/workflows/tests.yml
```

## Installation et exécution

```bash
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
cp /chemin/vers/base_SNI.xlsx data/                      # fichier fourni par le cours

pytest -q                                                # tests unitaires
jupyter nbconvert --to notebook --execute notebooks/01_scorecard_PD_SNI.ipynb --inplace
```

L'exécution complète du notebook prend quelques minutes. Les graines sont fixées (`SEED = 42`).
Le notebook régénère `outputs/SNI_PD_Scorecard_Results.xlsx`, `outputs/key_results.json` et les figures de `reports/figures/`.
Les notations par client sont écrites dans `outputs/private/` (ignoré par Git).

Utiliser le paquet directement :

```python
from sni_scorecard import load_raw, clean_raw, build_cohorts, engineer, PDScorecard

c = build_cohorts(clean_raw(load_raw("data/base_SNI.xlsx")))
mask = c.at_risk & c.target.notna()
model = PDScorecard(min_gap=0.15, max_vars=5, iv_max=5.0, shrink=0.68).fit(engineer(c)[mask], c.loc[mask, "target"].astype(int))
model.scorecard(base_score=600, base_odds=50, pdo=20)
```

## Choix de modélisation à connaître

- **Aucune fuite d'information** : imputation, bornes de classes, WoE, sélection et coefficients sont estimés sur l'apprentissage seul.
- **Validation hors période** en plus de la validation croisée : apprentissage 2018-2019, test 2020.
- **Historique de paiement** (`dpd_12m`, `dpd_prev`, `late_before`) : mesuré avant la fenêtre d'issue ; le modèle M1 sans ces variables est évalué en parallèle (`USE_ARREARS_VARS = False` dans le notebook).
- **Hypothèse** : `DPD 12M` = retard maximal sur les 12 mois précédant l'arrêté.

## Données et confidentialité

`base_SNI.xlsx` est fourni par le cours et n'est pas publié dans ce dépôt. Les exports par client sont ignorés par Git ;
seuls des résultats agrégés sont versionnés.

## Publier sur GitHub

```bash
cd credit-risk-modelling
git init && git add . && git commit -m "SNI : modèle de PD à 1 an (cohortes, scorecard, échelle de PD)"
git branch -M main
git remote add origin https://github.com/RayenSebei/credit-risk-modelling.git
git push -u origin main
```

Vérifier avant le `push` que `git status` ne liste ni `data/base_SNI.xlsx` ni `outputs/private/` (ils sont ignorés par `.gitignore`).
