# SheCare AI — PCOS model retraining report (real data)

Date: 2026-11-24 · Author: subagent (gube) · Status: **retrained, tested,
not deployed** — the live Vercel site is untouched and still serves the
old rule-based model.

## TL;DR

- **Real dataset obtained and verified:** Kaggle PCOS dataset (Prasoon
  Kottarathil, 2020), 541 patients, 177 PCOS (32.7%). Licence CC BY-NC-SA 4.0.
- **Baseline (old API on real data):** 76.7% accuracy on a stratified
  n=120 sample (rule score correlates r = 0.54 with the true label;
  r = 0.61 on all 541). The old rule is a weak screener: at the
  Moderate+ cut-off it catches ~80–86% of PCOS cases but with only
  ~59–61% precision (≈40% of its alarms are false).
- **New model: Logistic Regression** (median-imputer → scaler → LR
  pipeline), picked over Random Forest, Gradient Boosting, XGBoost and a
  calibrated GB on balanced criteria — **not accuracy alone**.
  Held-out test (n=109, 36 PCOS): **accuracy 0.872, precision 0.844,
  recall 0.750, F1 0.794, ROC-AUC 0.882, PR-AUC 0.804, Brier 0.116**,
  confusion [[TN 68, FP 5], [FN 9, TP 27]].
- **11 questionnaire-only features** (see FEATURES.md). Lab/ultrasound
  values were deliberately excluded (not user-answerable; follicle counts
  are near-diagnostic proxies, r = 0.60/0.65).
- **30/30 robustness tests pass** (`test_model.py`): individual, batch,
  missing-feature (median-imputed, never zero), invalid-input, boundary,
  unseen-record, and feature-ordering checks.
- **⚠️ Wiring still needed:** `model.pkl` now expects 11 features but
  `app.py` still sends the old 8. Until `/predict` is updated to use
  `model_inference.predict_one()` (see FEATURES.md), the app falls back
  to rule-only scoring — verified safe by a Flask smoke test. Nothing
  was deployed; the old simulated model is preserved as
  `model_old_simulated.pkl`.

---

## 1. Dataset

### 1.1 Source, verification, licence

- Original: Kaggle, "Polycystic ovary syndrome (PCOS)" by Prasoon
  Kottarathil (2020), collected from 10 hospitals in Kerala, India —
  https://www.kaggle.com/datasets/prasoonkottarathil/polycystic-ovary-syndrome-pcos
- Kaggle download needs login/API auth, which was not available, so the
  file was fetched from a public GitHub mirror of the same Kaggle file:
  https://github.com/ashna-verma/PCOS-Detection-System
  (`PCOS_data_without_infertility.xlsx`, sheet `Full_new`).
- **Verification (2026-11-24):** 541 rows × 45 columns; label column
  `PCOS (Y/N)` present: 0 = 364 (67.3%), 1 = 177 (32.7%) — exactly the
  published figures. Full column list and quirks: `data/SOURCE.md`.
- **Licence (verified on the Kaggle page 2026-11-24): CC BY-NC-SA 4.0**
  (non-commercial, share-alike, attribution). The author asks for the
  citation: Kottarathil, Prasoon. "Polycystic ovary syndrome (PCOS)",
  Kaggle, 2020. SheCare AI is a non-commercial student/hackathon
  project, so this use fits the NC term; **any commercial reuse would
  need a different data source or permission**.
- Files: `backend/data/PCOS_data_without_infertility.xlsx` (as
  downloaded), `backend/data/PCOS_data.csv` (the `Full_new` sheet
  exported, values unchanged), `backend/data/SOURCE.md`.

### 1.2 Dataset audit

