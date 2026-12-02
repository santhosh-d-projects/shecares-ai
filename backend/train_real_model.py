"""
train_real_model.py — Retrain SheCare's model on the REAL Kaggle PCOS data.

Replaces the old train_model.py approach (800 SIMULATED samples labelled by
the same rule the app already implements — that model added nothing).
This script trains on 541 real patients (Kaggle / Prasoon Kottarathil,
CC BY-NC-SA 4.0; see data/SOURCE.md), using ONLY features a questionnaire
can collect. Lab / ultrasound columns are deliberately excluded (see
EXCLUDED_FEATURES below) — they are not user-answerable and follicle
counts are near-diagnostic proxies (r = 0.60/0.65 with the label).

Run from ~/workspace/shecares/backend/:
    .venv/bin/python train_real_model.py
Writes: model.pkl (winner pipeline), model_meta.json, TRAINING_REPORT.md.
The old simulated model is preserved as model_old_simulated.pkl (backed up
before this script first ran) — this script never overwrites that file.

Design
------
- 11 questionnaire features (FEATURES, canonical order — see FEATURES.md).
- Missing values -> median imputation INSIDE the sklearn Pipeline
  (SimpleImputer(strategy='median')). A missing answer is NEVER coded as
  an arbitrary zero; it becomes the training-set median.
- Splits: stratified train 60% / validation 20% / test 20% (seed 42).
  Test is touched once, only for final evaluation of each candidate.
  5-fold stratified CV is run on the train split for every model.
- Candidates: Logistic Regression, Random Forest, Gradient Boosting,
  XGBoost, CalibratedClassifierCV(sigmoid) over Gradient Boosting.
- Winner is picked on BALANCED criteria (not accuracy alone): validation
  F1 + recall (false negatives are the costly error in screening) +
  ROC-AUC + PR-AUC + calibration (Brier score). Test metrics are reported
  for every model so the choice is auditable.
- Synthetic data is NOT used anywhere in this script. (Synthetic rows are
  only used in test_model.py for software stress-testing, never as
  clinical-accuracy evidence.)
"""
import json
import os
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score,
                             brier_score_loss, confusion_matrix, f1_score,
                             precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    from xgboost import XGBClassifier
    HAS_XGB = True
except ImportError:
    HAS_XGB = False
    print("[note] xgboost not installed — XGBoost candidate will be skipped.")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "PCOS_data.csv")
RANDOM_STATE = 42

# Canonical model features, in order. JSON names are the same strings.
FEATURES = [
    "age",                  # Age (yrs)
    "bmi",                  # BMI (from Weight/Height; user gives weight+height)
    "cycle_regularity",     # 0 = regular cycles, 1 = irregular (Cycle(R/I): 2->0, 4/5->1)
    "bleed_duration_days",  # Cycle length(days) in the file = days of bleeding
    "weight_gain",          # Weight gain(Y/N)
    "hair_growth",          # hair growth(Y/N) — hirsutism
    "skin_darkening",       # Skin darkening (Y/N)
    "hair_loss",            # Hair loss(Y/N)
    "pimples",              # Pimples(Y/N)
    "fast_food",            # Fast food (Y/N)
    "exercise_regular",     # Reg.Exercise(Y/N) — 1 = exercises regularly
]

RAW_TO_FEATURE = {
    " Age (yrs)": "age",
    "BMI": "bmi",
    "Cycle length(days)": "bleed_duration_days",
    "Weight gain(Y/N)": "weight_gain",
    "hair growth(Y/N)": "hair_growth",
    "Skin darkening (Y/N)": "skin_darkening",
    "Hair loss(Y/N)": "hair_loss",
    "Pimples(Y/N)": "pimples",
    "Fast food (Y/N)": "fast_food",
    "Reg.Exercise(Y/N)": "exercise_regular",
}

EXCLUDED_FEATURES = {
    # Lab / hormone values — not questionnaire-collectable.
    "FSH(mIU/mL), LH(mIU/mL), FSH/LH, TSH (mIU/L), AMH(ng/mL), PRL(ng/mL), "
    "Vit D3 (ng/mL), PRG(ng/mL), RBS(mg/dl), beta-HCG (I & II)":
        "lab blood tests; a user cannot answer these in a form",
    # Ultrasound — not questionnaire-collectable AND near-diagnostic.
    "Follicle No. (L/R) (r=0.60/0.65 with label), Avg. F size (L/R), "
    "Endometrium (mm)":
        "ultrasound findings; follicle counts are Rotterdam-criteria "
        "diagnostic proxies — including them would leak the diagnosis "
        "into a screening questionnaire",
    # Other clinical measures / identifiers / demographics not usable.
    "Hb(g/dl), BP Systolic/Diastolic, Pulse rate, RR, Blood Group":
        "clinical measurements, not questionnaire answers",
    "Hip/Waist inches, Waist:Hip Ratio (r=0.01)":
        "body measurements with no signal in this data; not asked",
    "Marraige Status (Yrs), Pregnant(Y/N), No. of aborptions":
        "not PCOS-symptom questions; pregnancy status is out of scope "
        "for this screening form",
    "Sl. No, Patient File No., Unnamed: 44":
        "identifiers / junk column",
}


