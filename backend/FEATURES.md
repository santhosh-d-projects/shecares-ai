# SheCare AI — Model input features (retrained model, 2026-11-24)

The new `model.pkl` is a scikit-learn **Pipeline** (median imputer → scaler →
Logistic Regression) trained on the real Kaggle PCOS data (541 patients).
It expects **exactly these 11 features, in this order**. The old 8-feature
`/predict` call is NOT compatible — see "Wiring" below.

## Feature list (canonical order — do not reorder)

| # | JSON field | Type | Questionnaire question (suggested wording) | Dataset source |
|---|-----------|------|---------------------------------------------|----------------|
| 1 | `age` | number, 13–60 | "Your age (years)" | `Age (yrs)` |
| 2 | `bmi` | number, 12.0–60.0 | Ask weight (kg) + height (cm); backend computes `bmi = kg / (m^2)`. Do NOT ask the user for BMI directly. | `BMI` (from `Weight (Kg)` / `Height(Cm)`) |
| 3 | `cycle_regularity` | 0 / 1 | "Are your periods regular?" 0 = regular, 1 = irregular | `Cycle(R/I)`: 2 → 0, 4/5 → 1 |
| 4 | `bleed_duration_days` | number, 1–15 | "How many days does your bleeding usually last?" | `Cycle length(days)` — **this is bleed duration, NOT the ~28-day cycle length**. The old `cycle_length` field meant something else; do not reuse it for this feature. |
| 5 | `weight_gain` | 0 / 1 | "Have you had unexplained weight gain?" | `Weight gain(Y/N)` |
| 6 | `hair_growth` | 0 / 1 | "Excess hair growth on face/body?" | `hair growth(Y/N)` |
| 7 | `skin_darkening` | 0 / 1 | "Dark patches / skin darkening (e.g. neck, underarms)?" | `Skin darkening (Y/N)` |
| 8 | `hair_loss` | 0 / 1 | "Noticeable hair loss / thinning?" | `Hair loss(Y/N)` |
| 9 | `pimples` | 0 / 1 | "Frequent pimples / acne?" | `Pimples(Y/N)` |
| 10 | `fast_food` | 0 / 1 | "Do you eat fast food regularly?" | `Fast food (Y/N)` |
| 11 | `exercise_regular` | 0 / 1 | "Do you exercise regularly?" 1 = yes | `Reg.Exercise(Y/N)` |

Binary fields also accept `true`/`false` and `"yes"`/`"no"` (see
`model_inference.py`).

## Example request body (for the new model)

```json
{
  "age": 29,
  "bmi": 26.5,
  "cycle_regularity": 1,
  "bleed_duration_days": 4,
  "weight_gain": 1,
  "hair_growth": 1,
  "skin_darkening": 1,
  "hair_loss": 0,
  "pimples": 1,
  "fast_food": 1,
  "exercise_regular": 0
}
```

Example output of `model_inference.predict_one()`:

```json
{"pcos_probability": 0.9595, "predicted_pcos": 1, "features_used": ["age", "bmi", "cycle_regularity", "bleed_duration_days", "weight_gain", "hair_growth", "skin_darkening", "hair_loss", "pimples", "fast_food", "exercise_regular"]}
```

Threshold is 0.5. The probability is a **screening estimate, not a
diagnosis**.

## Missing answers

- A missing/blank answer must be sent as `null` (or omitted) — **never as
  0**. `model_inference.build_frame()` passes it through as NaN and the
  pipeline's median imputer fills the training median
  (age 31, BMI 24.0, bleed 5 days, binaries 0 — except pimples 0.5).
- `test_model.py` verifies: missing BMI + hair_loss gives exactly the
  median-filled prediction, and missing BMI is NOT the same as BMI = 0
  (BMI 0 is rejected as invalid).

## Invalid input

`model_inference.py` raises `ValueError` (no silent prediction) for:
age outside 13–60, BMI outside 12.0–60.0, bleed duration outside 1–15,
binary values other than 0/1/yes/no, non-numeric values, NaN/inf.

## Fields that are NOT model features

- `pain_level` — the dataset has **no pain column**, so the model cannot
  use it. Keep it as a **rule-layer only** input in app.py (it already
  contributes to the rule score). Do not feed it to the model.
- `cycle_length` (old field, ~28-day inter-period length) — the dataset
  has no such column. The old field's ">35 days" rule cannot be learned
  from this data. If the questionnaire still asks inter-period length,
  keep it rule-only, or replace the question with `cycle_regularity` +
  `bleed_duration_days` above.
- Lab / ultrasound values (FSH, LH, AMH, TSH, follicle counts,
  endometrium, …) — deliberately excluded; see TRAINING_REPORT.md
  (leakage / not questionnaire-collectable).

## Wiring (for the next agent — NOT done in this task)

1. In `app.py` `/predict`, build the 11-feature payload above (compute
   BMI from weight + height) and call
   `model_inference.predict_one(payload)`.
2. Combine with the existing rule score the same way as today
   (`risk = max(rule_risk, model_risk)`), keeping the response shape
   (`risk, risk_label, risk_percent, score, reasons, suggestion,
   explanation`) unchanged.
3. Keep the rule-based fallback when `model.pkl` is missing (that code
   path in app.py was not touched by this task).
4. **Until step 1 is done, the new model is dormant**: app.py passes an
   8-feature vector, the pipeline raises a feature-count error, and
   app.py's existing try/except falls back to rule-only scoring.
   Verified by a Flask smoke test on 2026-11-24 (see TRAINING_REPORT.md).
   The live Vercel site is unaffected (nothing was deployed).