| Check | Result |
|---|---|
| Rows / columns | 541 × 45 (incl. `Sl. No`, `Patient File No.`, junk `Unnamed: 44`) |
| Target | `PCOS (Y/N)`: 177 positive (32.7%), 364 negative — moderate imbalance, handled with stratified splits + PR-AUC/recall reporting (no resampling) |
| Exact duplicate rows | 0 |
| Duplicate Patient File No. / Sl. No. | 0 / 0 |
| Missing values | Only 2 cells in the whole file: `Marraige Status (Yrs)` (1), `Fast food (Y/N)` (1). `Unnamed: 44` is empty except 2 stray cells — dropped. In the 11 model features: 1 missing bleed value, 1 missing fast-food value — both median-imputed by the pipeline |
| Coding quirks | `Cycle(R/I)`: 2 = Regular (390), 4 = Irregular (150), 5 = 1 row (treated as irregular). `Cycle length(days)` is 0–12, median 5 — **bleed duration, not inter-period cycle length**; 1 row has 0 days (implausible → treated as missing). `AMH` has 1 non-numeric cell; `II beta-HCG` is stored as text — both excluded anyway. BMI min 12.4 (7 rows < 15, possibly data-entry noise; kept, median-imputation is robust to it) |
| Label inconsistencies | None provable — there is no second ground truth to check against. Overlap is expected, not error: 10 PCOS rows have zero of the 5 symptom flags, 6 non-PCOS rows have all 5, and 82/177 PCOS patients have regular cycles. The label is a clinical diagnosis, not a function of these questionnaire symptoms, so a questionnaire model cannot — and should not — reach 100% |
| Feature–label correlations (questionnaire) | skin_darkening 0.48, hair_growth 0.47, weight_gain 0.44, cycle_regularity 0.40, fast_food 0.38, pimples 0.29, BMI 0.20, hair_loss 0.17, bleed_duration −0.18, age −0.17, exercise_regular 0.07 |

### 1.3 Leakage audit — excluded features and why

| Excluded | Why |
|---|---|
| Follicle No. (L/R) — r = 0.60 / 0.65 with the label; Avg. follicle size; Endometrium (mm) | Ultrasound findings. Follicle count is a Rotterdam-criteria diagnostic input — including it would leak the diagnosis into a screening questionnaire, and a user cannot answer it |
| FSH, LH, FSH/LH, TSH, AMH, PRL, Vit D3, PRG, RBS, beta-HCG (I & II) | Lab blood tests; not questionnaire-collectable (their univariate correlations here are ~0 anyway) |
| Hb, BP systolic/diastolic, pulse, respiratory rate, blood group | Clinical measurements, not questionnaire answers |
| Hip/waist, waist:hip ratio (r = 0.01) | Body measurements with no signal in this data; not asked |
| Marriage status, pregnant, abortions | Not PCOS-symptom questions; pregnancy status is out of scope for this screening form |
| Sl. No., Patient File No., Unnamed: 44 | Identifiers / junk |

Result: **11 user-answerable features** (FEATURES.md). No lab value is
used, even optionally — the model must work from a form alone.

---

## 2. Baseline — old API on real data

Method: `backend/baseline_test.py`. Local Flask backend (old
`model.pkl`, rule + simulated model) on port 5001; stratified random
sample n=120 (39 PCOS / 81 non-PCOS, seed 42), plus the full 541 for
context. `user_id` was `demo-baseline-*`, so no Supabase writes were
made. Mapping (documented in the script):

| Dataset → `/predict` input | Mapping |
|---|---|
| `Cycle(R/I)` → `irregular_periods` | 1 if Irregular (4/5), else 0 |
| `Cycle(R/I)` → `cycle_length` | 45 if irregular, 28 if regular — the file has no true inter-period length, so regularity drives the >35-day rule instead of the raw 0–12 bleed value |
| (no column) → `pain_level` | 1 for every row — **the dataset has no pain measure** |
| `Weight gain(Y/N)` → `weight_gain`; `Pimples(Y/N)` → `acne` (no separate acne column); `hair growth(Y/N)` → `hair_growth`; `Skin darkening (Y/N)` → `skin_darkening`; `Fast food (Y/N)` → `fast_food` | direct 0/1 |

