"""
test_model.py — Robustness tests for the retrained model (model.pkl).

Covers: individual prediction, batch prediction, missing features
(must median-impute, NOT become arbitrary zero), invalid input,
boundary values, unseen records (held-out test split — never trained
on), and feature-ordering identity between training and inference.

Synthetic rows here are ONLY for software stress-testing (does the
code crash? does validation reject garbage?). They are NEVER used as
clinical-accuracy evidence.

Run from ~/workspace/shecares/backend/:
    .venv/bin/python test_model.py
Exit code 0 = all checks passed.
"""
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

sys.path.insert(0, ".")
from model_inference import FEATURES, build_frame, predict_batch, predict_one

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")


def base_payload(**over):
    p = {"age": 29, "bmi": 24.2, "cycle_regularity": 0,
         "bleed_duration_days": 5, "weight_gain": 0, "hair_growth": 0,
         "skin_darkening": 0, "hair_loss": 0, "pimples": 0,
         "fast_food": 0, "exercise_regular": 1}
    p.update(over)
    return p


def main():
    model = joblib.load("model.pkl")
    print(f"Loaded model.pkl: {type(model.named_steps['model']).__name__} "
          f"pipeline, steps={[s for s, _ in model.steps]}")

    print("\n1. Individual prediction")
    low = predict_one(base_payload())
    high = predict_one(base_payload(
        cycle_regularity=1, weight_gain=1, hair_growth=1,
        skin_darkening=1, pimples=1, fast_food=1, exercise_regular=0))
    print(f"   low-risk profile -> {low}")
    print(f"   high-risk profile -> {high}")
    check("low-risk prob < high-risk prob",
          low["pcos_probability"] < high["pcos_probability"])
    check("probabilities in [0,1]",
          0 <= low["pcos_probability"] <= 1
          and 0 <= high["pcos_probability"] <= 1)

    print("\n2. Batch prediction (order preserved, 3 rows)")
    batch = predict_batch([base_payload(), base_payload(weight_gain=1,
                          hair_growth=1, skin_darkening=1), base_payload(age=45)])
    check("batch returns 3 results in order", len(batch) == 3
          and batch[1]["pcos_probability"] > batch[0]["pcos_probability"],
          str([b["pcos_probability"] for b in batch]))

    print("\n3. Missing features — must NOT become arbitrary zero")
    # (a) missing BMI + hair_loss: pipeline median-imputes (BMI median 24.0)
    miss = predict_one(base_payload(bmi=None, hair_loss=None))
    median_filled = predict_one(base_payload(bmi=24.0, hair_loss=0))
    check("missing BMI/hair_loss == median-filled prediction",
          miss["pcos_probability"] == median_filled["pcos_probability"],
          f"missing={miss['pcos_probability']} median-filled="
          f"{median_filled['pcos_probability']}")
    # (b) missing BMI must NOT equal BMI=0 prediction (0 is not a real BMI
    # and is outside the valid range, so it is rejected; compare instead
    # against an explicit low-BMI value to show they differ)
    low_bmi = predict_one(base_payload(bmi=15.0))
    check("missing BMI differs from a real low BMI value",
          miss["pcos_probability"] != low_bmi["pcos_probability"])
    # (c) every feature missing at once still returns a prediction
    # (all-median profile) instead of crashing
    all_missing = predict_one({f: None for f in FEATURES})
    check("all features missing -> all-median prediction, no crash",
          0 <= all_missing["pcos_probability"] <= 1,
          str(all_missing))

    print("\n4. Invalid input — must raise ValueError, never silently score")
    bad_cases = {
        "age=-5": base_payload(age=-5),
        "age='abc'": base_payload(age="abc"),
        "bmi=0": base_payload(bmi=0),
        "bmi=200": base_payload(bmi=200),
        "bleed_duration_days=0": base_payload(bleed_duration_days=0),
        "weight_gain=2": base_payload(weight_gain=2),
        "hair_loss='maybe'": base_payload(hair_loss="maybe"),
        "age=NaN": base_payload(age=float("nan")),
    }
    for name, payload in bad_cases.items():
        try:
            predict_one(payload)
            check(f"reject {name}", False, "(no error raised!)")
        except ValueError as e:
            check(f"reject {name}", True, f"({e})")
        except Exception as e:  # noqa: BLE001 — any other error is a failure
            check(f"reject {name}", False, f"(wrong error: {type(e).__name__})")
    # Accepted equivalents
    check("accept yes/no strings for binary fields",
          predict_one(base_payload(weight_gain="yes",
                                   hair_growth="no"))["pcos_probability"]
          == predict_one(base_payload(weight_gain=1,
                                      hair_growth=0))["pcos_probability"])

    print("\n5. Boundary values")
    edges = {
        "youngest age 13": base_payload(age=13),
        "oldest age 60": base_payload(age=60),
        "BMI 12.0": base_payload(bmi=12.0),
        "BMI 60.0": base_payload(bmi=60.0),
        "bleed 1 day": base_payload(bleed_duration_days=1),
        "bleed 15 days": base_payload(bleed_duration_days=15),
        "all binaries 0": base_payload(),
        "all binaries 1": base_payload(
            cycle_regularity=1, weight_gain=1, hair_growth=1,
            skin_darkening=1, hair_loss=1, pimples=1, fast_food=1,
            exercise_regular=1),
    }
    for name, payload in edges.items():
        try:
            r = predict_one(payload)
            check(f"boundary {name}", 0 <= r["pcos_probability"] <= 1,
                  f"p={r['pcos_probability']}")
        except Exception as e:  # noqa: BLE001
            check(f"boundary {name}", False, f"({type(e).__name__}: {e})")

    print("\n6. Unseen records — held-out test split (never trained on)")
    df = pd.read_csv("data/PCOS_data.csv")
    X = pd.DataFrame({
        "age": df[" Age (yrs)"], "bmi": df["BMI"],
        "cycle_regularity": df["Cycle(R/I)"].isin([4, 5]).astype(int),
        "bleed_duration_days": df["Cycle length(days)"].replace(0, np.nan),
        "weight_gain": df["Weight gain(Y/N)"],
        "hair_growth": df["hair growth(Y/N)"],
        "skin_darkening": df["Skin darkening (Y/N)"],
        "hair_loss": df["Hair loss(Y/N)"],
        "pimples": df["Pimples(Y/N)"],
        "fast_food": df["Fast food (Y/N)"],
        "exercise_regular": df["Reg.Exercise(Y/N)"]})[FEATURES]
    y = df["PCOS (Y/N)"].astype(int)
    _, X_test, _, y_test = train_test_split(
        X, y, test_size=0.20, stratify=y, random_state=42)
    preds = model.predict(X_test)
    acc = float((preds == y_test.values).mean())
    print(f"   held-out test accuracy via raw pipeline: {acc:.3f} "
          f"(n={len(X_test)})")
    check("unseen-record accuracy matches training report (0.872)",
          abs(acc - 0.872) < 0.005, f"got {acc:.3f}")
    # Same rows through the production helper must agree exactly.
    helper_preds = [predict_one(row.to_dict())["predicted_pcos"]
                    for _, row in X_test.head(20).iterrows()]
    check("production helper agrees with raw pipeline on 20 unseen rows",
          helper_preds == list(preds[:20]))

    print("\n7. Feature ordering — training vs inference")
    frame = build_frame(base_payload())
    check("build_frame column order == FEATURES",
          list(frame.columns) == FEATURES, str(list(frame.columns)))
    arr_ordered = frame[FEATURES].to_numpy()
    p_frame = float(model.predict_proba(frame)[0, 1])
    p_array = float(model.predict_proba(arr_ordered)[0, 1])
    check("DataFrame vs ndarray (same order) give identical probability",
          p_frame == p_array, f"{p_frame} vs {p_array}")
    # Shuffled-column DataFrame, reindexed to FEATURES, must agree.
    shuffled = frame[FEATURES[::-1]][FEATURES]
    p_shuf = float(model.predict_proba(shuffled)[0, 1])
    check("shuffled-then-reindexed frame gives identical probability",
          p_frame == p_shuf)
    # Deliberately wrong order (no reindex) must NOT silently agree:
    # feed the reversed array and confirm the probability changes
    # (proves order matters and our canonical order is load-bearing).
    p_wrong = float(model.predict_proba(frame[FEATURES[::-1]].to_numpy())[0, 1])
    check("reversed feature order changes the prediction (order matters)",
          p_wrong != p_frame, f"correct={p_frame} reversed={p_wrong}")
    check("pipeline was trained on named features (feature_names_in_)",
          list(model.named_steps["imputer"].feature_names_in_) == FEATURES)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed: {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
