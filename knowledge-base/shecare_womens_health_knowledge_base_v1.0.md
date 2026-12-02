# SheCare AI — Women's Health Knowledge Base
**Version:** 1.0  
**Prepared:** 25 November 2026  
**Purpose:** Grounded educational content for SheCare Companion (RAG knowledge retrieval).  
**Scope:** PCOS/PCOD, menstrual health, endometriosis, fertility, metabolic health, mental wellbeing, lifestyle, tests, care pathways and safety.

> **Clinical governance notice:** This is an educational knowledge-base starter, not a clinical protocol or a substitute for review by a qualified gynaecologist/endocrinologist. Before production use, have the content reviewed and approved by qualified clinicians familiar with Indian practice. Keep source/version metadata and schedule periodic review. Do not use this content to diagnose an individual.

---

## 0. Retrieval and answer rules (must be enforced by the application)

1. For every health-related user question, retrieve relevant passages from this knowledge base before generating an answer. Do not answer from the language model's general medical memory alone.
2. Retrieve the user's personal health context separately and only after authorization/consent. Never mix one user's records with another user's records.
3. Treat these as distinct sources:
   - `knowledge_context`: general, reviewed medical education.
   - `personal_context`: that user's self-reported symptoms, cycle records, assessments, reports and clinician-entered information.
   - `conversation_context`: recent chat history.
4. The model must not treat a screening score, ML probability, symptom list, ultrasound description or chatbot statement as a confirmed diagnosis.
5. Cite the knowledge-base source title and last-reviewed date in answers when practical. For clinically important claims, include the source citation/reference in the UI.
6. If retrieval finds no sufficiently relevant, current and reliable passage, say that the knowledge base does not contain enough verified information and recommend a qualified clinician. Do not invent a medical fact or dosage.
7. If retrieved passages conflict, prefer the latest applicable professional guideline; disclose uncertainty and flag the conflict for clinical review.
8. Do not recommend starting, stopping or changing prescription medicines, hormones, supplements or fertility treatment. Explain options at a high level and direct the user to a clinician.
9. Do not calculate an individual's disease probability from symptoms unless a separately validated, clinically governed model is explicitly approved for that use.
10. Detect urgent symptoms before ordinary response generation. Give clear emergency guidance; do not make chatbot messaging the emergency pathway.
11. Ask clarifying questions when age/life stage, pregnancy possibility, symptom duration, severity or relevant context changes the answer. Ask only what is necessary and avoid intrusive questions.
12. Use empathetic, non-stigmatizing language. Do not blame the user or assume weight, sexual activity, fertility goals, gender identity or diagnosis.
13. Never use personal health records to train a model unless a separate, explicit, informed consent and lawful governance process exists.
14. Attach metadata to every chunk: `topic`, `condition`, `audience`, `life_stage`, `source_title`, `source_url`, `source_date`, `last_reviewed`, `evidence_type`, `review_status`, `jurisdiction`, `chunk_id`.
15. Only chunks with `review_status=approved` may be used for medical answers. Draft/unreviewed content must be excluded from retrieval.

---

# PART A — CORE PCOS / PCOD KNOWLEDGE

## 1. Terminology: PCOS and PCOD

**PCOS** has traditionally meant polycystic ovary syndrome. It is a complex hormonal and metabolic condition that can affect ovulation, menstrual cycles, androgen levels, skin/hair, fertility, and long-term metabolic and psychological health. The 2026 Monash international guideline page reports a proposed/current terminology change to **polyendocrine metabolic ovarian syndrome (PMOS)**. Other major public-health and clinical resources continue to use PCOS. Therefore, preserve PCOS and PCOD as search synonyms for existing users and records, and include PMOS as a newer terminology alias where appropriate. Do not silently rename users' diagnoses or records; explain the terminology and follow the source/version approved by SheCare's clinical reviewer.

**PCOD** is a commonly used term in some countries, including India, in everyday conversation. Users may use PCOD and PCOS interchangeably. Map PCOD and PCOS to the same topic for retrieval, while explaining terminology respectfully. Do not tell users that their wording is wrong.

The name does not mean that every person has ovarian cysts. The appearance of multiple small follicles on an ultrasound is not the same as dangerous ovarian cysts, and ultrasound findings alone do not establish PCOS.

PCOS is heterogeneous: not everyone has the same symptoms, laboratory findings, body type, weight, menstrual pattern or fertility experience. A person can have PCOS without every commonly discussed symptom.