### Results

| Sample | Score–label r | Mean score PCOS / non-PCOS | Cut-off | Accuracy | Precision | Recall | F1 | Confusion [[TN FP],[FN TP]] |
|---|---|---|---|---|---|---|---|---|
| n=120 (stratified) | 0.542 | 6.31 / 2.22 | risk ≥ 1 (Mod/High) | 0.767 | 0.608 | 0.795 | 0.689 | [[61, 20], [8, 31]] |
| n=120 | — | — | risk = 2 (High only) | 0.767 | 0.720 | 0.462 | 0.562 | [[74, 7], [21, 18]] |
| n=541 (full) | 0.613 | 7.42 / 2.67 | risk ≥ 1 | 0.758 | 0.588 | 0.864 | 0.700 | [[257, 107], [24, 153]] |
| n=541 (full) | — | — | risk = 2 | 0.802 | 0.757 | 0.582 | 0.658 | [[331, 33], [74, 103]] |

Reading: the rule score does carry signal (r ≈ 0.54–0.61), but as a
classifier it is blunt — at the Moderate+ cut-off ~40% of its alarms are
false positives, and at the High-only cut-off it misses ~42–54% of true
PCOS cases. Note the baseline is slightly flattered/deflated by the
mapping gaps (no pain data; cycle length derived from regularity), so
treat it as an approximate, honest baseline — not a precise benchmark.

---

## 3. Retraining

Script: `backend/train_real_model.py` (reproducible; the old
`train_model.py` is left untouched as the historical simulated-data
script). Environment: `backend/.venv` (pandas, openpyxl and xgboost
were installed into it for this task; the shipped winner needs only
scikit-learn/joblib at inference — see §3.4).

- **Features:** the 11 in FEATURES.md, canonical order
  `age, bmi, cycle_regularity, bleed_duration_days, weight_gain,
  hair_growth, skin_darkening, hair_loss, pimples, fast_food,
  exercise_regular`.
- **Missing values:** `SimpleImputer(strategy='median')` inside each
  pipeline. A missing answer becomes the training median — never an
  arbitrary zero.
- **Splits:** stratified train 60% (n=324, 106 PCOS) / validation 20%
  (n=108, 35 PCOS) / test 20% (n=109, 36 PCOS), seed 42. Test was
  touched once, for final evaluation only.
- **Cross-validation:** 5-fold stratified CV on the train split for
  every model (accuracy + ROC-AUC).
- **Models:** Logistic Regression (scaled), Random Forest (300 trees),
  Gradient Boosting, XGBoost (300 trees), CalibratedClassifierCV
  (sigmoid, cv=3) over Gradient Boosting. XGBoost installed fine
  (3.4.1) after working around a full `/tmp` (pip `TMPDIR` pointed at
  `~/tmp-pip`).

### 3.1 Full comparison

**Cross-validation (train split, 5-fold)**

| Model | CV accuracy | CV ROC-AUC |
|---|---|---|
| Logistic Regression | 0.812 ± 0.081 | 0.846 |
| Random Forest | 0.818 ± 0.080 | 0.835 |
| Gradient Boosting | 0.747 ± 0.080 | 0.804 |
| XGBoost | 0.772 ± 0.086 | 0.814 |
| Calibrated GB (sigmoid) | 0.756 ± 0.056 | 0.819 |

**Validation (n=108) — used for selection**

