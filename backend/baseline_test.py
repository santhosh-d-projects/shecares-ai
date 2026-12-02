"""
baseline_test.py — Baseline test of the CURRENT SheCare /predict API
(rule-based + old simulated-data model) against the REAL Kaggle PCOS data.

Run AFTER starting the local backend, e.g.:
    cd ~/workspace/shecares/backend
    PORT=5001 .venv/bin/python app.py &
    .venv/bin/python baseline_test.py
    (then stop the server)

Uses user_id "demo-baseline-..." so app.py skips Supabase writes
(it only writes health_records for non-demo user_ids).

MAPPING — real dataset row -> the 8 current /predict inputs
------------------------------------------------------------
Dataset column                  -> /predict input        Notes
Cycle(R/I): 2=Regular, 4/5=Irr. -> irregular_periods      1 if Irregular else 0
Cycle(R/I)                       -> cycle_length           45 if Irregular, 28 if Regular.
                                                        The dataset has NO true
                                                        inter-period cycle length:
                                                        "Cycle length(days)" is
                                                        0-12 (median 5) = bleed
                                                        duration, NOT a ~28-day
                                                        cycle. Feeding it raw
                                                        would never trigger the
                                                        >35-day rule, so cycle
                                                        length is derived from
                                                        regularity instead.
(no column)                      -> pain_level             1 for every row. The
                                                        dataset has no pain
                                                        measure — documented gap.
Weight gain(Y/N)                 -> weight_gain            direct 0/1
Pimples(Y/N)                     -> acne                   closest match; dataset
                                                        has no separate acne col
hair growth(Y/N)                 -> hair_growth            direct 0/1
Skin darkening (Y/N)             -> skin_darkening         direct 0/1
Fast food (Y/N)                  -> fast_food              direct 0/1 (1 missing
                                                        row -> 0)

The API returns risk 0=Low / 1=Moderate / 2=High. For binary accuracy vs the
true PCOS (Y/N) label we report BOTH cut-offs:
  (a) predicted PCOS if risk >= 1 (Moderate or High)
  (b) predicted PCOS if risk == 2 (High only)
Plus: Pearson correlation of the rule `score` (0-13) with the true label,
and accuracy of the score alone at its own bands.
"""
import json
import urllib.request

import numpy as np
import pandas as pd
from sklearn.metrics import (accuracy_score, confusion_matrix,
                             precision_score, recall_score, f1_score)

API = "http://127.0.0.1:5001/predict"
DATA = "data/PCOS_data.csv"


def row_to_payload(row, i):
    irregular = 1 if int(row["Cycle(R/I)"]) in (4, 5) else 0
    return {
        "user_id": f"demo-baseline-{i}",
        "cycle_length": 45 if irregular else 28,
        "pain_level": 1,  # no pain column in dataset
        "irregular_periods": irregular,
        "weight_gain": int(row["Weight gain(Y/N)"]),
        "acne": int(row["Pimples(Y/N)"]),
        "hair_growth": int(row["hair growth(Y/N)"]),
        "skin_darkening": int(row["Skin darkening (Y/N)"]),
        "fast_food": int(row["Fast food (Y/N)"]) if pd.notna(row["Fast food (Y/N)"]) else 0,
    }


def call_predict(payload):
    req = urllib.request.Request(
        API, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def evaluate(df, label):
    y_true, risks, scores = [], [], []
    for i, (_, row) in enumerate(df.iterrows()):
        out = call_predict(row_to_payload(row, i))
        y_true.append(int(row["PCOS (Y/N)"]))
        risks.append(int(out["risk"]))
        scores.append(int(out["score"]))
    y_true = np.array(y_true)
    risks = np.array(risks)
    scores = np.array(scores)
    print(f"\n===== BASELINE — {label} (n={len(df)}, "
          f"PCOS={int(y_true.sum())}, non-PCOS={int((1 - y_true).sum())}) =====")
    print(f"Rule-score correlation with true label (Pearson r): "
          f"{np.corrcoef(scores, y_true)[0, 1]:.3f}")
    print(f"Mean rule score: PCOS={scores[y_true == 1].mean():.2f}  "
          f"non-PCOS={scores[y_true == 0].mean():.2f}")
    print(f"Risk distribution: Low={(risks == 0).sum()}  "
          f"Moderate={(risks == 1).sum()}  High={(risks == 2).sum()}")
    print(f"Risk by true label — PCOS rows: "
          f"Low={(risks[y_true == 1] == 0).sum()}, "
          f"Mod={(risks[y_true == 1] == 1).sum()}, "
          f"High={(risks[y_true == 1] == 2).sum()}")
    print(f"Risk by true label — non-PCOS rows: "
          f"Low={(risks[y_true == 0] == 0).sum()}, "
          f"Mod={(risks[y_true == 0] == 1).sum()}, "
          f"High={(risks[y_true == 0] == 2).sum()}")
    for name, y_pred in [("risk>=1 (Mod/High) -> PCOS", (risks >= 1).astype(int)),
                         ("risk==2 (High only) -> PCOS", (risks == 2).astype(int))]:
        cm = confusion_matrix(y_true, y_pred)
        print(f"\n-- {name} --")
        print(f"  accuracy={accuracy_score(y_true, y_pred):.3f}  "
              f"precision={precision_score(y_true, y_pred, zero_division=0):.3f}  "
              f"recall={recall_score(y_true, y_pred, zero_division=0):.3f}  "
              f"F1={f1_score(y_true, y_pred, zero_division=0):.3f}")
        print(f"  confusion [[TN FP],[FN TP]] =\n{cm}")
    return y_true, risks, scores


def main():
    df = pd.read_csv(DATA)
    # Stratified random sample, n=120, seed 42 (proportional: ~39 PCOS / ~81 non)
    rng = np.random.RandomState(42)
    idx = []
    for label, group in df.groupby("PCOS (Y/N)"):
        k = int(round(len(group) / len(df) * 120))
        idx.extend(rng.choice(group.index, size=k, replace=False).tolist())
    sample = df.loc[sorted(idx)].reset_index(drop=True)
    print(f"Sampled n={len(sample)}: PCOS={int(sample['PCOS (Y/N)'].sum())}, "
          f"non-PCOS={int((1 - sample['PCOS (Y/N)']).sum())}")
    evaluate(sample, "stratified sample n=120")
    evaluate(df, "FULL dataset n=541 (context)")


if __name__ == "__main__":
    main()