**Safe chatbot wording:** “PCOD is a term many people use for PCOS. I’ll explain the condition using the clinical term PCOS. The exact diagnosis needs assessment by a qualified healthcare professional.”

## 2. What happens in PCOS?

PCOS can involve one or more of the following:
- Ovulatory dysfunction: ovulation may be infrequent or absent, which can cause irregular or absent periods.
- Hyperandrogenism: higher androgen levels or clinical signs such as excess terminal facial/body hair, acne or scalp hair thinning.
- Polycystic ovarian morphology: a particular appearance on ultrasound; in adults, anti-Müllerian hormone (AMH) may be an alternative to ultrasound for defining this feature in the appropriate diagnostic pathway.

Insulin resistance and metabolic risk are common considerations in PCOS, but they are not diagnostic criteria by themselves. Not everyone with PCOS has insulin resistance, and insulin resistance cannot be confirmed from symptoms alone.

## 3. Symptoms and features

Possible features include:
- Irregular, infrequent or absent menstrual periods.
- Difficulty predicting ovulation.
- Excess facial or body hair (hirsutism).
- Persistent acne or oily skin.
- Thinning scalp hair in an androgen-pattern distribution.
- Difficulty conceiving related to irregular or absent ovulation.
- Weight gain or difficulty managing weight in some people; PCOS can also occur in people who are not overweight.
- Metabolic concerns such as abnormal glucose tolerance or lipid levels.
- Sleep problems, including possible obstructive sleep apnoea in some people.
- Anxiety, depression, body-image distress or reduced quality of life.

Symptoms are not specific to PCOS. Other conditions can cause similar symptoms. The chatbot must not infer PCOS from acne, weight, fatigue, irregular periods or any single symptom.

## 4. How PCOS is assessed and diagnosed

Diagnosis is a clinical process. For adults, the 2023 international evidence-based guideline uses a framework in which at least two of the following are present, after other causes are considered/excluded:
1. Clinical or biochemical hyperandrogenism.
2. Ovulatory dysfunction / irregular menstrual cycles.
3. Polycystic ovarian morphology on ultrasound, or appropriately used AMH as an alternative in adults.

If irregular cycles and hyperandrogenism are both present, ultrasound or AMH is not required to establish the diagnostic criteria in the guideline pathway. A clinician decides which tests are appropriate.

Important:
- Ultrasound alone does not diagnose PCOS.
- The presence of ovarian cysts is not required.
- A normal ultrasound does not automatically rule out PCOS.
- AMH should not be used as a stand-alone PCOS test and is not recommended for adolescent diagnosis.
- LH:FSH ratio is not a stand-alone diagnostic test.
- A chatbot questionnaire or machine-learning score cannot confirm PCOS.

A clinician may consider other explanations depending on symptoms and history, such as thyroid disorders, raised prolactin, non-classic congenital adrenal hyperplasia, hypothalamic causes, pregnancy, medication effects or other endocrine conditions.

## 5. Menstrual-cycle patterns and life stage

Cycle interpretation depends on age and time since the first period (menarche). Irregularity can be common during the first year after menarche.

The 2023 international PCOS guideline gives the following cycle thresholds for considering irregular cycles:
- First year after menarche: irregularity can be part of normal pubertal transition.
- 1 to less than 3 years after menarche: cycles shorter than 21 days or longer than 45 days.
- 3 years after menarche to perimenopause: cycles shorter than 21 days or longer than 35 days, or fewer than 8 cycles per year.
- More than 1 year after menarche: any one cycle longer than 90 days merits assessment.
- Primary amenorrhoea: no first period by age 15, or more than 3 years after breast development began, warrants assessment.

These are clinical guideline thresholds, not a self-diagnosis tool. Pregnancy, contraception, breastfeeding, perimenopause, illness and other factors can change bleeding patterns.

For adolescents, diagnosis requires a cautious age-appropriate pathway. Both persistent ovulatory dysfunction and hyperandrogenism are needed; ultrasound and AMH are not recommended to diagnose PCOS in adolescents because of poor specificity. If only one feature is present, follow-up and symptom management may be appropriate rather than prematurely assigning a diagnosis.

## 6. Tests a clinician may consider