def load_features():
    """Load the real CSV and build the 11-feature questionnaire frame."""
    raw = pd.read_csv(DATA)
    df = pd.DataFrame()
    for raw_col, feat in RAW_TO_FEATURE.items():
        df[feat] = pd.to_numeric(raw[raw_col], errors="coerce")
    # Cycle regularity: file codes 2 = Regular, 4 = Irregular, 5 = 1 row
    # (treated as irregular). 0 = regular, 1 = irregular.
    df["cycle_regularity"] = raw["Cycle(R/I)"].isin([4, 5]).astype(int)
    # Bleed duration 0 days is implausible (1 row) — treat as missing so
    # the pipeline imputes the median instead of learning from a 0.
    df.loc[df["bleed_duration_days"] == 0, "bleed_duration_days"] = np.nan
    df = df[FEATURES]  # canonical order
    y = raw["PCOS (Y/N)"].astype(int)
    return df, y, raw


def make_models():
    gb = GradientBoostingClassifier(
        n_estimators=200, learning_rate=0.05, max_depth=3,
        random_state=RANDOM_STATE)
    models = {
        "Logistic Regression": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("model", LogisticRegression(max_iter=1000,
                                         random_state=RANDOM_STATE)),
        ]),
        "Random Forest": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", RandomForestClassifier(
                n_estimators=300, random_state=RANDOM_STATE, n_jobs=-1)),
        ]),
        "Gradient Boosting": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", GradientBoostingClassifier(
                n_estimators=200, learning_rate=0.05, max_depth=3,
                random_state=RANDOM_STATE)),
        ]),
        "Calibrated GB (sigmoid)": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", CalibratedClassifierCV(gb, method="sigmoid", cv=3)),
        ]),
    }
    if HAS_XGB:
        models["XGBoost"] = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("model", XGBClassifier(
                n_estimators=300, learning_rate=0.05, max_depth=3,
                subsample=0.9, colsample_bytree=0.9, eval_metric="logloss",
                random_state=RANDOM_STATE, n_jobs=-1)),
        ])
    return models


def evaluate(model, X, y):
    """Full metric set for one fitted model on one split."""
    pred = model.predict(X)
    proba = model.predict_proba(X)[:, 1]
    tn, fp, fn, tp = confusion_matrix(y, pred).ravel()
    return {
        "accuracy": accuracy_score(y, pred),
        "precision": precision_score(y, pred, zero_division=0),
        "recall": recall_score(y, pred, zero_division=0),
        "specificity": tn / (tn + fp) if (tn + fp) else 0.0,
        "f1": f1_score(y, pred, zero_division=0),
        "roc_auc": roc_auc_score(y, proba),
        "pr_auc": average_precision_score(y, proba),
        "brier": brier_score_loss(y, proba),
        "confusion": [[int(tn), int(fp)], [int(fn), int(tp)]],
        "fn": int(fn), "fp": int(fp), "tp": int(tp), "tn": int(tn),
    }


def fmt(m):
    return (f"acc={m['accuracy']:.3f} prec={m['precision']:.3f} "
            f"rec={m['recall']:.3f} spec={m['specificity']:.3f} "
            f"F1={m['f1']:.3f} ROC-AUC={m['roc_auc']:.3f} "
            f"PR-AUC={m['pr_auc']:.3f} Brier={m['brier']:.3f} "
            f"CM=[[TN {m['tn']} FP {m['fp']}],[FN {m['fn']} TP {m['tp']}]]")