| Model | Acc | Prec | Rec | Spec | F1 | ROC-AUC | PR-AUC | Brier | CM [[TN FP],[FN TP]] |
|---|---|---|---|---|---|---|---|---|---|
| Logistic Regression | 0.898 | 0.816 | **0.886** | 0.904 | **0.849** | 0.923 | 0.843 | **0.095** | [[66, 7], [4, 31]] |
| Random Forest | 0.861 | 0.794 | 0.771 | 0.904 | 0.783 | **0.932** | **0.868** | 0.101 | [[66, 7], [8, 27]] |
| Gradient Boosting | 0.833 | 0.743 | 0.743 | 0.877 | 0.743 | 0.924 | 0.849 | 0.110 | [[64, 9], [9, 26]] |
| XGBoost | 0.824 | 0.750 | 0.686 | 0.890 | 0.716 | 0.921 | 0.845 | 0.110 | [[65, 8], [11, 24]] |
| Calibrated GB | 0.806 | 0.769 | 0.571 | 0.918 | 0.656 | 0.930 | 0.854 | 0.115 | [[67, 6], [15, 20]] |

**Test (n=109, held out) — confirmation**

| Model | Acc | Prec | Rec | Spec | F1 | ROC-AUC | PR-AUC | Brier | CM [[TN FP],[FN TP]] |
|---|---|---|---|---|---|---|---|---|---|
| Logistic Regression | 0.872 | 0.844 | 0.750 | 0.932 | 0.794 | 0.882 | 0.804 | 0.116 | [[68, 5], [9, 27]] |
| Random Forest | 0.853 | 0.812 | 0.722 | 0.918 | 0.765 | 0.907 | 0.822 | 0.114 | [[67, 6], [10, 26]] |
| Gradient Boosting | 0.826 | 0.793 | 0.639 | 0.918 | 0.708 | 0.891 | 0.766 | 0.128 | [[67, 6], [13, 23]] |
| XGBoost | 0.872 | 0.844 | 0.750 | 0.932 | 0.794 | **0.898** | **0.829** | **0.110** | [[68, 5], [9, 27]] |
| Calibrated GB | 0.826 | 0.840 | 0.583 | 0.945 | 0.689 | 0.889 | 0.768 | 0.133 | [[69, 4], [15, 21]] |

### 3.2 Winner and justification — Logistic Regression

Selection score on validation (accuracy deliberately excluded):
`F1 + recall + ROC-AUC + PR-AUC − Brier` → LR 3.406, RF 3.253,
GB 3.149, XGBoost 3.058, Calibrated GB 2.896.

Why LR, not accuracy alone:
- **Best validation profile where it matters:** highest F1 (0.849) and
  recall (0.886, only 4 false negatives in 35 PCOS cases), and the best
  calibration (Brier 0.095). In a screening tool a missed case (FN) is
  the costly error, and a probability the user can trust matters more
  than a ranking score.
- **Test confirms it:** tied-best test F1 (0.794) and recall (0.750)
  with XGBoost, second-best Brier. XGBoost edges it on test ROC-AUC
  (0.898 vs 0.882) and PR-AUC (0.829 vs 0.804), but was clearly worse
  on validation (F1 0.716, recall 0.686) — picking XGBoost on test
  numbers alone would be test-set shopping.
- **Random Forest** has the best validation ROC/PR-AUC but lower recall
  and F1 than LR on both val and test.
- **Calibrated GB is the cautionary result:** sigmoid calibration did
  NOT improve calibration here (Brier 0.115 val / 0.133 test, worse
  than plain LR) and collapsed recall to 0.571/0.583 — calibration
  pushed probabilities down and the 0.5 threshold then missed cases.
  Calibration is not a free win; it was measured and rejected.
- **Simplicity bonus:** LR is interpretable (coefficients below),
  deterministic, and needs no xgboost at inference time.

Honest caveat: LR's recall drops from 0.886 (val) to 0.750 (test).
With only 35–36 positive cases per split, recall has ≈ ±0.07 sampling
noise, so part of that gap is noise; the Youden-optimal threshold on
validation is 0.49 ≈ 0.5, so no threshold change is warranted. The
model trades some recall for far better precision than the old rule
(0.844 vs ~0.59): on test it raises 5 false alarms vs the old rule's
~20-per-120, while missing 9 of 36 cases vs the old rule's 8 of 39 at
the Moderate+ cut-off. Net: similar recall, ~3× fewer false alarms,
and a calibrated probability instead of a fixed 20/62/85% band.