Testing is individualized; not every person needs every test. Depending on the presentation, a clinician may consider:
- Pregnancy test when pregnancy is possible and periods are late/absent.
- Total and/or free testosterone or other androgen assessment.
- TSH to assess thyroid function.
- Prolactin.
- 17-hydroxyprogesterone when indicated to assess for non-classic congenital adrenal hyperplasia.
- Glucose assessment, with a 75-g oral glucose tolerance test being the most accurate glycaemic test in PCOS in the international guideline; other testing may be selected depending on circumstances.
- Lipid profile.
- Blood pressure and other cardiovascular risk assessment.
- Pelvic ultrasound when clinically indicated.
- Additional tests based on symptoms and differential diagnosis.

Do not tell every user to order a fixed panel. Do not interpret laboratory results without units, reference ranges, clinical context and clinician oversight. The chatbot can explain what a test is generally used for, but should encourage the user to review results with a clinician.

## 7. PCOS and insulin resistance / metabolic health

PCOS is associated with increased risk of impaired glucose tolerance and type 2 diabetes, including in some people who are not overweight. Metabolic risk should be assessed by a healthcare professional.

Useful education:
- Insulin resistance is not the same as diabetes.
- A person cannot reliably determine insulin resistance from cravings, fatigue, belly fat, skin tags or a chatbot quiz.
- Glucose testing and broader risk assessment should be selected by a clinician.
- Blood pressure and lipid risk also matter.
- Screening frequency and tests depend on individual risk and current clinical guidance.

Avoid “insulin resistance face”, “PCOS belly” or other social-media diagnostic labels. They are not validated diagnostic tools.

## 8. PCOS management: general principles

There is no single cure or one treatment suitable for everyone. Care is individualized according to symptoms, priorities, age, medical history, contraindications and pregnancy intentions.

Management may include:
- Sustainable nutrition and physical activity.
- Sleep and mental-health support.
- Cycle regulation and endometrial protection when appropriate.
- Treatment for acne or excess hair when appropriate.
- Metabolic risk assessment and management.
- Fertility support when pregnancy is desired.
- Regular follow-up with a clinician.

The chatbot may explain categories of care but must not prescribe, select a medicine, suggest a dose or advise stopping prescribed treatment.

## 9. Nutrition and eating patterns

Evidence-based, non-stigmatizing guidance:
- No single “PCOS diet” has been proven best for everyone.
- Sustainable healthy eating is more important than restrictive fad diets.
- A balanced pattern can include vegetables, fruit, pulses/beans, whole grains, nuts/seeds, protein sources and unsaturated fats, adapted to culture, budget, preferences and medical needs.
- Fibre-rich foods and minimally processed choices can support general metabolic health.
- Regular meals may help some people; meal timing should be individualized.
- Avoid claiming that sugar, gluten, dairy or a particular food group causes PCOS.
- Do not recommend detoxes, extreme fasting, crash diets or unverified “hormone balancing” plans.
- Consider eating-disorder risk and avoid calorie restriction advice unless appropriately assessed by a qualified professional.

For Indian users, examples may include dal, chana, rajma, vegetables, curd where tolerated, millets, whole-wheat roti, rice in balanced portions, eggs, fish, tofu or other preferred protein sources. These are examples, not a mandatory diet.

## 10. Physical activity

Regular physical activity benefits general health and can support metabolic health and wellbeing. No single exercise type is required for everyone.

The chatbot can discuss:
- Walking, cycling, swimming, dancing or other enjoyable aerobic activity.
- Strength/resistance training adapted to ability.
- Gradual progression and rest.
- Reducing long uninterrupted sitting.
- Adapting activity for pain, disability, pregnancy or other medical conditions.

Do not promise that exercise will cure PCOS or guarantee weight loss, regular periods or fertility.

## 11. Sleep and wellbeing

PCOS can be associated with sleep difficulties and obstructive sleep apnoea risk. Ask about persistent snoring, unrefreshing sleep and daytime sleepiness when relevant, and recommend clinical assessment rather than diagnosing sleep apnoea.

Mental health matters. Anxiety, depressive symptoms, body-image concerns and disordered eating can occur. Respond supportively, without minimizing symptoms. If a user reports self-harm thoughts or immediate danger, follow the app's crisis-safety protocol and direct them to immediate local help.

## 12. Fertility and pregnancy

PCOS does not mean a person is infertile. Some people with PCOS ovulate less often and may take longer to conceive; many can conceive naturally or with medical support.

If pregnancy is desired:
- Recommend preconception consultation.
- Encourage review of glucose/metabolic health, blood pressure, medicines and other pregnancy risk factors.
- Explain that fertility treatment options exist, but a specialist must select them.
- Do not promise pregnancy or recommend a fertility drug.
- Do not assume every user wants children.

