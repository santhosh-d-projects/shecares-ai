"""Equivalence check: model_runtime (pure numpy/JSON) vs model_inference (sklearn pipeline).
Must agree to <1e-9 on every row, incl. missing values. Also checks the
real-dataset rows used for the live accuracy check."""
import sys
sys.path.insert(0, '.')
from model_runtime import predict_one as rt_predict
from model_inference import predict_one as sk_predict
import pandas as pd

rows = [
  {"age":29,"bmi":26.5,"cycle_regularity":1,"bleed_duration_days":4,"weight_gain":1,"hair_growth":1,"skin_darkening":1,"hair_loss":0,"pimples":1,"fast_food":1,"exercise_regular":0},
  {"age":22,"bmi":19.0,"cycle_regularity":0,"bleed_duration_days":5,"weight_gain":0,"hair_growth":0,"skin_darkening":0,"hair_loss":0,"pimples":0,"fast_food":0,"exercise_regular":1},
  {"age":None,"bmi":None,"cycle_regularity":None,"bleed_duration_days":None,"weight_gain":None,"hair_growth":None,"skin_darkening":None,"hair_loss":None,"pimples":None,"fast_food":None,"exercise_regular":None},
  {"age":45,"bmi":38.0,"cycle_regularity":1,"bleed_duration_days":8,"weight_gain":1,"hair_growth":1,"skin_darkening":1,"hair_loss":1,"pimples":1,"fast_food":1,"exercise_regular":0},
  {"age":13,"bmi":12.0,"cycle_regularity":0,"bleed_duration_days":1,"weight_gain":0,"hair_growth":0,"skin_darkening":0,"hair_loss":0,"pimples":0,"fast_food":0,"exercise_regular":0},
]
# + 20 real dataset rows
df = pd.read_csv('data/PCOS_data.csv'); df.columns = [c.strip() for c in df.columns]
def row_of(r):
    return {"age": float(r['Age (yrs)']), "bmi": float(r['BMI']),
      "cycle_regularity": 1 if r['Cycle(R/I)'] in (4,5) else 0,
      "bleed_duration_days": float(r['Cycle length(days)']) if 1 <= float(r['Cycle length(days)']) <= 15 else None,
      "weight_gain": int(r['Weight gain(Y/N)']), "hair_growth": int(r['hair growth(Y/N)']),
      "skin_darkening": int(r['Skin darkening (Y/N)']), "hair_loss": int(r['Hair loss(Y/N)']),
      "pimples": int(r['Pimples(Y/N)']), "fast_food": int(r['Fast food (Y/N)']),
      "exercise_regular": int(r['Reg.Exercise(Y/N)'])}
sample = df.sample(20, random_state=7)
for _, r in sample.iterrows():
    rows.append(row_of(r))
maxdiff = 0.0
for i, row in enumerate(rows):
    a = sk_predict(row)["pcos_probability"]; b = rt_predict(row)["pcos_probability"]
    maxdiff = max(maxdiff, abs(a-b))
    assert abs(a-b) < 1e-9, (i, a, b)
    assert sk_predict(row)["predicted_pcos"] == rt_predict(row)["predicted_pcos"]
print(f"EQUIVALENCE OK: {len(rows)} rows, max |dp| = {maxdiff:.2e}")
# invalid inputs raise
for bad in ({"age": -5}, {"age": "abc"}, {"bmi": 0}, {"weight_gain": 2}, {"bleed_duration_days": 0}):
    base = dict(rows[0]); base.update(bad)
    try:
        rt_predict(base); raise SystemExit(f"FAIL: no raise for {bad}")
    except ValueError:
        pass
print("INVALID-INPUT OK: all raise ValueError")