### 3.3 What the winner learned

Permutation importance on the test set (mean accuracy drop when a
feature is shuffled): hair_growth 0.062, weight_gain 0.055,
skin_darkening 0.052, fast_food 0.027, cycle_regularity 0.026,
pimples 0.024, age 0.013, bleed_duration_days 0.003, bmi 0.003,
hair_loss 0.000, exercise_regular −0.003.

Standardised logistic coefficients (per 1-SD change; intercept −1.095):
weight_gain +0.65, hair_growth +0.64, skin_darkening +0.55,
cycle_regularity +0.49, age −0.48, bleed_duration_days −0.38,
pimples +0.23, fast_food +0.22, exercise_regular +0.17, bmi −0.16,
hair_loss −0.02. Notes: BMI's marginal signal (r = 0.20) is absorbed
by weight_gain/hair_growth once adjusted — it is kept because it is
cheap to collect and harmless, not because it drives the model.
Exercise has a small *positive* coefficient despite being "healthy" —
likely confounding in this clinic sample (women with symptoms may
exercise more); the model barely uses it (importance ≈ 0).

### 3.4 Artefacts

- `backend/model.pkl` — winner pipeline (imputer → scaler → Logistic
  Regression). **Not plug-compatible with the current app.py** (see §5).
- `backend/model_old_simulated.pkl` — the previous model, backed up
  before retraining (byte-identical copy of the old `model.pkl`).
- `backend/model_meta.json` — winner, features, splits, test/val
  metrics, permutation importance, missing-value strategy.
- `backend/training_results.json` — full per-model numbers behind this
  report (machine-readable).
- `backend/train_real_model.py` — training script (re-run to reproduce).
- `backend/model_inference.py` — validated inference helper + contract
  for wiring into app.py.
- `backend/test_model.py` — robustness tests (30 checks, all passing).
- `backend/baseline_test.py` — baseline script (re-run with the old
  model restored if the baseline ever needs repeating).
- `backend/FEATURES.md` — exact feature list + JSON names for the
  questionnaire wiring.
- `backend/data/SOURCE.md`, `PCOS_data.csv`,
  `PCOS_data_without_infertility.xlsx` — dataset + provenance.

---

## 4. Robustness tests (`test_model.py`, 30/30 pass)

Run: `cd backend && .venv/bin/python test_model.py` — exit 0.

| Area | What was tested | Result |
|---|---|---|
| Individual | Low-risk profile p=0.072 vs high-risk profile p=0.953 | PASS — ordering and [0,1] range correct |
| Batch | 3-row batch, order preserved | PASS — [0.072, 0.810, 0.018] |
| Missing features | BMI + hair_loss = null | PASS — identical to the median-filled prediction (p=0.0729); differs from a real low BMI (15.0); all-11-missing still returns a prediction (p=0.079, all-median profile) instead of crashing. **Missing never becomes zero.** |
| Invalid input | age −5 / "abc" / NaN, BMI 0 / 200, bleed 0 days, weight_gain 2, hair_loss "maybe" | PASS — all raise `ValueError` with a clear message; nothing is silently scored. "yes"/"no" strings accepted and equal to 1/0 |
| Boundary values | age 13 / 60, BMI 12.0 / 60.0, bleed 1 / 15 days, all binaries 0 (p=0.072) / all 1 (p=0.967) | PASS — all return valid probabilities |
| Unseen records | Held-out test split (n=109, never trained on) through the raw pipeline and through `predict_one()` | PASS — accuracy 0.872, exactly matching the training report; helper agrees with the raw pipeline on 20/20 rows |
| Feature ordering | DataFrame vs ndarray (same order); shuffled-then-reindexed frame; reversed order; `feature_names_in_` | PASS — identical probabilities when order is canonical; **reversed order changes the prediction drastically (0.072 → 1.000)**, proving order is load-bearing and the canonical order in FEATURES.md / `model_inference.py` must be respected |