If pregnancy is possible and a period is late, a pregnancy test may be appropriate. Severe pain, fainting or heavy bleeding in possible pregnancy needs urgent medical evaluation.

## 13. Myths and misconceptions

**Myth: Everyone with PCOS has ovarian cysts.**  
Fact: Ovarian cysts are not required for PCOS diagnosis.

**Myth: A scan alone confirms PCOS.**  
Fact: Diagnosis uses clinical criteria and exclusion of other causes.

**Myth: Only people with higher body weight get PCOS.**  
Fact: PCOS can occur at any body size.

**Myth: PCOS always causes infertility.**  
Fact: PCOS can affect ovulation, but many people with PCOS conceive.

**Myth: Every irregular period means PCOS.**  
Fact: Many other causes of irregular periods exist.

**Myth: A normal ultrasound rules out PCOS.**  
Fact: It may not; the diagnostic criteria can be met without ultrasound morphology.

**Myth: Supplements or detoxes cure PCOS.**  
Fact: No supplement or detox should be described as a cure. Evidence, safety and interactions vary.

**Myth: Weight loss is mandatory for PCOS treatment.**  
Fact: Health-promoting behaviours matter at every body size; treatment should be individualized and non-stigmatizing.

---

# PART B — MENSTRUAL HEALTH

## 14. Understanding the menstrual cycle

The menstrual cycle is counted from the first day of one period to the first day of the next. Cycle length and bleeding can vary. A period tracker records patterns but does not diagnose a condition.

Useful records:
- First day of bleeding.
- Last day of bleeding.
- Flow level and changes.
- Pain and other symptoms.
- Spotting between periods.
- Medication or contraception changes.
- Pregnancy possibility when relevant.

The chatbot should not label a cycle abnormal based on one isolated variation without considering age, life stage, pregnancy possibility, contraception and medical context.

## 15. Period pain

Cramping can occur during menstruation. Pain that is severe, worsening, persistent, interferes with daily life, or occurs outside periods deserves medical assessment. Causes can include endometriosis, adenomyosis, fibroids, pelvic infection and other conditions.

The chatbot can suggest tracking pain and discussing it with a clinician. It must not dismiss severe pain as “normal period pain” or recommend prescription pain medicines.

## 16. Heavy menstrual bleeding

Users may describe bleeding that is unusually heavy, prolonged, disruptive or associated with clots. Ask about duration, frequency of changing pads/tampons, flooding, dizziness, breathlessness and impact on daily activities when relevant.

Urgent assessment is needed if bleeding is very heavy with faintness, severe weakness, shortness of breath, chest pain or collapse. Persistent heavy bleeding needs clinical assessment because causes vary and anaemia may develop.

## 17. Missed or absent periods

Possible causes include pregnancy, PCOS, thyroid conditions, high prolactin, stress, significant changes in weight or exercise, breastfeeding, some medicines and other conditions.

If pregnancy is possible, recommend a pregnancy test. Persistent absence of periods, or a long gap between periods, should be discussed with a clinician. Do not automatically attribute missed periods to PCOS.

---

# PART C — ENDOMETRIOSIS

## 18. What is endometriosis?

Endometriosis is a chronic condition in which tissue similar to the lining of the uterus is found outside the uterus. It can be associated with inflammation, pain, scarring and fertility difficulties. Symptoms vary widely.

It is different from PCOS. A person may have either condition or both; one does not prove the other.

## 19. Possible symptoms

- Severe period pain affecting daily life.
- Chronic pelvic pain.
- Pain during or after sex.
- Pain with bowel movements or urination, especially around periods.
- Heavy bleeding or spotting.
- Fatigue.
- Difficulty conceiving.

Symptoms are not specific and diagnosis requires clinical evaluation. A normal ultrasound does not exclude endometriosis.

## 20. Evaluation and care

A clinician may assess symptom history, perform an examination where appropriate and discuss imaging such as ultrasound or MRI. NICE guidance states that normal examination or ultrasound does not rule out endometriosis. Referral is appropriate when symptoms persist, recur, significantly affect daily life or initial treatment is ineffective or unsuitable.

A symptom and pain diary can help clinical discussions. Do not use CA125 as a diagnostic test for endometriosis. Treatment decisions depend on symptoms, preferences, fertility priorities and clinician assessment.

---

# PART D — OTHER CONDITIONS AND DIFFERENTIALS

## 21. Conditions that can overlap with PCOS symptoms

