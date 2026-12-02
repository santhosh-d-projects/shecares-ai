"""
model_inference.py — Production-style inference for the retrained model.

This is the contract the next agent should use when wiring the new model
into app.py /predict (see FEATURES.md). It is NOT yet called by app.py:
app.py still builds the OLD 8-feature vector, so with the new 11-feature
model.pkl its model.predict() call raises (feature-count mismatch) and
app.py falls back to rule-based scoring (its existing try/except). That
fallback is intentional and safe — but the new model only takes effect
once /predict is updated to call predict_one() here.

Rules enforced here:
- FEATURES order is canonical and fixed (FEATURES list). Every call builds
  a DataFrame with exactly these columns, in this order — the same order
  the pipeline was trained on.
- Missing values are passed through as NaN. The saved pipeline contains
  SimpleImputer(strategy='median'), so a missing answer becomes the
  training median — NEVER an arbitrary zero.
- Out-of-range / wrong-type inputs raise ValueError instead of silently
  producing a prediction. Ranges come from the training data
  (age 20-48, BMI 12.4-38.9, bleed 1-12 days) widened to plausible
  questionnaire limits so real users are not rejected for edge values.
- Binary fields accept 0/1, True/False, "yes"/"no", "y"/"n".
"""
import json
import os

import joblib
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(HERE, "model.pkl")

# Canonical feature order — MUST match train_real_model.py FEATURES.
FEATURES = [
    "age",
    "bmi",
    "cycle_regularity",
    "bleed_duration_days",
    "weight_gain",
    "hair_growth",
    "skin_darkening",
    "hair_loss",
    "pimples",
    "fast_food",
    "exercise_regular",
]

# (low, high) plausible questionnaire ranges. Values outside raise.
RANGES = {
    "age": (13, 60),
    "bmi": (12.0, 60.0),
    "bleed_duration_days": (1, 15),
}
BINARY_FEATURES = [
    "cycle_regularity", "weight_gain", "hair_growth", "skin_darkening",
    "hair_loss", "pimples", "fast_food", "exercise_regular",
]

_model = None


def load_model():
    global _model
    if _model is None:
        _model = joblib.load(MODEL_PATH)
    return _model


def _coerce_binary(name, value):
    if value is None:
        return np.nan
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        if value in (0, 1):
            return int(value)
        raise ValueError(f"{name} must be 0 or 1, got {value!r}")
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "yes", "y", "true"):
            return 1
        if v in ("0", "no", "n", "false"):
            return 0
    raise ValueError(f"{name} must be 0/1 or yes/no, got {value!r}")


def _coerce_numeric(name, value):
    if value is None:
        return np.nan
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if not np.isfinite(v):
        raise ValueError(f"{name} must be finite, got {value!r}")
    lo, hi = RANGES[name]
    if not (lo <= v <= hi):
        raise ValueError(f"{name}={v} outside plausible range {lo}-{hi}")
    return v


def build_frame(payload):
    """Validate one questionnaire payload and return a 1-row DataFrame
    with columns in canonical FEATURES order. Missing keys -> NaN
    (median-imputed by the pipeline, never zero-filled)."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict of feature name -> value")
    row = {}
    for feat in FEATURES:
        value = payload.get(feat)
        if feat in BINARY_FEATURES:
            row[feat] = _coerce_binary(feat, value)
        else:
            row[feat] = _coerce_numeric(feat, value)
    return pd.DataFrame([row], columns=FEATURES)


def predict_one(payload):
    """Return {'pcos_probability', 'predicted_pcos', 'features_used'} for
    one questionnaire payload. predicted_pcos uses threshold 0.5."""
    model = load_model()
    frame = build_frame(payload)
    proba = float(model.predict_proba(frame)[0, 1])
    return {
        "pcos_probability": round(proba, 4),
        "predicted_pcos": int(proba >= 0.5),
        "features_used": FEATURES,
    }


def predict_batch(payloads):
    """Same as predict_one, for a list of payload dicts. Returns a list
    of dicts in the same order. One bad row raises ValueError (fail
    loudly — never silently score a malformed row)."""
    return [predict_one(p) for p in payloads]


if __name__ == "__main__":
    print(json.dumps(predict_one({
        "age": 29, "bmi": 26.5, "cycle_regularity": 1,
        "bleed_duration_days": 4, "weight_gain": 1, "hair_growth": 1,
        "skin_darkening": 1, "hair_loss": 0, "pimples": 1,
        "fast_food": 1, "exercise_regular": 0,
    }), indent=2))