---

## 5. Flask smoke test — new model + old app.py (2026-11-24)

Started the local backend with the **new** `model.pkl` (port 5001) and
called the unchanged `/predict` with the old 8-feature payloads:

- Health check: `model_loaded: true`.
- High-risk payload → `risk 2, "High Risk", 85%, score 12` with the full
  `reasons`/`suggestion`/`explanation` shape intact.
- Low-risk payload → `risk 0, "Low Risk", 20%, score 0`, same shape.
- No errors/tracebacks in the server log.

Interpretation: as designed, app.py's `try/except` catches the
feature-count mismatch and falls back to rule-only scoring, so the new
model is safely dormant until `/predict` is rewired — but it is also
**not live**: the new model contributes nothing until the next agent
wires the 11 features via `model_inference.predict_one()` (FEATURES.md
§Wiring). The rule-fallback-when-model-missing path was not modified
and still works. Server stopped afterwards. (A separate Flask server
on port 5000 was already running when this work finished; it was not
started by this task and was left untouched.)

---

## 6. Synthetic data — scope statement

No synthetic data was used in training or in any accuracy claim in this
report. Synthetic rows appear only in `test_model.py` §1/§2/§5 (made-up
low/high/boundary profiles) to stress-test the software — do they crash,
do they validate, do probabilities stay in range. Those checks say
nothing about clinical accuracy and must never be quoted as such.

## 7. Limitations (read before wiring this in)

1. **Small, single-source data:** 541 patients from 10 hospitals in one
   Indian state (Kerala), ages 20–48, collected 2020. Generalisation to
   other populations/ages is unproven; treat output as a screening
   estimate, never a diagnosis.
2. **No pain data:** the dataset has no pain measure, so the model
   cannot use `pain_level`. Pain stays rule-only (FEATURES.md).
3. **No true cycle length:** the file's "cycle length" is bleed duration.
   The questionnaire should ask regularity + bleed days, not a 28-day
   cycle length, for the model features.
4. **Small test set:** n=109 (36 positives) — test metrics carry
   roughly ±5–8 points of sampling noise. A larger/external validation
   set would be needed before any clinical claim.
5. **Self-reported symptoms:** all model inputs are self-reported
   yes/no answers; the model inherits any reporting bias in the data.
6. **Class balance:** 32.7% PCOS prevalence in this clinic sample is
   far above population prevalence (~5–10%) — the model's probability
   is calibrated to this sample, not to the general population.
7. **CC BY-NC-SA 4.0:** non-commercial use only; keep the citation
   (Kottarathil 2020) wherever the dataset/model is described.

## 8. Reproduce

```bash
cd ~/workspace/shecares/backend
.venv/bin/python train_real_model.py   # retrains, overwrites model.pkl
.venv/bin/python test_model.py        # 30 robustness checks
.venv/bin/python baseline_test.py     # needs the OLD model.pkl restored
                                       # + local server on port 5001
```

## 9. Next steps (for the parent agent, not done here)

1. Wire the 11 features into `app.py` `/predict` via
   `model_inference.predict_one()` (FEATURES.md §Wiring) and add the
   new questions (age, weight/height, regularity, bleed days, hair
   loss, pimples, exercise) to the frontend Analyze form; keep
   `pain_level` and `cycle_length` as rule-only inputs or retire them
   deliberately.
2. Decide the risk mapping from `pcos_probability` to the existing
   Low/Moderate/High bands (0.5 threshold now; consider showing the
   probability itself).
3. Re-run the baseline script against the *wired* endpoint on the real
   data to confirm end-to-end improvement.
4. Do NOT deploy until (1)–(3) are done and the user approves.