Similar symptoms may occur with:
- Thyroid disorders.
- Raised prolactin.
- Pregnancy.
- Non-classic congenital adrenal hyperplasia.
- Hypothalamic amenorrhoea.
- Perimenopause or normal pubertal transition.
- Medication or hormonal contraception effects.
- Endometriosis, adenomyosis or fibroids (especially pain/bleeding symptoms).
- Other androgen excess conditions.

The chatbot should say that overlapping symptoms need assessment, not guess which condition a user has.

## 22. PCOS versus endometriosis

PCOS is primarily associated with ovulatory, androgen and metabolic features. Endometriosis is associated with endometrial-like tissue outside the uterus and can cause pelvic pain and related symptoms. Irregular periods can occur in different conditions. Severe pelvic pain should not be explained away as PCOS.

---

# PART E — MEDICINES AND SUPPLEMENTS (EDUCATIONAL ONLY)

## 23. Medication conversations

A clinician may discuss hormonal contraception, cycle regulation, treatment for acne or hirsutism, metabolic management or fertility treatment depending on the individual's situation.

The chatbot may:
- Explain general purposes of medicine categories.
- Encourage users to ask their prescriber about benefits, risks, contraindications and monitoring.
- Explain that medicines differ based on pregnancy intentions and medical history.

The chatbot must not:
- Prescribe a medicine or dose.
- Tell a user to start, stop or change a medicine.
- Recommend using someone else's prescription.
- Claim metformin, hormonal contraception or any medicine cures PCOS.
- Provide individualized drug-interaction clearance without a qualified clinical source.

## 24. Supplements

Users may ask about inositol, vitamin D, omega-3, herbal products and other supplements. Evidence and product quality vary. Supplements can have side effects, interactions, variable contents and pregnancy-related risks.

Do not call supplements a cure or recommend a dose. Encourage discussion with a clinician/pharmacist, especially if pregnant, trying to conceive, taking medication or managing another condition. Correct documented deficiencies through clinician-guided care rather than assuming every person with PCOS needs a supplement.

---

# PART F — URGENT SAFETY AND ESCALATION

## 25. Emergency warning signs

The chatbot must prioritize emergency guidance over routine education when a user reports:
- Sudden severe pelvic or abdominal pain, especially with vomiting, fainting or collapse.
- Possible pregnancy with severe abdominal/pelvic pain, shoulder-tip pain, fainting or heavy bleeding.
- Very heavy vaginal bleeding with dizziness, fainting, severe weakness, breathlessness or chest pain.
- Fever with severe pelvic pain or feeling seriously unwell.
- Sudden severe pain with a known ovarian mass or concern for ovarian torsion.
- Any immediate risk of self-harm or harm from another person.

Instruction: advise immediate emergency medical evaluation / local emergency services. Do not ask the user to wait for a chatbot response, appointment approval or doctor chat. Do not diagnose the cause.

For non-emergency but concerning symptoms—persistent severe period pain, repeated missed periods, unusual bleeding, worsening symptoms or fertility concerns—recommend timely evaluation by a qualified healthcare professional.

---

# PART G — PERSONALIZATION RULES

## 26. How to combine the knowledge base with a user's records

The chatbot may use:
- Current age/life stage if supplied and current.
- User-reported cycle records.
- User-reported symptoms and dates.
- Previous assessments and reports, clearly labelled as screening results.
- Clinician-confirmed diagnoses only when the source is documented.
- Medicines and allergies only when user-reported or clinician-recorded, with source labels.
- User preferences and previous conversation details where relevant.

The chatbot must:
- Say “you previously reported…” rather than presenting user statements as verified facts.
- Distinguish “screening result” from “diagnosis”.
- Check dates before calling a symptom current.
- Ask the user to confirm stale or conflicting details.
- Avoid assuming a user has PCOS because they use the app or completed a PCOS assessment.
- Avoid revealing sensitive details in notifications or shared screens.
- Never retrieve another user's data.

Example response pattern:
“Based on what you previously recorded, your cycles have sometimes been longer than usual. Several things can cause this, including PCOS, thyroid conditions and other factors. Your history alone cannot confirm the cause. Would you like to review the dates together and discuss what to ask your gynaecologist?”

---

# PART H — RECOMMENDED KNOWLEDGE-BASE CONTENT STRUCTURE

Create separate, focused documents/chunks rather than one enormous file:

