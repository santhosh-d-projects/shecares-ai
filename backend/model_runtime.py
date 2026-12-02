"""model_runtime.py — pure-numpy inference for the retrained LR model.

The sklearn Pipeline (median imputer -> StandardScaler -> Logistic
Regression) in backend/model.pkl is mathematically just:
  p = sigmoid((impute(x) - mean) / scale . coef + intercept)
Its parameters were extracted once into backend/model_params.json
(2.4 KB model.pkl -> ~1 KB JSON). This module loads ONLY that JSON
and numpy, so the Vercel serverless function needs NO scikit-learn,
scipy or pandas at inference time (those would add ~100+ MB and blow
the 50 MB function limit). Equivalence with the sklearn pipeline is
verified by backend/test_model_runtime.py (max |dp| must be < 1e-9).

Validation rules mirror backend/model_inference.py exactly: missing
values -> NaN -> training median (never zero); out-of-range or
wrong-type inputs raise ValueError; binary fields accept 0/1, bool,
"yes"/"no".
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PARAMS_PATH = os.path.join(HERE, "model_params.json")

FEATURES = [
    "age", "bmi", "cycle_regularity", "bleed_duration_days",
    "weight_gain", "hair_growth", "skin_darkening", "hair_loss",
    "pimples", "fast_food", "exercise_regular",
]
RANGES = {"age": (13, 60), "bmi": (12.0, 60.0),
          "bleed_duration_days": (1, 15)}
BINARY_FEATURES = [
    "cycle_regularity", "weight_gain", "hair_growth", "skin_darkening",
    "hair_loss", "pimples", "fast_food", "exercise_regular",
]

_params = None


def load_params():
    global _params
    if _params is None:
        with open(PARAMS_PATH) as f:
            _params = json.load(f)
    return _params


def _coerce_binary(name, value):
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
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
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite, got {value!r}")
    lo, hi = RANGES[name]
    if not (lo <= v <= hi):
        raise ValueError(f"{name}={v} outside plausible range {lo}-{hi}")
    return v


def predict_one(payload):
    """Return {'pcos_probability', 'predicted_pcos', 'features_used'}.

    Missing keys -> None -> training median. Raises ValueError on
    invalid input. Pure Python (no numpy needed at call time, but
    numpy is available); uses math only.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict of feature name -> value")
    p = load_params()
    medians, means, scales, coef = (p["medians"], p["means"],
                                    p["scales"], p["coef"])
    logit = p["intercept"]
    for i, feat in enumerate(FEATURES):
        raw = payload.get(feat)
        if feat in BINARY_FEATURES:
            v = _coerce_binary(feat, raw)
        else:
            v = _coerce_numeric(feat, raw)
        if v is None:
            v = medians[i]
        z = (v - means[i]) / scales[i]
        logit += coef[i] * z
    prob = 1.0 / (1.0 + math.exp(-logit)) if logit >= 0 else \
        math.exp(logit) / (1.0 + math.exp(logit))
    return {
        "pcos_probability": round(prob, 4),
        "predicted_pcos": int(prob >= p.get("threshold", 0.5)),
        "features_used": list(FEATURES),
    }