def main():
    warnings.filterwarnings("ignore")
    X, y, raw = load_features()
    print(f"Dataset: {len(X)} rows, {int(y.sum())} PCOS ({y.mean():.1%}), "
          f"{int((1 - y).sum())} non-PCOS; features: {FEATURES}")
    print(f"Missing values in model features:\n{X.isna().sum().to_string()}")

    X_temp, X_test, y_temp, y_test = train_test_split(
        X, y, test_size=0.20, stratify=y, random_state=RANDOM_STATE)
    X_train, X_val, y_train, y_val = train_test_split(
        X_temp, y_temp, test_size=0.25, stratify=y_temp,
        random_state=RANDOM_STATE)  # 60/20/20 overall
    print(f"Splits (stratified, seed 42): train={len(X_train)} "
          f"(PCOS {int(y_train.sum())}), val={len(X_val)} "
          f"(PCOS {int(y_val.sum())}), test={len(X_test)} "
          f"(PCOS {int(y_test.sum())})")

    models = make_models()
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=RANDOM_STATE)
    results = {}
    for name, model in models.items():
        cv_scores = cross_val_score(model, X_train, y_train, cv=cv,
                                    scoring="accuracy", n_jobs=-1)
        cv_auc = cross_val_score(model, X_train, y_train, cv=cv,
                                 scoring="roc_auc", n_jobs=-1)
        model.fit(X_train, y_train)
        val_m = evaluate(model, X_val, y_val)
        test_m = evaluate(model, X_test, y_test)
        results[name] = {"cv_acc_mean": float(cv_scores.mean()),
                         "cv_acc_std": float(cv_scores.std()),
                         "cv_auc_mean": float(cv_auc.mean()),
                         "val": val_m, "test": test_m,
                         "model": model}
        print(f"\n{name}: CV acc={cv_scores.mean():.3f}±{cv_scores.std():.3f} "
              f"CV ROC-AUC={cv_auc.mean():.3f}")
        print(f"  VAL : {fmt(val_m)}")
        print(f"  TEST: {fmt(test_m)}")

    # Winner: balanced criteria on VALIDATION (test is confirmation only).
    # Score = F1 + recall + ROC-AUC + PR-AUC - Brier, all on validation.
    # Recall is deliberately in there twice over (via F1 and directly)
    # because a missed PCOS case (false negative) is the costly error
    # in a screening tool; accuracy is NOT part of the score.
    def select_score(m):
        return (m["f1"] + m["recall"] + m["roc_auc"] + m["pr_auc"]
                - m["brier"])
    ranked = sorted(results, key=lambda n: select_score(results[n]["val"]),
                    reverse=True)
    winner = ranked[0]
    print("\nValidation ranking (balanced score = F1+recall+ROC-AUC+PR-AUC-Brier):")
    for n in ranked:
        print(f"  {n}: {select_score(results[n]['val']):.3f} "
              f"(val F1={results[n]['val']['f1']:.3f}, "
              f"recall={results[n]['val']['recall']:.3f}, "
              f"test F1={results[n]['test']['f1']:.3f}, "
              f"test recall={results[n]['test']['recall']:.3f})")
    print(f"\nWINNER: {winner}")

    winner_model = results[winner]["model"]
    # Permutation importance of the winner on the test set (model-agnostic).
    from sklearn.inspection import permutation_importance
    perm = permutation_importance(winner_model, X_test, y_test,
                                  n_repeats=10, random_state=RANDOM_STATE,
                                  n_jobs=-1)
    perm_imp = sorted(zip(FEATURES, perm.importances_mean),
                      key=lambda t: -t[1])
    print("\nWinner permutation importance (test set, mean drop in accuracy):")
    for feat, imp in perm_imp:
        print(f"  {feat}: {imp:.4f}")

    # Save winner pipeline + metadata. (model_old_simulated.pkl already
    # backed up; this overwrites model.pkl with the real-data model.)
    joblib.dump(winner_model, os.path.join(HERE, "model.pkl"))
    meta = {
        "model_type": winner,
        "trained_on": "real Kaggle PCOS data (541 rows), 2026-11-24",
        "features": FEATURES,
        "feature_order": FEATURES,
        "splits": {"train": len(X_train), "val": len(X_val),
                   "test": len(X_test), "seed": RANDOM_STATE},
        "winner_test_metrics": {k: v for k, v in results[winner]["test"].items()},
        "winner_val_metrics": {k: v for k, v in results[winner]["val"].items()},
        "all_models_cv_accuracy": {
            n: {"mean": results[n]["cv_acc_mean"], "std": results[n]["cv_acc_std"]}
            for n in results},
        "permutation_importance_test": [
            {"feature": f, "importance": float(i)} for f, i in perm_imp],
        "missing_value_strategy": "median imputation inside the pipeline "
                                  "(SimpleImputer(strategy='median')); "
                                  "missing is never coded as zero",
        "note": "Risk output is a screening estimate, NOT a diagnosis. "
                "app.py must be updated to send these 11 features "
                "(see FEATURES.md); the old 8-feature call falls back "
                "to rule-based scoring.",
    }
    with open(os.path.join(HERE, "model_meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    print("\nSaved model.pkl (winner pipeline) + model_meta.json")

    # Persist everything needed for the report.
    report_data = {
        "winner": winner,
        "ranked": ranked,
        "select_scores": {n: select_score(results[n]["val"]) for n in results},
        "results": {n: {"cv_acc_mean": results[n]["cv_acc_mean"],
                        "cv_acc_std": results[n]["cv_acc_std"],
                        "cv_auc_mean": results[n]["cv_auc_mean"],
                        "val": results[n]["val"],
                        "test": results[n]["test"]} for n in results},
        "perm_imp": [(f, float(i)) for f, i in perm_imp],
        "n_train": len(X_train), "n_val": len(X_val), "n_test": len(X_test),
        "n_pcos_train": int(y_train.sum()), "n_pcos_val": int(y_val.sum()),
        "n_pcos_test": int(y_test.sum()),
        "missing": {c: int(X[c].isna().sum()) for c in FEATURES},
        "has_xgb": HAS_XGB,
    }
    with open(os.path.join(HERE, "training_results.json"), "w") as f:
        json.dump(report_data, f, indent=2)
    print("Saved training_results.json (inputs for TRAINING_REPORT.md)")


if __name__ == "__main__":
    main()