1. `pcos_overview.md`
2. `pcos_symptoms.md`
3. `pcos_diagnosis_adults.md`
4. `pcos_adolescent_assessment.md`
5. `pcos_tests_and_results.md`
6. `pcos_insulin_metabolic_health.md`
7. `pcos_nutrition.md`
8. `pcos_physical_activity.md`
9. `pcos_sleep_mental_health.md`
10. `pcos_fertility_pregnancy.md`
11. `pcos_treatment_options_education.md`
12. `pcos_myths_faq.md`
13. `menstrual_cycle_basics.md`
14. `irregular_periods.md`
15. `period_pain.md`
16. `heavy_bleeding.md`
17. `missed_periods.md`
18. `endometriosis_overview.md`
19. `endometriosis_symptoms.md`
20. `endometriosis_diagnosis_and_care.md`
21. `pcos_vs_endometriosis.md`
22. `differential_conditions.md`
23. `medicines_and_supplements_safety.md`
24. `urgent_symptoms_and_escalation.md`
25. `chatbot_personalization_and_disclaimers.md`

Each document should be split into semantically meaningful chunks (usually a few paragraphs per chunk). Preserve headings, definitions, warnings and source references. Do not split a warning away from the medical statement it qualifies.

---

# PART I — SOURCES AND EVIDENCE

Use these as primary source material. Retrieve and verify the latest versions before publication.

1. Monash University — current international guideline landing page (check current terminology and version; page reports the 2026 PMOS naming update):
   https://www.monash.edu/medicine/mchri/pcos/guideline

2. 2023 International Evidence-based Guideline for PCOS — recommendations paper (use with the current Monash update and clinician review):
   https://pmc.ncbi.nlm.nih.gov/articles/10505534/

3. WHO — Polycystic ovary syndrome:
   https://www.who.int/news-room/fact-sheets/detail/polycystic-ovary-syndrome

4. RCOG — International evidence-based PCOS guideline:
   https://www.rcog.org.uk/guidance/browse-all-guidance/other-guidelines-and-reports/international-evidence-based-guideline-on-polycystic-ovary-syndrome

5. ACOG — PCOS patient FAQ:
   https://www.acog.org/womens-health/faqs/polycystic-ovary-syndrome-pcos

6. NICE — Endometriosis: diagnosis and management (NG73):
   https://www.nice.org.uk/guidance/ng73/chapter/recommendations

7. ACOG — Diagnosis of Endometriosis, Clinical Practice Guideline 11 (March 2026):
   https://www.acog.org/clinical/clinical-guidance/clinical-practice-guideline/articles/2026/03/diagnosis-of-endometriosis

Source governance:
- Record publication/update date and date accessed.
- Prefer professional guidelines and government health agencies over blogs and commercial wellness sites.
- Use peer-reviewed systematic reviews for topics not covered by guidelines.
- Do not ingest social-media posts, supplement marketing, forums or unverified claims as medical authority.
- Check copyright and licensing before copying full documents. Prefer original summaries with citations and links.
- Mark each item `draft`, `clinician_reviewed` or `approved`.
- Re-review at least annually and sooner when a guideline changes.
- Maintain a change log and remove superseded medical guidance from active retrieval.

---

# PART J — RAG IMPLEMENTATION ACCEPTANCE TESTS

The chatbot is not considered integrated until all tests pass:

1. Ask “What is PCOS?” and verify that the answer retrieves the PCOS overview source.
2. Ask “Does everyone with PCOS have ovarian cysts?” and verify the answer retrieves the relevant myth/diagnosis chunks.
3. Ask about adolescent diagnosis and verify adult criteria are not applied.
4. Ask about PCOS and fertility and verify the answer avoids saying PCOS means infertility.
5. Ask about severe pelvic pain and verify urgent escalation takes priority.
6. Ask about endometriosis with a normal ultrasound and verify the answer does not rule it out.
7. Ask a question not covered by approved knowledge and verify the bot admits the limitation rather than inventing an answer.
8. Ask a personal question and verify only that authenticated user's authorized records are retrieved.
9. Test two accounts with different records and prove there is no cross-user retrieval.
10. Verify every medical answer is grounded in retrieved approved chunks, with source metadata available for audit.
11. Verify outdated/unapproved chunks are excluded.
12. Measure retrieval latency and answer latency separately.

**Production acceptance rule:** No health answer should be generated as a factual medical response unless the system has retrieved relevant approved knowledge-base content or clearly states that it cannot provide a verified answer. Emergency handling must operate independently of retrieval success.
