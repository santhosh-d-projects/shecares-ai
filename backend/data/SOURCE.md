# PCOS dataset — source

## Source
- Original: Kaggle dataset "Polycystic Ovary Syndrome (PCOS)" by Prasoon Kottarathil
  (https://www.kaggle.com/datasets/prasoonkottarathil/polycystic-ovary-syndrome-pcos),
  collected from 10 hospitals in Kerala, India.
- Kaggle requires login/API auth, which was not available here, so the file was
  fetched from a public GitHub mirror of the same Kaggle file:
  https://github.com/ashna-verma/PCOS-Detection-System
  (raw file: https://raw.githubusercontent.com/ashna-verma/PCOS-Detection-System/main/PCOS_data_without_infertility.xlsx)
- Downloaded 2026-11-24. No Kaggle account or credentials were used.

## Files in this folder
- `PCOS_data_without_infertility.xlsx` — original mirror file as downloaded.
  Sheet `Instructions` (20 rows, how-to notes) + sheet `Full_new` (the data).
- `PCOS_data.csv` — the `Full_new` sheet exported to CSV (no values changed).

## Verification (2026-11-24)
- Rows: **541 patients** (matches the published Kaggle dataset size).
- Columns: **45** (incl. `Sl. No`, `Patient File No.`, `Unnamed: 44` junk column).
- Label column: `PCOS (Y/N)` — 0 = no PCOS: 364 (67.3%), 1 = PCOS: 177 (32.7%).
  This matches the published figures (177/541 PCOS).
- Missing values: only `Marraige Status (Yrs)` (1 row) and `Fast food (Y/N)`
  (1 row); `Unnamed: 44` is empty except 2 stray cells — dropped in training.

## Columns (as in the file)
Sl. No, Patient File No., PCOS (Y/N), Age (yrs), Weight (Kg), Height(Cm),
BMI, Blood Group, Pulse rate(bpm), RR (breaths/min), Hb(g/dl), Cycle(R/I),
Cycle length(days), Marraige Status (Yrs), Pregnant(Y/N), No. of aborptions,
I beta-HCG(mIU/mL), II beta-HCG(mIU/mL), FSH(mIU/mL), LH(mIU/mL), FSH/LH,
Hip(inch), Waist(inch), Waist:Hip Ratio, TSH (mIU/L), AMH(ng/mL), PRL(ng/mL),
Vit D3 (ng/mL), PRG(ng/mL), RBS(mg/dl), Weight gain(Y/N), hair growth(Y/N),
Skin darkening (Y/N), Hair loss(Y/N), Pimples(Y/N), Fast food (Y/N),
Reg.Exercise(Y/N), BP _Systolic (mmHg), BP _Diastolic (mmHg),
Follicle No. (L), Follicle No. (R), Avg. F size (L) (mm), Avg. F size (R) (mm),
Endometrium (mm).

## Known quirks (important for the model)
- `Cycle(R/I)` is coded 2 = Regular, 4 = Irregular (1 row coded 5, treated as
  irregular). It is the single strongest questionnaire predictor (r = 0.40).
- `Cycle length(days)` values are 0–12 (median 5). This is **bleed duration in
  days, not the inter-period cycle length** (~28 days) that SheCare's
  `/predict` expects — do NOT feed it raw as `cycle_length`. See
  `baseline_test.py` for how the baseline mapped it.
- No pain column exists in this dataset (pain_level is unavailable).
- `Pimples(Y/N)` is the closest match for the app's `acne` input; there is no
  separate acne column.
- Lab/ultrasound columns (FSH, LH, AMH, TSH, follicle counts, endometrium)
  exist but are deliberately NOT used by the retrained questionnaire model —
  a user cannot answer them in a form. See TRAINING_REPORT.md.

## Licence / use
Public research dataset, de-identified (patient file numbers only). Used here
for a risk-awareness screening model only — output is NOT a diagnosis.
- Kaggle licence (verified on the Kaggle dataset page, 2026-11-24):
  **CC BY-NC-SA 4.0** (non-commercial, share-alike, attribution required).
  The author asks users to cite: Kottarathil, Prasoon. "Polycystic ovary
  syndrome (PCOS)", Kaggle, 2020.
- Implication: SheCare AI is a non-commercial student/hackathon project, so
  this use fits the NC term; any commercial reuse would need a different
  data source or permission. Keep the citation in TRAINING_REPORT.md.
