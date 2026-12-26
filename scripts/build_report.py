"""Génère le rapport (DOCX puis PDF) à partir des résultats exportés par le notebook.

Usage : python scripts/build_report.py
Entrées : outputs/key_results.json, outputs/SNI_PD_Scorecard_Results.xlsx, reports/figures/*.png
Sorties : reports/Rapport_SNI_PD.docx et reports/Rapport_SNI_PD.pdf (conversion LibreOffice si disponible)
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
OUT, FIG, REP = ROOT / "outputs", ROOT / "reports" / "figures", ROOT / "reports"
KR = json.load(open(OUT / "key_results.json", encoding="utf-8"))
XL = pd.ExcelFile(OUT / "SNI_PD_Scorecard_Results.xlsx")
sheet = lambda n: XL.parse(n)

NAVY, GREY, BLUE = RGBColor(0x1F, 0x3A, 0x5F), RGBColor(0x5C, 0x67, 0x70), RGBColor(0x2E, 0x6D, 0xA4)
NB = "\u00a0"


# ------------------------------------------------------------------------------------------------
# Formatting helpers
# ------------------------------------------------------------------------------------------------
def fr(x, d=2, pct=False, sign=False):
    """French number format : decimal comma, non-breaking thousands separator."""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "–"
    if pct:
        x = x * 100
    s = f"{x:+,.{d}f}" if sign else f"{x:,.{d}f}"
    s = s.replace(",", NB).replace(".", ",")
    return s + (f"{NB}%" if pct else "")


def pv(p):
    return "< 0,001" if p < 0.001 else fr(p, 3)


# ------------------------------------------------------------------------------------------------
# Document set-up (styles and footer come from the existing report file)
# ------------------------------------------------------------------------------------------------
doc = Document(REP / "Rapport_SNI_PD.docx")
body = doc.element.body
for el in list(body):
    if el.tag != qn("w:sectPr"):
        body.remove(el)
STY = {s.style_id: s for s in doc.styles}
H1, H2 = STY["Heading1"], STY["Heading2"]
counter = {"fig": 0, "tab": 0}


def _runs(p, text, size=None, color=None, bold=None, italic=None):
    for part in re.split(r"(\*\*.+?\*\*|\^\^.+?\^\^)", text):
        if not part:
            continue
        b, i = bold, italic
        if part.startswith("**"):
            part, b = part[2:-2], True
        elif part.startswith("^^"):
            part, i = part[2:-2], True
        r = p.add_run(part)
        if size: r.font.size = Pt(size)
        if color is not None: r.font.color.rgb = color
        if b: r.bold = True
        if i: r.italic = True


def P(text, align="j", size=None, color=None, bold=None, italic=None, after=None, before=None, keep=False):
    p = doc.add_paragraph()
    p.alignment = {"j": WD_ALIGN_PARAGRAPH.JUSTIFY, "c": WD_ALIGN_PARAGRAPH.CENTER, "l": WD_ALIGN_PARAGRAPH.LEFT}[align]
    _runs(p, text, size, color, bold, italic)
    p.paragraph_format.space_after = Pt(6 if after is None else after)
    if before is not None: p.paragraph_format.space_before = Pt(before)
    if keep: p.paragraph_format.keep_with_next = True
    return p


def H(text, level=1):
    p = doc.add_paragraph(style=H1 if level == 1 else H2)
    p.add_run(text)
    p.paragraph_format.keep_with_next = True
    return p


def B(items, size=None):
    for t in items:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(0.9), Cm(-0.45)
        p.paragraph_format.space_after = Pt(3)
        _runs(p, "•" + NB + NB + t, size)


def N(items):
    for k, t in enumerate(items, 1):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(0.9), Cm(-0.6)
        p.paragraph_format.space_after = Pt(3)
        _runs(p, f"{k}.{NB}{NB}" + t)


def caption(text, kind):
    counter[kind] += 1
    label = "Figure" if kind == "fig" else "Tableau"
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(f"{label} {counter[kind]} – {text}")
    r.italic, r.font.size, r.font.color.rgb = True, Pt(9), GREY
    return p


def fig(name, text, width=15.5):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(6)
    p.add_run().add_picture(str(FIG / name), width=Cm(width))
    caption(text, "fig")


def _shade(cell, hex_):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), hex_)
    tcPr.append(shd)


def _borders(tbl):
    tblPr = tbl._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4"); e.set(qn("w:space"), "0"); e.set(qn("w:color"), "BFC5CC")
        b.append(e)
    tblPr.append(b)


def T(title, header, rows, widths, align=None, size=8.5, bold_rows=(), shade_rows=()):
    """Table with caption above, navy header row, repeated header, rows that do not split across pages."""
    cp = caption(title, "tab")
    cp.paragraph_format.keep_with_next = True
    cp.paragraph_format.space_before = Pt(6)
    tbl = doc.add_table(rows=1 + len(rows), cols=len(header))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _borders(tbl)
    align = align or ["l"] + ["r"] * (len(header) - 1)
    for j, h in enumerate(header):
        c = tbl.rows[0].cells[j]
        _shade(c, "1F3A5F")
        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = c.paragraphs[0].add_run(h); r.bold, r.font.size, r.font.color.rgb = True, Pt(size), RGBColor(255, 255, 255)
    trPr = tbl.rows[0]._tr.get_or_add_trPr(); th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); trPr.append(th)
    for i, row in enumerate(rows, 1):
        tr = tbl.rows[i]
        trPr = tr._tr.get_or_add_trPr(); cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); trPr.append(cs)
        for j, v in enumerate(row):
            c = tbl.rows[i].cells[j]
            if (i - 1) in shade_rows: _shade(c, "EAF1F8")
            pa = c.paragraphs[0]
            pa.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT, "r": WD_ALIGN_PARAGRAPH.RIGHT, "c": WD_ALIGN_PARAGRAPH.CENTER}[align[j]]
            pa.paragraph_format.space_after = Pt(0)
            r = pa.add_run(str(v)); r.font.size = Pt(size)
            if (i - 1) in bold_rows: r.bold = True
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tbl._tbl.tblPr.append(lay)
    for j, w in enumerate(widths):
        tbl.columns[j].width = Cm(w)
    for row in tbl.rows:
        for j, w in enumerate(widths):
            row.cells[j].width = Cm(w)
        for c in row.cells:
            for pa in c.paragraphs:
                pa.paragraph_format.space_before = Pt(1); pa.paragraph_format.space_after = Pt(1)
    sp = doc.add_paragraph(); sp.paragraph_format.space_after = Pt(4)
    return tbl


def pagebreak():
    doc.add_page_break()


def short(s, n=58):
    s = str(s)
    return s if len(s) <= n else s[: n - 1].rstrip(" ,(") + "…"


# ------------------------------------------------------------------------------------------------
# Numbers used in the text
# ------------------------------------------------------------------------------------------------
o = KR["oot"]
au = KR["auc_tests"]
conf = KR["confusion"]
jf = pd.DataFrame(KR["jeffreys"]).set_index("grade")
bg = pd.DataFrame(KR["business_grades"]).set_index("grade")
st = pd.DataFrame(KR["stability_tests"])
m1 = KR["m1"]
g67_cl, g67_def = bg.loc[["G6", "G7"], "% clients"].sum(), bg.loc[["G6", "G7"], "% défauts"].sum()
g13_cl, g13_def = bg.loc[["G1", "G2", "G3"], "% clients"].sum(), bg.loc[["G1", "G2", "G3"], "% défauts"].sum()
app = pd.read_json  # placeholder to keep linters quiet

# ================================================================================================
# COVER
# ================================================================================================
P("", after=30)
P("ÉCOLE SUPÉRIEURE DE LA STATISTIQUE ET DE L'ANALYSE DE L'INFORMATION", "c", 12, NAVY, True, after=2)
P("ESSAI · Année universitaire 2026/2027", "c", 11, GREY, after=60)
P("RAPPORT DE PROJET", "c", 13, GREY, True, after=10)
P("Système de Notation Interne (SNI)", "c", 22, NAVY, True, after=10)
P("Modélisation de la probabilité de défaut à un an : cohortes, régression logistique, grille de score et échelle de PD", "c", 13, after=60)
P("Matière : Introduction à la gestion des risques", "c", 12, bold=True, after=4)
P("Encadrante : Chaima Dakhlaoui", "c", 12, bold=True, after=4)
P("Réalisé par : Rayen Sebei", "c", 12, bold=True, after=30)
P("Décembre 2026", "c", 11, GREY, after=60)
P("Code, notebook et résultats : dépôt GitHub « credit-risk-modelling »", "c", 10, GREY)
pagebreak()

# ================================================================================================
# TABLE OF CONTENTS + SYNTHESIS
# ================================================================================================
H("Sommaire")
for t in ["Synthèse", "1. Introduction et objectifs", "2. Données et contrôle qualité", "3. Variable cible, cohortes et fréquence de travail",
          "4. Méthodologie", "5. Résultats", "6. Interprétation métier", "7. Limites et recommandations", "8. Conclusion",
          "Annexe A. Définitions et formules des indicateurs", "Annexe B. Organisation du dépôt et reproduction"]:
    P(t, "l", 11, after=3)
P("", after=6)
H("Synthèse")
P("Ce rapport présente la construction d'un système de notation interne pour une banque de détail, à partir de la base base_SNI.xlsx "
  "(clients observés à quatre arrêtés annuels, 2018 à 2021). L'objectif est d'estimer la probabilité de défaut à un an (PD) des clients sains, "
  "de la traduire en score puis en classes de risque, et d'en évaluer la qualité sur les trois axes du cours : pouvoir discriminant, "
  "pouvoir prédictif et stabilité.")
P(f"La variable cible suit la consigne de l'enseignante (défaut si plus de 90 jours de retard). La fréquence de travail est annuelle, seule compatible "
  f"avec un fichier à un arrêté par an. Les clients déjà en défaut sont retirés : l'échantillon de modélisation compte {fr(KR['n_model'],0)} observations et "
  f"{KR['defaults']} défauts (taux de {fr(KR['dr_pct'])}{NB}%).")
P(f"Le modèle final est une régression logistique sur variables discrétisées (WoE) à cinq variables : retard de paiement, segmentation commerciale, "
  f"variation de l'encours, encours et rapport encours/engagement. Sa discrimination, estimée de façon prudente, est de AUC ≈ {fr(KR['cv_auc'])} "
  f"(Gini ≈ {fr(KR['cv_gini'])}) en validation croisée groupée et de AUC {fr(o['m2_auc'])} [{fr(o['m2_lo'])} ; {fr(o['m2_hi'])}] en validation hors période "
  f"(apprentissage 2018-2019, test 2020). Ces deux valeurs sont significativement supérieures au hasard (test de Mann-Whitney, p < 0,001).")
P("Le travail met en évidence quatre résultats importants : (i) le découpage 70/30 exigé donne un AUC test peu fiable "
  f"({fr(KR['auc_test'])}, intervalle {fr(KR['auc_test_lo'])}–{fr(KR['auc_test_hi'])}, non significatif au test de Mann-Whitney, p = {fr(au['Découpage 70/30 : test (exigé)']['p'])}) "
  f"parce qu'il ne contient que {KR['def_test']} défauts ; (ii) le classement des clients se maintient sur une cohorte future, mais le niveau des PD dérive "
  f"(PD moyenne prédite {fr(o['pd_pred'],2,pct=True)} contre {fr(o['dr_obs'],2,pct=True)} observé en 2020) ; (iii) l'échelle de sept classes concentre le risque : les classes G6 et G7 "
  f"regroupent {fr(g67_cl/100,1,pct=True)} des clients et {fr(g67_def/100,0,pct=True)} des défauts, et le test de Jeffreys ne détecte aucune sous-estimation de PD en validation hors-pli ; "
  "(iv) le faible nombre de défauts limite la précision de toutes les estimations, ce qui est explicitement quantifié.")
pagebreak()

# ================================================================================================
# 1. INTRODUCTION
# ================================================================================================
H("1. Introduction et objectifs")
H("1.1 Contexte", 2)
P("Pour une banque, la probabilité de défaut à un an est la composante centrale de la mesure du risque de crédit : elle alimente la notation interne "
  "des contreparties, le calcul des pertes attendues (ECL = PD × LGD × EAD, provisionnement IFRS 9) et le pilotage des limites. Un système de notation interne "
  "associe à chaque client un score puis une classe de risque à laquelle correspond une PD, selon une échelle commune (master scale).")
H("1.2 Problématique et consignes", 2)
P("Il s'agit de construire, à partir de données signalétiques et comportementales de clients d'une banque, un système de notation interne fondé sur une "
  "régression logistique. Les consignes sont les suivantes :")
B(["construire la variable cible : **flag_défaut = 1** si le nombre de jours de retard (days past due) dépasse 90, 0 sinon ;",
   "définir les **cohortes de PD à un an** et choisir la fréquence de travail (mensuelle, semestrielle ou annuelle) ;",
   "**retirer de la base les clients déjà flaggés** en défaut et ne travailler que sur les clients qui ne l'ont pas encore été ;",
   "suivre les étapes de la feuille Projet : contrôle qualité, imputation, discrétisation, découpage apprentissage/test, rééchantillonnage, information value, "
   "étude de la dépendance, régression logistique, évaluation (GINI, AUC), grille de score, interprétation des coefficients et échelle de PD finale."])
H("1.3 Démarche et organisation du rapport", 2)
P("Le travail est réalisé en Python (notebook documenté et paquet testé). Trois principes guident la méthode : éviter toute fuite d'information (toutes les "
  "transformations sont estimées sur l'apprentissage seul), séparer les clients entre apprentissage et test (un client est observé plusieurs années) et expliciter "
  "l'incertitude, car le nombre de défauts est très faible. Le rapport suit la démarche du support de cours (pages 38 à 57) :", after=4)
T("Correspondance entre la démarche du cours et le rapport",
  ["Étape du cours", "Contenu", "Sections"],
  [["Traitement des données", "Contrôle qualité, valeurs manquantes et aberrantes, analyses descriptive, univariée et bivariée, création et regroupement de variables, discrétisation", "2, 3.5, 4.1, 4.4"],
   ["Sélection des variables", "Jugement d'expert, information value, dépendance (Spearman, V de Cramér, VIF), sélections backward, forward et stepwise", "4.5, 5.1"],
   ["Modélisation", "Découpage apprentissage/test, rééchantillonnage, régression logistique, grille de score", "4.2, 4.3, 4.6, 4.7, 5.1"],
   ["Performance du modèle", "AUC et Gini avec test de significativité, KS, matrice de confusion", "5.2, 5.3, 5.4"],
   ["Échelle de PD", "Classes de risque à taux de défaut croissant, intervalles de Wilson", "4.8, 5.6"],
   ["Validation : pouvoir prédictif", "Calibration, test de Hosmer-Lemeshow, test de Jeffreys", "5.5, 5.6"],
   ["Validation : stabilité", "PSI, test du Khi-deux, test de Kolmogorov-Smirnov", "5.9"]],
  [4.4, 9.4, 2.2], ["l", "l", "c"], size=8.5)

# ================================================================================================
# 2. DATA
# ================================================================================================
H("2. Données et contrôle qualité")
P("La feuille base_sni contient 5 752 lignes et 29 colonnes décrivant 2 289 clients à quatre dates d'arrêté (31 décembre 2018 à 2021). Une ligne correspond à un "
  "client à une date (id_tiers = code_client_année). Les variables couvrent le profil du client, l'exposition et les garanties, les revenus et soldes, et le retard "
  "de paiement (DPD 12M).")
H("2.1 Anomalies détectées et traitements", 2)
T("Anomalies de qualité des données et traitements appliqués",
  ["Constat", "Traitement"],
  [["27 lignes strictement dupliquées", "Supprimées"],
   ["≈ 30 % des lignes sans aucune donnée démographique (manquantes simultanément : pays, état civil, nationalité, segmentation, naissance)", "Modalité explicite « Missing » ; âge imputé par la médiane"],
   ["Profession (80 %), code tribunal (89 %), interdiction de chéquier (97 %) manquants : l'absence est une information", "Convertis en indicateurs de présence"],
   ["Revenu mensuel (38 %) et solde moyen (27 %) manquants", "Imputation par la médiane + indicateur de valeur manquante"],
   ["Maturité ≤ 0 pour ≈ 13 % des lignes (échéance contractuelle dépassée)", "Conservée ; indicateur dédié"],
   ["6 dates de naissance en 2020 (âge invraisemblable)", "Âge mis à manquant"],
   ["Ratios extrêmes (CRD/gar jusqu'à 201 ; CRD/eng jusqu'à 4,8)", "Winsorisation aux centiles 1 % et 99 %"]],
  [10.2, 5.8], ["l", "l"])
P("Le choix de la médiane pour l'imputation et de la winsorisation pour les valeurs extrêmes est cohérent avec la nature des variables : les montants sont fortement "
  "asymétriques (la moyenne est trop sensible aux grandes expositions) et les valeurs extrêmes observées sont réelles mais hors population, ce qui justifie de les "
  "ramener aux bornes plutôt que de les supprimer, au risque de perdre des clients à fort enjeu.")
fig("01_valeurs_manquantes.png", "Part de valeurs manquantes par colonne (données brutes)", 11.5)

# ================================================================================================
# 3. TARGET, COHORTS
# ================================================================================================
H("3. Variable cible, cohortes et fréquence de travail")
H("3.1 Variable cible", 2)
P(f"Conformément à la consigne, **flag_défaut = 1 si DPD 12M > 90 jours** (inégalité stricte). Après suppression des doublons, 116 lignes sont flaggées, correspondant à "
  f"62 clients. Le défaut est très persistant : un client en défaut à la date t-1 l'est encore à t dans 68{NB}% des cas, contre "
  f"1,2{NB}% pour un client sain. C'est la raison pour laquelle les clients déjà flaggés doivent être retirés : sinon le modèle apprendrait cette "
  "persistance au lieu de prédire l'entrée en défaut.")
P("^^Hypothèse de modélisation : DPD 12M est interprété comme le nombre maximal de jours de retard sur les 12 mois précédant la date d'arrêté.^^")
H("3.2 Fréquence : mensuelle, semestrielle ou annuelle ?", 2)
T("Choix de la fréquence de travail",
  ["Option", "Données nécessaires", "Faisable ?"],
  [["Mensuelle", "Un arrêté de variables et de DPD chaque mois", "Non : un seul arrêté par an"],
   ["Semestrielle", "Un arrêté tous les 6 mois", "Non : même raison"],
   ["Annuelle", "Un arrêté par an + statut de défaut 12 mois après", "Oui : trois cohortes complètes (2018→2019, 2019→2020, 2020→2021)"]],
  [3.2, 6.2, 6.6], ["l", "l", "l"], bold_rows=(2,))
P("**Choix : fréquence annuelle.** C'est la seule que les données permettent ; elle coïncide avec l'horizon d'un an de la PD. Avec une trentaine de défauts, un "
  "découpage plus fin laisserait en outre des cellules vides. L'arrêté 2021 n'a pas encore d'issue observée : il sert de cohorte d'application.")
H("3.3 Définition des cohortes", 2)
B(["**Date d'observation t** = 31 décembre de l'année A ; les variables explicatives sont mesurées en t ou avant.",
   "**Population à risque** : clients non encore flaggés (sains en t et jamais flaggés auparavant). Un client qui fait défaut puis « guérit » ne réintègre pas la population.",
   "**Cible** : statut de défaut observé à l'arrêté suivant (t+1), soit un défaut dans les 12 mois qui suivent.",
   "Les clients sans arrêté suivant (sortie du portefeuille ou année manquante) ont une issue inconnue : ils sont exclus (censure)."])
H("3.4 Entonnoir de population et cohortes obtenues", 2)
fu = sheet("Funnel")
T("Entonnoir de population (nombre de lignes)", ["Étape", "Lignes"],
  [[r["étape"], fr(r["lignes"], 0)] for _, r in fu.iterrows()], [12.0, 3.0], ["l", "r"], bold_rows=(5,), shade_rows=(5,))
co = sheet("Cohorts")
T("Cohortes annuelles et taux de défaut à un an", ["Cohorte", "Clients à risque", "Défauts", "Taux de défaut à 1 an (%)"],
  [[r.iloc[0], fr(r.iloc[1], 0), fr(r.iloc[2], 0), fr(r.iloc[3])] for _, r in co.iterrows()], [4.2, 3.8, 3.0, 5.0], ["l", "r", "r", "r"], bold_rows=(3,))
fig("03_cohortes_entonnoir.png", "Taux de défaut par cohorte et entonnoir de population", 15)
H("3.5 Analyse descriptive, univariée et bivariée de l'échantillon", 2)
P("L'échantillon de modélisation est décrit avant toute transformation. Ces statistiques ne servent pas à estimer le modèle ; elles orientent les choix de traitement "
  "des variables et de discrétisation.")
ds = sheet("Descriptive_stats")
T("Statistiques descriptives des principales variables numériques (échantillon de modélisation)",
  ["Variable", "% manquant", "Moyenne", "Médiane", "Écart-type", "P1", "P99"],
  [[r["variable"], fr(r["% manquant"], 1), fr(r["moyenne"], 2 if abs(r["moyenne"]) < 100 else 0), fr(r["médiane"], 2 if abs(r["médiane"]) < 100 else 0),
    fr(r["écart-type"], 2 if abs(r["écart-type"]) < 100 else 0), fr(r["P1"], 2 if abs(r["P1"]) < 100 else 0), fr(r["P99"], 2 if abs(r["P99"]) < 100 else 0)] for _, r in ds.iterrows()],
  [3.4, 2.0, 2.6, 2.4, 2.6, 1.9, 2.4], size=8)
fig("13_distributions.png", "Distribution des variables numériques principales (échantillon de modélisation, bornées aux centiles 1 % et 99 %)", 15.5)
P("Les montants (crd, engagement, revenus, solde_moyen) sont très asymétriques : quelques expositions élevées tirent la moyenne bien au-dessus de la médiane "
  "(crd : 1,52 M contre 0,99 M), ce qui justifie la winsorisation et la discrétisation en classes de quantiles plutôt qu'une normalisation. Le rapport crd/eng est "
  "concentré près de 1 (encours proche de l'engagement) avec une masse à 0 (clients sans encours). La variation de l'encours est manquante pour 53 % des observations, "
  "puisqu'elle n'est définie qu'à partir de la deuxième année d'observation d'un client.")
bi = KR["bivariate"]
num_rows = [[r["variable"], fr(r["rho de Spearman"], 3, sign=True), pv(r["p-value"])] for r in bi["num"][:8]]
T("Association des variables numériques avec le défaut à un an (corrélation de Spearman)", ["Variable", "ρ de Spearman", "p-value"], num_rows, [6.0, 3.6, 3.0], ["l", "r", "r"])
cat_rows = [[r["variable"], fr(r["V de Cramér"], 3), pv(r["p-value"])] for r in sorted(bi["cat"], key=lambda z: -z["V de Cramér"])]
T("Association des variables catégorielles avec le défaut à un an (V de Cramér et test du Khi-deux)", ["Variable", "V de Cramér", "p-value"], cat_rows, [6.0, 3.6, 3.0], ["l", "r", "r"])
fig("14_association_cible.png", "Liens bivariés entre les variables explicatives et le défaut à un an", 15.5)
fig("15_spearman_brut.png", "Corrélation de Spearman entre les variables numériques les plus associées au défaut (valeurs brutes)", 11.5)
P("Les liens avec la cible sont de faible intensité (|ρ| ≤ 0,20), ce qui est attendu pour un taux de défaut inférieur à 1 % : le retard de paiement (dpd_12m, ρ = 0,20) "
  "domine, devant l'historique de retard, l'évolution de l'encours, l'interdiction de chéquier et le solde à l'arrêté. Parmi les variables catégorielles, la catégorie sociale "
  "(V = 0,13) et la segmentation commerciale (V = 0,10) sont les plus associées au défaut. Plusieurs variables explicatives sont fortement dépendantes entre elles "
  "(crd et engagement : 0,94 ; late_before et dpd_prev : 0,90 ; les deux ratios rapportés au revenu annuel : 0,98), ce qui justifie le filtre de dépendance de la section 4.5.")

# ================================================================================================
# 4. METHODOLOGY
# ================================================================================================
H("4. Méthodologie")
H("4.1 Préparation des variables", 2)
P("Une soixantaine de variables candidates sont construites à la date t ou avant : profil, exposition et garanties, ratios d'endettement (encours et engagement rapportés au "
  "revenu annuel), soldes, indicateurs de présence/absence d'information et variables dynamiques calculées uniquement sur le passé (retard à l'arrêté précédent, "
  "historique de retard, variation de l'encours). Les valeurs manquantes sont imputées par la médiane de l'apprentissage (numériques) ou par une modalité « Missing » "
  "(catégorielles) ; les valeurs extrêmes sont winsorisées. Les variables catégorielles rares sont regroupées. Une normalisation n'est pas nécessaire : les variables "
  "sont discrétisées puis remplacées par leur WoE, transformation fondée sur les rangs et indépendante de l'échelle.")
H("4.2 Découpage apprentissage / test", 2)
P(f"Le découpage 70/30 est réalisé **par client** : {fr(KR['n_train'],0)} observations ({KR['def_train']} défauts) en apprentissage et {fr(KR['n_test'],0)} ({KR['def_test']} défauts) en test, "
  "sans aucun client commun. Un découpage par ligne placerait des observations quasi identiques d'un même client des deux côtés et surestimerait la performance. "
  "La variable cible est présente dans les deux échantillons ; parmi les graines candidates, celle qui équilibre le mieux la taille et le taux de défaut des deux "
  "échantillons est retenue, sans jamais regarder la performance du modèle.")
H("4.3 Rééchantillonnage", 2)
P("Le taux de défaut étant inférieur à 1 %, trois techniques sont comparées à l'absence de rééchantillonnage : suréchantillonnage (SMOTE), sous-échantillonnage et "
  "combinaison des deux (BOTH). Elles ne sont appliquées qu'aux données d'apprentissage, et l'ordonnée à l'origine est ensuite corrigée de la prévalence pour conserver des PD "
  "calibrées. La comparaison se fait par validation croisée groupée répétée à l'intérieur de l'apprentissage.")
rs = sheet("Resampling_compare")
T("Comparaison des stratégies de rééchantillonnage (validation croisée groupée dans l'apprentissage)", ["Stratégie", "AUC CV (moyenne)", "Écart-type", "Gini CV", "KS CV"],
  [[r.iloc[0], fr(r.iloc[1], 3), fr(r.iloc[2], 3), fr(r.iloc[3], 3), fr(r.iloc[4], 3)] for _, r in rs.iterrows()], [3.2, 3.6, 3.0, 3.0, 3.0], ["l", "r", "r", "r", "r"], bold_rows=(0,))
P("Aucune technique n'apporte de gain supérieur au bruit de la validation (±0,04) : avec une vingtaine de défauts en apprentissage, les points synthétiques ne créent pas "
  "d'information nouvelle. **La stratégie retenue est l'absence de rééchantillonnage** ; le circuit complet reste implémenté et peut être activé par un paramètre.")
H("4.4 Discrétisation, Weight of Evidence et Information Value", 2)
P("Chaque variable est découpée en classes selon des règles de robustesse : au moins 1 % des observations et 2 défauts par classe, taux de défaut monotone, écart de WoE "
  "d'au moins 0,15 entre classes voisines et au plus 5 classes. Pour une classe i :")
P("WoE_i = ln(%mauvais_i / %bons_i)    et    IV = Σ (%mauvais_i − %bons_i) × WoE_i", "c", bold=True)
P("Un WoE positif signale une classe plus risquée. Une IV inférieure à 0,02 indique une variable inutile, de 0,02 à 0,1 faible, de 0,1 à 0,3 moyenne, de 0,3 à 0,5 forte ; "
  "au-delà de 0,5, une vérification d'absence de fuite est nécessaire. La discrétisation monotone rend le modèle lisible (chaque classe a un sens métier) et robuste "
  "aux valeurs extrêmes.")
H("4.5 Sélection des variables et dépendance", 2)
P("**Jugement d'expert.** Le cours écarte les variables liées à la définition du défaut. Dans cette base, les variables les plus proches de ce critère sont celles "
  "qui dérivent du champ DPD (dpd_12m, dpd_prev, late_before). Elles sont mesurées à la date t ou avant, alors que la cible est le statut en t+1, et les clients déjà "
  "au-delà de 90 jours sont retirés : elles ne contiennent donc pas l'événement à prédire. Leur usage reste néanmoins une décision de politique de risque ; les deux "
  "versions du modèle sont donc présentées : **M2** (avec historique de paiement, modèle principal) et **M1** (sans, variante de référence, section 5.7).")
N(["**Fenêtre d'IV** : conservation des variables dont l'IV est supérieure à 0,02 (15 meilleures).",
   "**Dépendance entre variables** : si la corrélation de Spearman entre deux variables WoE dépasse 0,60 en valeur absolue, on conserve celle dont l'IV est la plus élevée. "
   "Le V de Cramér complète l'analyse pour les variables catégorielles et le VIF contrôle la multicolinéarité finale.",
   "**Élimination descendante (backward)** par régression logistique : suppression des coefficients de signe incorrect (le WoE étant orienté risque, le coefficient doit être "
   "positif), des variables de p-value supérieure à 0,10, et plafond de 5 variables (au moins 4 à 6 défauts par variable)."])
P("Les variables dpd_12m et late_before ont une IV supérieure à 0,5. Ce ne sont pas des fuites : elles sont mesurées à ou avant la date t alors que la cible est le statut en t+1, "
  "et les clients déjà au-delà de 90 jours en t sont retirés ; elles distinguent les retards mineurs (1 à 90 jours) de l'absence de retard.")
fig("04_information_value.png", "Information Value des 15 meilleures variables (apprentissage)", 12.5)
fig("05_correlation.png", "Corrélation de Spearman entre variables WoE : candidates (gauche) et variables retenues (droite)", 15.5)
P("Le V de Cramér entre variables catégorielles et le VIF des variables retenues (tous inférieurs à 2,5) confirment l'absence de multicolinéarité problématique dans le modèle.")
fig("06_cramers_v.png", "V de Cramér entre variables catégorielles", 8.5)
sw = KR["stepwise"]
T("Comparaison des procédures pas à pas sur les mêmes variables candidates (échantillon d'apprentissage)", ["Procédure", "Variables retenues", "AIC"],
  [["backward (retenue)", sw["backward (retenue)"]["vars"], fr(sw["backward (retenue)"]["aic"], 1)],
   ["forward", sw["forward"]["vars"], fr(sw["forward"]["aic"], 1)],
   ["stepwise", sw["stepwise"]["vars"], fr(sw["stepwise"]["aic"], 1)]], [3.6, 10.0, 2.4], ["l", "l", "r"])
same = len({tuple(sorted(sw[k]["vars"].split(", "))) for k in sw}) == 1
P(("Les trois procédures du cours retiennent exactement les mêmes variables, avec le même AIC : la sélection ne dépend pas de la procédure employée. " if same else
   "Les procédures convergent sur le noyau de variables le plus informatif ; les écarts portent sur les variables secondaires. ") +
  "La procédure descendante est conservée parce qu'elle part du modèle complet et contrôle explicitement le signe et la significativité de chaque coefficient.")
H("4.6 Régression logistique et rétrécissement", 2)
P("Le modèle est **logit(PD) = β₀ + Σ βᵢ · WoEᵢ**. L'ordonnée à l'origine est recalée pour que la PD moyenne soit égale au taux de défaut observé. Les coefficients sont ensuite "
  "rétrécis d'un facteur égal à la pente de calibration estimée par validation croisée : avec peu d'événements, les coefficients contiennent du bruit et les PD hors "
  "échantillon sont trop extrêmes. Le rétrécissement ne modifie pas le classement (donc ni l'AUC ni le Gini).")
H("4.7 Grille de score", 2)
P("Le score est **Score = A − B · logit(PD)** avec B = PDO / ln 2 et A = 600 − B · ln(50). Ainsi 600 points correspondent à des odds bons/mauvais de 50 pour 1 et chaque "
  "tranche de 20 points (PDO) double les odds. Les points par classe valent −B(βᵢ·WoEᵢ + β₀/n) + A/n, arrondis à l'entier.")
H("4.8 Échelle de PD (master scale)", 2)
P("Sept classes de risque sont définies sur une grille de PD géométrique (environ ×1,7 par cran), avec un plancher de PD de 0,03 %. Pour chaque classe, la PD du modèle est "
  "comparée au taux de défaut observé, accompagné d'un intervalle de Wilson à 95 % adapté aux petits effectifs. Conformément au cours, le taux de défaut doit croître d'une "
  "classe à la suivante.")
H("4.9 Validation", 2)
P("La validation suit les trois critères du cours : pouvoir discriminant, pouvoir prédictif et stabilité. Parce que le nombre de défauts est faible, la discrimination est "
  "mesurée de cinq façons complémentaires : (1) le découpage 70/30 exigé avec intervalle bootstrap ; (2) une validation croisée groupée répétée (10 × 5 plis) où discrétisation, "
  "sélection et modèle sont ré-estimés à chaque pli ; (3) 200 découpages 70/30 aléatoires groupés ; (4) une **validation hors période** (apprentissage sur 2018-2019, "
  "test sur 2020), seule lecture sans information postérieure ; (5) la performance par cohorte.", after=4)
B(["**Pouvoir discriminant** : AUC, Gini, KS, test de significativité de l'AUC (Mann-Whitney) et matrice de confusion.",
   "**Pouvoir prédictif** : pente de calibration, test de Hosmer-Lemeshow, test de Jeffreys par classe de risque.",
   "**Stabilité** : PSI du score, test du Khi-deux et test de Kolmogorov-Smirnov entre populations."])
H("4.10 Récapitulatif des choix méthodologiques", 2)
T("Choix méthodologiques et justifications",
  ["Choix", "Justification", "Alternative écartée"],
  [["Fréquence annuelle", "Un seul arrêté par an ; horizon de la PD = 1 an", "Mensuelle, semestrielle (données absentes)"],
   ["Retrait des clients déjà flaggés", "Évite d'apprendre la persistance du défaut (68 % contre 1,2 %) ; consigne de l'enseignante", "Aucun retrait (AUC gonflé, 0,89)"],
   ["Découpage par client", "Un client apparaît plusieurs années : évite la fuite entre apprentissage et test", "Découpage par ligne"],
   ["Pas de rééchantillonnage", "Aucun gain supérieur au bruit de validation avec ~20 défauts", "SMOTE, sous-échantillonnage, BOTH"],
   ["Discrétisation monotone + WoE", "Lisibilité métier, robustesse aux extrêmes, indépendance à l'échelle", "Variables brutes normalisées"],
   ["Sélection backward, 5 variables max", "Règle d'au moins 4 à 6 défauts par variable ; contrôle du signe", "Forward, stepwise (même résultat)"],
   ["Rétrécissement des coefficients", "Corrige la sur-confiance des PD hors échantillon (pente 0,68)", "Aucune correction"],
   ["Validation hors période", "Seule lecture sans information postérieure", "Découpage unique 70/30"]],
  [4.2, 7.0, 4.8], ["l", "l", "l"], size=8)

# ================================================================================================
# 5. RESULTS
# ================================================================================================
H("5. Résultats")
H("5.1 Modèle final et grille de score", 2)
P(f"Le modèle de production est ré-estimé sur l'ensemble de l'échantillon ({KR['defaults']} défauts) avec la même chaîne. Il retient cinq variables, tous les coefficients étant positifs "
  f"comme attendu. Le facteur de rétrécissement appliqué est de {fr(KR['shrink'])}.")
coef = sheet("Coefficients")
T("Coefficients du modèle final (après rétrécissement)", ["Terme", "Coefficient"], [[r["term"], fr(r["coefficient"], 3)] for _, r in coef.iterrows()], [7.0, 3.5], ["l", "r"])
P("**Lecture de la grille de score** (tableau suivant). Plus le nombre de points est élevé, plus le client est sûr :")
B(["**Retard de paiement (dpd_12m)** : tout retard mineur (1 à 90 jours) fait perdre 50 points et multiplie le taux de défaut par plus de 20 (13,3 % contre 0,6 %). C'est le signal le plus discriminant mais il ne concerne que 75 observations.",
   "**Segmentation commerciale** : les segments de salariés « AB » et de professionnels à flux immédiats ont un taux de défaut très faible (0,17 %) ; les segments patrimoniaux, étudiants et rentiers (regroupés avec des modalités rares) sont les plus risqués (2,3 %).",
   "**Variation de l'encours (d_crd_pct)** : un encours qui ne s'amortit pas (variation supérieure à −2 % sur un an) est associé à un taux de défaut de 3,3 % contre 0,6 % pour un encours en décroissance marquée.",
   "**Encours (crd)** : le risque croît avec la taille de l'exposition (de 0,3 % sous 0,62 M à 2,4 % au-dessus de 3,2 M).",
   "**Encours / engagement (crd_eng)** : un encours supérieur à l'engagement autorisé (dépassement) multiplie le taux de défaut par près de quatre (2,7 % contre 0,7 %)."])
sc = sheet("Scorecard_points")
T("Grille de score du modèle final (points par classe ; plus le score est élevé, plus le client est sûr)", ["Variable", "Classe", "N", "Défauts", "Taux défaut (%)", "WoE", "Points"],
  [[r["variable"], short(r["bin"], 52), fr(r["n"], 0), fr(r["bad"], 0), fr(r["bad_rate"] * 100, 2), fr(r["woe"], 2), int(r["points"])] for _, r in sc.iterrows()],
  [3.0, 5.6, 1.4, 1.4, 1.8, 1.3, 1.4], ["l", "l", "r", "r", "r", "r", "r"], size=7.5)
fig("07_woe_variables_retenues.png", "Profil de WoE (barres) et taux de défaut (courbe) des variables retenues dans le modèle de validation", 15.5)
fig("11_score.png", "Distribution du score selon l'issue et correspondance score → PD", 15)

H("5.2 Performance : discrimination", 2)
pf = [["Découpage 70/30 – apprentissage", "21", fr(KR["auc_train"], 3), "–", fr(2 * KR["auc_train"] - 1, 3)],
      ["Découpage 70/30 – test (exigé)", str(KR["def_test"]), fr(KR["auc_test"], 3), f"IC95 % bootstrap {fr(KR['auc_test_lo'])} – {fr(KR['auc_test_hi'])}", fr(KR["gini_test"], 3)],
      ["Validation croisée groupée 10 × 5", "30", fr(KR["cv_auc"], 3), f"± {fr(KR['cv_auc_sd'],3)} entre répétitions", fr(KR["cv_gini"], 3)],
      ["200 découpages 70/30 aléatoires", "≈ 9 par découpage", fr(KR["hold_mean"], 3), f"écart-type {fr(KR['hold_sd'],3)} ; 5-95 % : {fr(KR['hold_q05'])} – {fr(KR['hold_q95'])}", fr(2 * KR["hold_mean"] - 1, 3)],
      ["Hors période – M2 (principal)", "18", fr(o["m2_auc"], 3), f"IC95 % bootstrap {fr(o['m2_lo'])} – {fr(o['m2_hi'])}", fr(o["m2_gini"], 3)],
      ["Hors période – M1 (sans historique de paiement)", "18", fr(o["m1_auc"], 3), f"IC95 % bootstrap {fr(o['m1_lo'])} – {fr(o['m1_hi'])}", fr(2 * o["m1_auc"] - 1, 3)]]
T("Discrimination du modèle selon les cinq protocoles de validation", ["Évaluation", "Défauts évalués", "AUC", "Intervalle / dispersion", "Gini"], pf, [5.6, 2.2, 1.5, 5.2, 1.5], ["l", "c", "r", "l", "r"], bold_rows=(4,), size=8)
P(f"**Lecture.** Le découpage unique exigé donne un AUC test de {fr(KR['auc_test'])}, très inférieur aux autres estimations, avec un intervalle de confiance très large : le test ne contient que "
  f"{KR['def_test']} défauts, et déplacer deux ou trois d'entre eux de part et d'autre du découpage change l'AUC de plusieurs points (le découpage unique se situe dans le bas de la distribution des 200 découpages). "
  f"La validation croisée, les 200 découpages et surtout la validation hors période convergent vers un AUC de 0,72 à 0,76, soit un Gini de 0,45 à 0,52. L'écart entre l'AUC d'apprentissage "
  f"({fr(KR['auc_train'])}) et de validation traduit un surapprentissage attendu avec si peu de défauts.")
fig("08_roc_ks.png", "Courbe ROC et statistique de Kolmogorov-Smirnov (découpage 70/30)", 15.5)
fig("09_distribution_holdout.png", "AUC test sur 200 découpages 70/30 groupés", 10.5)
ay = KR["auc_by_year"]
P(f"**Stabilité par cohorte.** L'AUC hors-pli est de {fr(ay['2018'])} pour la cohorte 2018, {fr(ay['2019'])} pour 2019 et {fr(ay['2020'])} pour 2020. La cohorte 2019 ne compte que 6 défauts : "
  f"cette faiblesse est indicative et non concluante.")
P(f"**Clients jamais vus.** Restreint aux {o['n_unseen']} clients de 2020 absents de l'apprentissage ({o['def_unseen']} défauts), l'AUC hors période tombe à {fr(o['auc_unseen'])}. Cet effectif est trop faible pour conclure, "
  "mais il rappelle que la performance sur de nouveaux clients doit être confirmée avec davantage de données.")

H("5.3 Significativité de l'AUC", 2)
P("Un AUC supérieur à 0,5 peut résulter du hasard lorsque les défauts sont rares. Le test de Mann-Whitney (H0 : AUC = 0,5 contre H1 : AUC > 0,5) mesure si le score classe les défauts "
  "au-dessus des clients sains plus souvent qu'un classement aléatoire. Grille de lecture du cours : p < 0,01 significatif, 0,01 ≤ p < 0,10 faiblement significatif, p ≥ 0,10 non significatif.", after=4)
T("Test de significativité de l'AUC (Mann-Whitney, unilatéral)", ["Évaluation", "Défauts", "AUC", "p-value", "Décision"],
  [[k, v["defaults"], fr(v["auc"], 3), pv(v["p"]), v["decision"]] for k, v in au.items()], [6.4, 1.8, 1.6, 2.0, 4.2], ["l", "c", "r", "r", "l"], size=8)
P("Les évaluations qui s'appuient sur l'ensemble des défauts (validation croisée) ou sur la cohorte 2020 (18 défauts) rejettent nettement l'hypothèse d'un classement aléatoire, pour M2 comme pour M1. "
  "Le test du découpage 70/30 exigé, qui ne repose que sur 9 défauts, ne la rejette pas : cela traduit un manque de puissance du test et non une absence de pouvoir discriminant. "
  "C'est une raison supplémentaire de privilégier les évaluations utilisant davantage de défauts.")

H("5.4 Matrice de confusion et seuils de décision", 2)
P("La matrice de confusion croise la décision (client signalé comme risqué lorsque sa PD dépasse un seuil) et l'issue observée. Deux lectures sont fournies : sur le test 70/30, avec un seuil fixé "
  "sur l'apprentissage (maximum de l'indice de Youden, sensibilité + spécificité − 1) ; sur les prédictions hors-pli de tout l'échantillon, pour plusieurs seuils correspondant aux bornes des classes de l'échelle de PD.", after=4)
ct = conf["test"]
rows = [[f"Test 70/30, seuil {fr(ct['seuil PD'],2,pct=True)}", ct["VP"], ct["FP"], ct["FN"], ct["VN"], fr(ct["sensibilité"], 1, pct=True), fr(ct["spécificité"], 1, pct=True), fr(ct["précision"], 1, pct=True), fr(ct["% clients signalés"], 1, pct=True)]]
for r in conf["oof"]:
    rows.append([f"Hors-pli, PD ≥ {fr(r['seuil PD'],1,pct=True)}", r["VP"], r["FP"], r["FN"], r["VN"], fr(r["sensibilité"], 1, pct=True), fr(r["spécificité"], 1, pct=True), fr(r["précision"], 1, pct=True), fr(r["% clients signalés"], 1, pct=True)])
T("Matrice de confusion selon le seuil de PD (VP : défauts signalés ; FP : sains signalés ; FN : défauts non signalés ; VN : sains non signalés)",
  ["Évaluation", "VP", "FP", "FN", "VN", "Sensibilité", "Spécificité", "Précision", "% signalés"], rows, [3.9, 1.0, 1.1, 1.0, 1.4, 1.9, 1.9, 1.7, 1.7], ["l"] + ["r"] * 8, size=7.5)
fig("16_matrice_confusion.png", "Matrices de confusion : test 70/30 (seuil de Youden de l'apprentissage) et prédictions hors-pli (seuil PD ≥ 1,7 %)", 12.5)
P("Avec un taux de défaut inférieur à 1 %, la précision est mécaniquement faible : parmi les clients signalés, la grande majorité ne fait pas défaut. Le score n'est donc pas un outil de refus automatique ; "
  "il sert à hiérarchiser le risque. Relever le seuil réduit la part de clients signalés mais laisse échapper davantage de défauts (sensibilité plus faible). Le choix du seuil dépend du coût d'un défaut "
  "non détecté comparé au coût d'un client sain écarté, ce qui relève de la politique de risque de la banque. Par exemple, signaler les clients de PD supérieure à 1 % capte la moitié des défauts en "
  "visant 22 % de la clientèle, alors qu'un seuil à 3 % cible 3 % de la clientèle et 23 % des défauts avec une précision plus de trois fois supérieure à la précision moyenne.")

H("5.5 Calibration", 2)
P(f"Avant rétrécissement, les PD hors-pli sont trop extrêmes (pente de calibration {fr(KR['slope_before'])}, test de Hosmer-Lemeshow p = {fr(KR['hl_p_before'],3)}). Après rétrécissement par le facteur "
  f"{fr(KR['shrink'])}, la pente passe à {fr(KR['slope_after'])} et le test n'identifie plus de défaut de calibration (p = {fr(KR['hl_p_after'])}), sans modifier le classement.")
fig("10_calibration.png", "Calibration hors-pli par quintile de PD, avant et après rétrécissement", 8.5)
P(f"**Dérive du niveau de PD.** En validation hors période, la PD moyenne prédite pour 2020 ({fr(o['pd_pred'],2,pct=True)}) est environ moitié du taux de défaut observé ({fr(o['dr_obs'],2,pct=True)}) : "
  "le taux de défaut a doublé par rapport aux années d'apprentissage. Le modèle classe correctement les clients mais son niveau de PD, calibré sur trois années seulement, doit être **recalibré chaque année**.")

H("5.6 Échelle de PD finale", 2)
ms, mo = sheet("Master_scale"), sheet("Master_scale_OOF")
T("Échelle de PD dans l'échantillon de développement", ["Classe", "Plage de PD", "Clients", "PD moy. (%)", "Défauts", "Taux observé (%)", "IC95 % Wilson (%)"],
  [[r["grade"], r["PD range"].replace(".", ","), fr(r["n"], 0), fr(r["avg_PD"] * 100), fr(r["defaults"], 0), fr(r["observed_DR"] * 100), f"{fr(r['DR_wilson_low']*100)} – {fr(r['DR_wilson_high']*100)}"] for _, r in ms.iterrows()],
  [1.4, 3.4, 1.7, 2.0, 1.6, 2.4, 3.5], ["c", "l", "r", "r", "r", "r", "r"], size=8)
P("**Contrôle hors échantillon** : les PD hors-pli (rétrécies) sont classées avec les mêmes bornes.", after=4)
T("Échelle de PD sur les prédictions hors-pli", ["Classe", "Clients", "Défauts", "Taux observé (%)", "IC95 % Wilson (%)", "PD moy. (%)"],
  [[r["grade"], fr(r["n (hors-pli)"], 0), fr(r["défauts"], 0), fr(r["taux observé % (hors-pli)"]), f"{fr(r['IC95 bas %'])} – {fr(r['IC95 haut %'])}", fr(r["PD moyenne % (hors-pli)"])] for _, r in mo.iterrows()],
  [1.6, 2.2, 2.0, 3.0, 3.6, 2.6], ["c", "r", "r", "r", "r", "r"], size=8)
P("Dans l'échantillon, le taux de défaut observé croît strictement avec la classe. Hors-pli, une seule inversion apparaît entre G4 et G5 et porte sur 2 défauts : les intervalles de Wilson se chevauchent "
  "largement, elle n'est pas significative. Les classes extrêmes (G1, G6, G7) ont des intervalles larges : leurs PD sont des ordres de grandeur.")
fig("12_echelle_pd.png", "Échelle de PD : PD de classe et taux de défaut observés", 15)
P("**Test de Jeffreys.** Pour chaque classe, la loi a posteriori du taux de défaut réel est une loi Beta(D + ½, N − D + ½), D étant le nombre de défauts et N l'effectif. La p-value est la probabilité "
  "a posteriori que le taux réel soit inférieur à la PD attribuée : une valeur faible indique une PD sous-estimée. Seuils du cours : p < 0,01, 0,01 ≤ p < 0,05, p ≥ 0,05. Le test est mené sur les "
  "prédictions hors-pli, seules indépendantes des données d'estimation ; le test binomial unilatéral est donné en comparaison.", after=4)
T("Test de Jeffreys par classe de risque (prédictions hors-pli)", ["Classe", "Clients", "Défauts", "PD moy. (%)", "Taux observé (%)", "p Jeffreys", "p binomial", "Décision"],
  [[g, fr(r["clients"], 0), fr(r["défauts"], 0), fr(r["PD moyenne %"]), fr(r["taux observé %"]), fr(r["p Jeffreys"], 3), fr(r["p binomial"], 3), r["décision"]] for g, r in jf.iterrows()],
  [1.3, 1.6, 1.6, 1.9, 2.2, 1.9, 1.9, 3.6], ["c", "r", "r", "r", "r", "r", "r", "l"], size=7.5)
P("Aucune classe ne présente de sous-estimation de PD : les p-values sont toutes supérieures à 0,20. Compte tenu des effectifs, ce résultat signifie que les données ne contredisent pas les PD "
  "attribuées ; il ne prouve pas leur exactitude, en particulier pour les classes G6 et G7 (37 à 66 clients).")

H("5.7 Variante M1 : modèle sans historique de paiement", 2)
P("La variante M1 écarte les variables construites sur le champ DPD. Elle est estimée de bout en bout avec le même protocole (sélection, rétrécissement, grille de score, échelle de PD) afin que le choix "
  "entre les deux versions puisse être fait en connaissance de cause.")
mc = pd.DataFrame({"term": ["intercept"] + list(m1["coef"].keys()), "coefficient": [m1["intercept"]] + list(m1["coef"].values())})
T("Modèle M1 : coefficients (après rétrécissement)", ["Terme", "Coefficient"], [[r["term"], fr(r["coefficient"], 3)] for _, r in mc.iterrows()], [7.0, 3.5], ["l", "r"])
m1s = sheet("M1_scorecard")
T("Modèle M1 : grille de score", ["Variable", "Classe", "N", "Défauts", "Taux défaut (%)", "WoE", "Points"],
  [[r["variable"], short(r["bin"], 52), fr(r["n"], 0), fr(r["bad"], 0), fr(r["taux de défaut %"], 2), fr(r["woe"], 2), int(r["points"])] for _, r in m1s.iterrows()],
  [3.0, 5.6, 1.4, 1.4, 1.8, 1.3, 1.4], ["l", "l", "r", "r", "r", "r", "r"], size=7.5)
m1g = sheet("M1_grades")
T("Modèle M1 : échelle de PD (mêmes bornes de classes que M2)", ["Classe", "Clients", "Défauts", "Taux observé (%) échantillon", "Taux observé (%) hors-pli", "PD moy. (%)"],
  [[r["grade"], fr(r["clients"], 0), fr(r["défauts"], 0), fr(r["taux observé % (échantillon)"]), fr(r["taux observé % (hors-pli)"]), fr(r["PD moyenne %"])] for _, r in m1g.iterrows()],
  [1.6, 2.0, 2.0, 3.8, 3.6, 2.4], ["c", "r", "r", "r", "r", "r"], size=8)
P(f"En validation croisée, M1 atteint un AUC de {fr(m1['cv_auc'],3)} (± {fr(m1['cv_auc_sd'],3)}) et un Gini de {fr(m1['cv_gini'],3)}, contre {fr(KR['cv_auc'],3)} et {fr(KR['cv_gini'],3)} pour M2 ; hors période, l'AUC est de "
  f"{fr(o['m1_auc'],3)} contre {fr(o['m2_auc'],3)}. Le pouvoir discriminant reste significatif (p < 0,001) mais l'historique de paiement apporte environ 0,09 point de Gini. Le classement de M1 repose sur la segmentation, "
  "l'exposition, la dynamique de l'encours, le solde à l'arrêté et l'interdiction de chéquier. Son échelle de PD est moins bien ordonnée : la répartition des scores est plus resserrée, la classe G7 ne compte "
  "que 11 clients et le taux observé n'est pas strictement croissant sur l'échantillon. M2 reste donc le modèle principal ; M1 est la version de référence si la politique de modélisation exclut toute variable dérivée du champ DPD.")

H("5.8 Application au portefeuille sain au 31/12/2021", 2)
P(f"Le modèle est appliqué aux {fr(KR['app_n'],0)} clients sains de l'arrêté 2021 (PD sur 2022). La PD moyenne est de **{fr(KR['app_mean_pd']*100)}{NB}%**, soit environ **{fr(KR['app_expected_def'],0)} défauts attendus**.", after=4)
app_tab = [["G1", 558, "26,6", "0,23", "1,3"], ["G2", 470, "22,4", "0,48", "2,2"], ["G3", 625, "29,8", "0,73", "4,6"], ["G4", 274, "13,1", "1,16", "3,2"],
           ["G5", 134, "6,4", "2,14", "2,9"], ["G6", 25, "1,2", "4,42", "1,1"], ["G7", 12, "0,6", "7,75", "0,9"]]
T("Notation du portefeuille sain au 31/12/2021", ["Classe", "Clients", "% clients", "PD moy. (%)", "Défauts attendus"], [[a, fr(b, 0), c, d, e] for a, b, c, d, e in app_tab], [2.0, 2.4, 2.6, 2.8, 3.4], ["c", "r", "r", "r", "r"])

H("5.9 Stabilité de la population", 2)
P("Le PSI mesure l'ampleur du déplacement de la distribution du score ; les tests du Khi-deux (mêmes déciles) et de Kolmogorov-Smirnov (deux échantillons) mesurent sa significativité statistique. "
  "Seuils du cours : PSI < 0,10 stable, 0,10 à 0,25 à surveiller, > 0,25 dérive ; tests : p < 0,01 écart significatif, 0,01 ≤ p < 0,10 écart faible, p ≥ 0,10 aucun écart.", after=4)
T("Stabilité du score : PSI, test du Khi-deux et test de Kolmogorov-Smirnov", ["Comparaison", "PSI", "Khi-deux", "p Khi-deux", "KS", "p KS"],
  [[r["comparaison"], fr(r["PSI"], 3), fr(r["chi2"], 1), pv(r["p_chi2"]), fr(r["KS"], 3), pv(r["p_KS"])] for _, r in st.iterrows()], [6.8, 1.6, 1.9, 2.1, 1.6, 2.0], ["l", "r", "r", "r", "r", "r"], size=8)
P("Tous les PSI du score sont inférieurs à 0,10 : la distribution des scores est stable entre apprentissage et test, entre cohortes et entre développement et application 2021. Les tests statistiques "
  "détectent toutefois un déplacement faible mais significatif entre le développement et 2021 (PSI de 0,02) et pour la cohorte 2018 (PSI de 0,06), ce qui est attendu avec plusieurs milliers d'observations : "
  "un déplacement de cette ampleur est à suivre dans le temps sans remettre en cause le modèle à ce stade. Au niveau d'une variable, seul le rapport encours/engagement (crd_eng) atteint 0,18 entre le développement et 2021 : zone « à surveiller ».")

H("5.10 Sensibilité au plan d'étude", 2)
ab = sheet("Ablation")
T("Sensibilité du résultat au plan d'étude (validation croisée groupée)", ["Variante", "Lignes", "Défauts", "AUC CV", "Gini CV"],
  [[r["variante"], fr(r["lignes"], 0), fr(r["défauts"], 0), fr(r["AUC CV"], 3), fr(r["Gini CV"], 3)] for _, r in ab.iterrows()], [8.2, 1.7, 1.7, 2.0, 2.0], ["l", "r", "r", "r", "r"], size=8, bold_rows=(0,))
B(["**M1 contre M2** : l'historique de paiement apporte environ 0,09 point de Gini (0,37 contre 0,46). Son usage relève d'une décision de politique de risque ; il est licite ici car il est mesuré avant la fenêtre d'issue.",
   "**Aucun retrait des clients flaggés** : l'AUC le plus élevé, mais uniquement parce que le modèle apprend la persistance du défaut. Il serait inutilisable pour noter un client sain, d'où l'importance de la consigne de retrait.",
   "**Retrait allégé** (seul le flag courant est retiré) : meilleur score, mais ses 10 événements supplémentaires sont des clients ayant fait défaut, guéri puis fait de nouveau défaut ; la population est différente, la comparaison n'est pas valable.",
   "**Cible sur la même ligne** : plus élevé que M1 car les variables à la date du défaut sont en partie des conséquences du défaut (ce n'est pas de la prédiction)."])
H("5.11 Stabilité de la sélection des variables", 2)
P("Sur les 200 découpages, la fréquence de sélection de chaque variable mesure sa robustesse. Seul le retard de paiement est retenu quasi systématiquement ; les variables secondaires sont interchangeables "
  "d'un échantillon à l'autre, ce qui est typique d'un échantillon à 30 défauts.", after=4)
ss = sheet("Selection_stability").head(8)
T("Fréquence de sélection des variables sur 200 découpages", ["Variable", "Retenue dans les ajustements"], [[r.iloc[0], f"{int(r.iloc[1])} %"] for _, r in ss.iterrows()], [6.0, 5.0], ["l", "r"])

# ================================================================================================
# 6. BUSINESS INTERPRETATION
# ================================================================================================
H("6. Interprétation métier")
P("Les résultats statistiques prennent leur sens à travers les usages du système de notation interne décrits dans le cours : aide à la décision d'octroi, suivi de la qualité du portefeuille, "
  "tarification, provisionnement IFRS 9 et allocation des fonds propres.", after=4)
bt = [[g, fr(r["clients"], 0), fr(r["% clients"], 1), fr(r["défauts"], 0), fr(r["% défauts"], 1), fr(r["taux observé %"], 2), fr(r["rapport au taux moyen"], 1)] for g, r in bg.iterrows()]
T("Concentration du risque par classe (échantillon de développement)", ["Classe", "Clients", "% clients", "Défauts", "% défauts", "Taux observé (%)", "Rapport au taux moyen"], bt,
  [1.5, 2.0, 2.0, 1.9, 2.0, 2.6, 3.0], ["c", "r", "r", "r", "r", "r", "r"], size=8)
B([f"**Concentration du risque.** Les classes G1 à G3 regroupent {fr(g13_cl/100,0,pct=True)} des clients pour {fr(g13_def/100,0,pct=True)} des défauts ; les classes G6 et G7 ne représentent que {fr(g67_cl/100,0,pct=True)} des clients "
   f"mais {fr(g67_def/100,0,pct=True)} des défauts, avec un taux de défaut jusqu'à 24 fois supérieur à la moyenne en G7.",
   "**Aide à la décision d'octroi.** Un parcours simplifié est envisageable pour G1 à G3 ; G6 et G7 appellent un examen approfondi, des garanties supplémentaires ou un refus. La faible précision du score (section 5.4) interdit toutefois un refus automatique fondé sur le seul score.",
   "**Tarification.** La PD par classe permet d'intégrer une prime de risque dans le taux appliqué, en veillant à ce que l'écart de tarification entre classes reflète l'ordre de grandeur des PD (de 0,23 % en G1 à 9 % en G7).",
   f"**Provisionnement IFRS 9.** La PD à un an alimente le calcul de la perte attendue ECL = PD × LGD × EAD. Sur le portefeuille 2021, la PD moyenne de {fr(KR['app_mean_pd']*100)}{NB}% correspond à environ {fr(KR['app_expected_def'],0)} défauts en 2022 ; le calcul monétaire de l'ECL exige des modèles de LGD et d'EAD, hors périmètre de ce projet.",
   "**Suivi du portefeuille et stress testing.** Le doublement du taux de défaut en 2020 illustre la sensibilité de la PD au cycle : un modèle calibré sur trois années doit être recalibré chaque année et complété par des scénarios de stress (hausse des taux, ralentissement), en cohérence avec les exigences de prudence de l'EBA (GL/2017/16).",
   "**Facteurs de risque.** Le retard de paiement récent, un encours qui ne s'amortit pas, un dépassement de l'engagement et une exposition élevée caractérisent les clients les plus risqués : ces signaux peuvent alimenter des alertes précoces."])

# ================================================================================================
# 7. LIMITS
# ================================================================================================
H("7. Limites et recommandations")
N(["**Très peu de défauts (30).** Toutes les mesures de discrimination portent une forte incertitude ; le modèle est un livrable méthodologique, pas un modèle prêt pour un usage réglementaire. "
   "Davantage d'historique (années, clients, arrêtés mensuels) est l'amélioration la plus déterminante.",
   "**Variables d'historique de paiement.** Elles sont construites sur le champ qui définit la cible, mais mesurées avant la fenêtre d'issue. Si la politique du cours exclut toute variable dérivée du DPD, "
   "le modèle M1 (section 5.7 : Gini CV 0,37 ; AUC 0,73 hors période) en est la version de référence.",
   "**Interprétation de DPD 12M.** Hypothèse retenue : retard maximal sur les 12 mois précédant l'arrêté. Si la variable est prospective, la définition des cohortes change (cible sur la même ligne).",
   "**Censure.** Les clients sans arrêté suivant (≈ 4 % des lignes à risque) sont exclus ; si les sorties sont liées au défaut, les PD sont légèrement sous-estimées.",
   "**Calibration.** Elle est fondée sur le taux de défaut cumulé 2018-2020 (0,90 %), moyenne de seulement trois années et non moyenne de long terme ; la dérive observée en 2020 impose une recalibration annuelle.",
   "**Optimisme résiduel.** Certains paramètres (écart minimal de WoE, nombre maximal de variables, facteur de rétrécissement) ont été fixés en observant la validation croisée du même échantillon ; "
   "la validation hors période limite ce biais mais repose sur 18 défauts.",
   "**Échelle de PD.** Les classes extrêmes comptent peu de clients ; leurs PD seront à revoir à mesure que les données s'accumulent.",
   "**Suivi.** PSI annuel, Gini glissant sur les nouvelles cohortes, rétro-test des PD par classe (tests binomial et de Jeffreys) et recalibration lorsque le taux observé dérive."])

# ================================================================================================
# 8. CONCLUSION
# ================================================================================================
H("8. Conclusion")
P("Ce projet a permis de construire de bout en bout un système de notation interne : définition de la cible et des cohortes annuelles, contrôle qualité, analyses descriptive, univariée et bivariée, "
  "discrétisation par WoE, sélection de variables, régression logistique, grille de score, échelle de sept classes de PD et validation selon les trois critères du cours. Le modèle classe correctement "
  f"les clients, y compris sur une cohorte future (AUC {fr(o['m2_auc'])} en validation hors période, significativement supérieur au hasard), mais son niveau de PD dérive d'une année à l'autre et la précision "
  "de toutes les estimations est limitée par un échantillon de 30 défauts.")
P("La principale contribution méthodologique est de ne pas masquer cette limite : le découpage 70/30 exigé est complété par des intervalles de confiance, des tests de significativité, des validations "
  "répétées et une validation hors période, ce qui évite de conclure à partir d'un seul test de 9 défauts. Les prolongements naturels sont l'enrichissement de l'historique, la recalibration annuelle de "
  "l'échelle et l'extension vers le calcul des pertes attendues (PD × LGD × EAD).")

# ================================================================================================
# ANNEXES
# ================================================================================================
H("Annexe A. Définitions et formules des indicateurs")
T("Indicateurs utilisés et lecture", ["Indicateur", "Définition", "Lecture"],
  [["WoE", "ln(% mauvais / % bons) d'une classe", "> 0 : classe plus risquée que la moyenne"],
   ["Information Value", "Σ (% mauvais − % bons) × WoE", "< 0,02 inutile ; 0,02-0,1 faible ; 0,1-0,3 moyen ; 0,3-0,5 fort ; > 0,5 à vérifier"],
   ["AUC / Gini", "Probabilité qu'un défaut ait un score de risque supérieur à celui d'un sain ; Gini = 2·AUC − 1", "0,5 : hasard ; 1 : discrimination parfaite"],
   ["Test de Mann-Whitney", "H0 : AUC = 0,5", "p < 0,01 significatif"],
   ["KS", "Écart maximal entre les fonctions de répartition des scores des défauts et des sains", "Plus il est élevé, mieux le score sépare"],
   ["Matrice de confusion", "VP, FP, FN, VN pour un seuil de PD", "Sensibilité = VP/(VP+FN) ; spécificité = VN/(VN+FP)"],
   ["Hosmer-Lemeshow", "Écart entre défauts observés et attendus par groupe de PD (Khi-deux)", "p > 0,05 : pas de défaut de calibration détecté"],
   ["Test de Jeffreys", "Loi a posteriori Beta(D + ½, N − D + ½) du taux de défaut réel de la classe", "p faible : PD sous-estimée"],
   ["PSI", "Σ (% actuel − % référence) × ln(% actuel / % référence)", "< 0,10 stable ; 0,10-0,25 à surveiller ; > 0,25 dérive"],
   ["Khi-deux / KS (stabilité)", "Tests d'homogénéité de la distribution du score entre deux populations", "p < 0,01 : écart significatif"],
   ["Score", "A − B·logit(PD), B = PDO/ln 2", "600 points = odds 50:1 ; +20 points = odds × 2"]],
  [3.4, 7.0, 5.6], ["l", "l", "l"], size=8)

H("Annexe B. Organisation du dépôt et reproduction")
P("Le dépôt GitHub est organisé comme suit :", after=3)
B(["**src/sni_scorecard/** : paquet Python (données et cohortes, variables, discrétisation WoE, modèle, métriques, validation, diagnostics complémentaires) ;",
   "**notebooks/01_scorecard_PD_SNI.ipynb** : analyse complète et commentée, exécutée ;",
   "**tests/** : tests unitaires (cohortes, seuil de défaut, monotonie des classes, échelle du score, absence de chevauchement de clients, tests statistiques) ;",
   "**outputs/** : classeur de résultats agrégés (grille de score, échelle de PD, performances, tests) et résultats clés au format JSON ;",
   "**reports/** : ce rapport, ses figures et **scripts/build_report.py** qui le régénère à partir des résultats."])
P("Reproduction : placer base_SNI.xlsx dans le dossier data/, puis pip install -e \".[dev]\", pytest et exécution du notebook (quelques minutes). Les graines sont fixées. Le fichier de données "
  "n'est pas versionné ; les notations par client sont exportées dans un dossier privé ignoré par Git.")

doc.core_properties.title = "Système de Notation Interne (SNI) – modèle de PD à un an"
doc.core_properties.author = "Rayen Sebei"
doc.save(REP / "Rapport_SNI_PD.docx")
print("DOCX écrit :", REP / "Rapport_SNI_PD.docx")
if shutil.which("soffice"):
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(REP), str(REP / "Rapport_SNI_PD.docx")], check=True, capture_output=True)
    print("PDF écrit :", REP / "Rapport_SNI_PD.pdf")
