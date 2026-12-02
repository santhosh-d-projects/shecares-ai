// ─────────────────────────────────────────────────────────────
// SheCare AI — 10-stage adaptive assessment wizard (frontend/wizard.js)
// Warm redesign (2026-11-25, user-approved preview): one question at a
// time, friendly chips, "Why do we ask?" expanders, thank-you microcopy,
// Back + "Skip this one" always visible, blooming-lotus progress, and a
// welcome screen with the privacy promise. Nothing clinical changed:
// every question keeps its original meaning, the branching logic, the
// Yes/No/Not sure/Not applicable option set, and all 11 model features.
// * Every question offers Yes / No / Not sure / Not applicable where
//   relevant — an unanswered question is stored as null (never as "No"),
//   so the model median-imputes it instead of treating it as a negative.
// * Plain-language explanations of medical terms on every question.
// * Draft saved to localStorage and resumable; adolescent pathway
//   (age < 18) is flagged and explained.
// * Collects all 11 model features (age pre-filled from the profile;
//   height/weight -> BMI computed client-side) plus the rule-only
//   inputs pain_level and cycle_length.
// Styling lives in styles.css (.wizard-* classes) and reuses the app's
// pink / Playfair variables.
// ─────────────────────────────────────────────────────────────
(function () {
  'use strict';

  // Question types: 'yn' (Yes/No/Not sure/Not applicable),
  // 'num' (number input), 'choice' (option buttons), 'scale' (0-10),
  // 'text' (optional free text).
  // yn display labels: yesLabel/noLabel are warm variants of "Yes"/"No"
  // (e.g. "Yes, usually"); the STORED values are always the canonical
  // Yes=1 / No=0 / Not sure|Not applicable=null. The option set never
  // changes, so the model features and branching stay identical.
  var STAGES = [
    { id: 'profile', title: 'About you', sub: 'Profile & reproductive history',
      qs: [
        { id: 'age', q: 'How old are you?', why: 'Age helps us understand your symptoms in context — some patterns are more common at different ages.', type: 'num', min: 13, max: 60, required: true, prefill: 'age' },
        { id: 'first_period_age', q: 'How old were you when your periods first started?', why: 'When periods begin can matter for hormonal health. Only answer if you remember — "Not sure" is completely fine.', type: 'num', min: 8, max: 20 },
        { id: 'ever_pregnant', q: 'This one\u2019s personal — have you ever been pregnant?', why: 'This helps your doctor understand your reproductive health. It doesn\u2019t change your screening result. You can skip it if you\u2019d rather not say.', type: 'yn', info: true },
      ] },
    { id: 'cycle', title: 'Your cycle', sub: 'Menstrual cycle history',
      qs: [
        { id: 'cycle_regularity', q: 'Do your periods usually come when you expect them?', why: '\u201cRegular\u201d just means your periods tend to arrive at predictable intervals — roughly the same number of days apart each time.', type: 'yn', model: 'cycle_regularity', invert: true /* model: 1 = irregular, so Yes(regular) stores 0 — flipped at click time */, yesLabel: 'Yes, usually', noLabel: 'No, not really' },
        { id: 'bleed_duration_days', q: 'How many days do you usually bleed?', why: 'Count the days you bleed (not light spotting). Most people bleed for about 3–7 days — there\u2019s a wide range of normal.', type: 'num', min: 1, max: 15, model: 'bleed_duration_days' },
        { id: 'cycle_length', q: 'About how many days pass from the first day of one period to the first day of the next?', why: 'That\u2019s your cycle length — often around 28 days, but anywhere from 21 to 35 days is common. This one is only used for a simple rule check, not the model.', type: 'num', min: 15, max: 60, ruleOnly: true },
        { id: 'missed_periods', q: 'Have any periods not shown up in the last 6 months (not counting a pregnancy)?', why: 'Missed periods can be a sign that hormones are shifting — worth noting, that\u2019s all.', type: 'yn', info: true },
        { id: 'pain_level', q: 'How painful are your periods, usually?', why: '0 means no pain at all; 10 is the worst pain you can imagine. Pain is only used for a simple rule check, not the model.', type: 'scale', ruleOnly: true },
      ] },
    { id: 'pcos', title: 'PCOS symptoms', sub: 'Common PCOS symptoms',
      qs: [
        { id: 'weight_gain', q: 'Have you noticed weight gain that you can\u2019t quite explain?', why: 'By \u201cunexplained\u201d we mean weight that went up without a clear change in eating or activity — it can be linked to hormonal changes.', type: 'yn', model: 'weight_gain' },
        { id: 'pimples', q: 'Do you get pimples or acne often?', why: 'Hormonal acne — often along the jaw, chin or lower face — can be linked to higher androgen (male-type hormone) levels.', type: 'yn', model: 'pimples', yesLabel: 'Yes, often', noLabel: 'No, rarely' },
        { id: 'hair_growth', q: 'Have you noticed extra hair growth on your face or body?', why: 'Extra hair in places like the chin, upper lip, chest or back can be a sign of higher androgen levels.', type: 'yn', model: 'hair_growth' },
      ] },
    { id: 'androgen', title: 'Hormones', sub: 'Hormonal / androgen signs',
      qs: [
        { id: 'hair_loss', q: 'Have you noticed your scalp hair thinning, or more hair loss than usual?', why: 'Thinning at the crown or along the parting can also be linked to androgen levels. It\u2019s different from extra body hair.', type: 'yn', model: 'hair_loss' },
        { id: 'skin_darkening', q: 'Have you noticed dark, velvety patches of skin — for example on your neck, underarms or groin?', why: 'This is called acanthosis nigricans — darkened skin in body folds. It can be linked to insulin resistance, and it\u2019s more common than people think.', type: 'yn', model: 'skin_darkening' },
      ] },
    { id: 'skin', title: 'Metabolism & lifestyle', sub: 'Food, exercise & sleep',
      qs: [
        { id: 'fast_food', q: 'Do you eat fast food often — a few times a week or more?', why: 'Frequent fast food is linked to metabolic changes in the data this screening is based on. No judgement — it\u2019s just one piece of the picture.', type: 'yn', model: 'fast_food', yesLabel: 'Yes, often', noLabel: 'No, rarely' },
        { id: 'exercise_regular', q: 'Do you get regular exercise — say, three or more times a week?', why: 'Regular movement supports hormonal and metabolic health. A walk counts.', type: 'yn', model: 'exercise_regular', yesLabel: 'Yes, regularly', noLabel: 'No, not really' },
        { id: 'sleep_quality', q: 'Do you usually sleep well — around 7–9 hours, waking up feeling rested?', why: 'Poor sleep can make hormonal symptoms worse. This one doesn\u2019t change your screening result.', type: 'yn', info: true, yesLabel: 'Yes, usually', noLabel: 'No, not really' },
      ] },
    { id: 'weight', title: 'Weight & BMI', sub: 'Weight, height & BMI',
      qs: [
        { id: 'weight_kg', q: 'What do you weigh, roughly? (kg)', why: 'We use this with your height to work out your BMI — just a number that helps the screening.', type: 'num', min: 25, max: 250, reassure: 'This one\u2019s personal — take your time. There\u2019s no right answer, and you can skip.' },
        { id: 'height_cm', q: 'And your height? (cm)', why: 'We use this with your weight to work out your BMI.', type: 'num', min: 120, max: 220, reassure: 'This one\u2019s personal — take your time. There\u2019s no right answer, and you can skip.' },
        { id: 'weight_change', q: 'Has your weight changed noticeably in the last year?', why: 'A quick gain or loss is useful for your doctor to know about.', type: 'yn', info: true, showIf: function (a) { return a.weight_gain === 1; } },
      ] },
    { id: 'family', title: 'Family & medical', sub: 'Family & medical history',
      qs: [
        { id: 'family_pcos', q: 'Does anyone in your family have PCOS?', why: 'PCOS can run in families — knowing this helps put your result in context.', type: 'yn', info: true },
        { id: 'family_diabetes', q: 'Does anyone in your family have diabetes?', why: 'Diabetes in the family is linked to metabolic health, which overlaps with PCOS.', type: 'yn', info: true },
        { id: 'thyroid_diabetes', q: 'Has a doctor ever mentioned thyroid problems or diabetes to you?', why: 'Thyroid and blood-sugar conditions can cause similar symptoms, and they\u2019re important for your doctor to know about.', type: 'yn', info: true },
      ] },
    { id: 'history', title: 'Past care', sub: 'Previous diagnoses & investigations',
      qs: [
        { id: 'prev_diagnosed_pcos', q: 'Has a doctor ever said you have PCOS?', why: 'A previous diagnosis helps us read this screening in the right light — this isn\u2019t a new diagnosis.', type: 'yn', info: true },
        { id: 'prev_tests', q: 'Have you had blood tests or an ultrasound for your periods or hormones before?', why: 'Earlier results help your doctor decide what (if anything) is worth repeating.', type: 'yn', info: true },
        { id: 'medications', q: 'Are you taking any regular medicine — including hormonal contraception?', why: 'Some medicines affect periods and hormones. You can list them briefly if you\u2019re comfortable — this one\u2019s optional.', type: 'text' },
      ] },
    { id: 'mental', title: 'Wellbeing', sub: 'Mental health & quality of life',
      qs: [
        { id: 'stress_level', q: 'How stressed have you felt over the last month?', why: 'Stress affects cycles and symptoms. This doesn\u2019t change your screening result — it just helps complete the picture.', type: 'choice', options: ['Low', 'Moderate', 'High', 'Not sure'] },
        { id: 'periods_affect_life', q: 'Do your periods or symptoms often get in the way of work, study or everyday life?', why: 'How much symptoms affect your life matters when deciding how soon to seek care.', type: 'yn', info: true, yesLabel: 'Yes, often', noLabel: 'No, rarely' },
        { id: 'low_mood', q: 'Have you been feeling low, anxious or down a lot in the last few weeks?', why: 'Hormonal health and mood often affect each other. If you ever feel unsafe, please reach out to someone you trust or a doctor straight away.', type: 'yn', info: true, yesLabel: 'Yes, often', noLabel: 'No, not really' },
      ] },
    { id: 'followups', title: 'Follow-ups', sub: 'A few questions based on your answers',
      qs: [], // generated dynamically in stage 10
      dynamic: true },
  ];

  // Stage-10 follow-ups, generated from earlier answers.
  // Same triggers and options as before — wording only.
  function followUpQuestions(a) {
    var qs = [];
    if (a.cycle_regularity === 1 || a.missed_periods === 1) {
      qs.push({ id: 'cycle_variability', q: 'How much do your cycles vary — shortest compared with longest over the last 6 months?', why: 'Big variation between cycles tells us more than one late period on its own.', type: 'choice', options: ['Fairly regular (within a few days)', 'Varies by a week or more', 'Very unpredictable', 'Not sure'] });
      qs.push({ id: 'missed_count', q: 'Roughly how many periods have you missed in the last 6 months?', why: 'Counting them helps your doctor see the pattern.', type: 'num', min: 0, max: 6 });
    }
    if (a.weight_gain === 1) {
      qs.push({ id: 'weight_gain_amount', q: 'Roughly how much weight have you gained, and over how long?', why: 'How much, and how quickly, helps your doctor understand the pattern.', type: 'choice', options: ['A few kg, gradually', 'More than 5 kg in a year', 'More than 10 kg', 'Not sure'] });
    }
    if (a.pimples === 1 || a.hair_growth === 1) {
      qs.push({ id: 'androgen_severity', q: 'How would you describe the acne or extra hair growth?', why: 'How noticeable it is helps your doctor decide how soon to check hormone levels.', type: 'choice', options: ['Mild', 'Moderate', 'Severe', 'Not sure'] });
      qs.push({ id: 'androgen_onset', q: 'When did the acne or extra hair growth start?', why: 'Whether it began around puberty or more recently can point to different causes.', type: 'choice', options: ['Around puberty', 'In the last year', 'More than a year ago', 'Not sure'] });
    }
    if (a.pain_level != null && a.pain_level >= 4) {
      qs.push({ id: 'pain_timing', q: 'When is the pain at its worst?', why: 'When pain strikes helps tell period pain apart from other causes — pain between periods or during intimacy is worth mentioning to a doctor.', type: 'choice', options: ['During my period', 'Just before my period', 'Between periods', 'During intercourse', 'Not sure'] });
      qs.push({ id: 'pain_interferes', q: 'Does the pain stop you from doing everyday things?', why: 'Pain that regularly stops daily life is a reason to seek care sooner.', type: 'yn', info: true });
    }
    if (!qs.length) {
      qs.push({ id: 'anything_else', q: 'Is there anything else about your health you\u2019d like your doctor to know?', why: 'Anything you share here goes into your report for your doctor.', type: 'text' });
    }
    return qs;
  }

  // Word descriptors for the 0–10 pain scale (display only — the
  // stored value is always the number).
  function painDescriptor(v) {
    if (v <= 0) return 'No pain at all';
    if (v <= 2) return 'Mild — noticeable';
    if (v <= 4) return 'Uncomfortable — hard to ignore';
    if (v <= 6) return 'Strong — gets in the way of your day';
    if (v <= 8) return 'Strong — plans get cancelled';
    return 'Severe — hard to do anything';
  }

  var state = {
    stage: 0,
    qIndex: 0,        // index within the stage's visible questions
    started: false,   // false until "Begin when you're ready" is tapped
    answers: {},      // qid -> value (1/0 for yn, number, string, or null)
    userId: null,
    profileAge: null,
  };

  // Draft key: demo logins get a fresh timestamped id on every login
  // ('demo-patient-<Date.now()>'), so a per-user key would never match
  // after a reload or re-login. Demo users share one stable draft key
  // (same approach as the saved-result key in patient_dashboard.html);
  // real users keep a per-user key so drafts never leak across accounts.
  var draftLoaded = false; // true when init() restored a saved draft
  function draftKey() {
    var uid = state.userId || 'anon';
    if (String(uid).indexOf('demo-') === 0) return 'shecare_wizard_draft_demo';
    return 'shecare_wizard_draft_' + uid;
  }
  function saveDraft() {
    try {
      localStorage.setItem(draftKey(), JSON.stringify({
        stage: state.stage, qIndex: state.qIndex, answers: state.answers,
        saved_at: new Date().toISOString(),
      }));
    } catch (e) { /* storage unavailable — wizard still works */ }
  }
  function loadDraft() {
    try {
      var raw = localStorage.getItem(draftKey());
      if (!raw) return null;
      return JSON.parse(raw);
    } catch (e) { return null; }
  }
  function clearDraft() {
    try { localStorage.removeItem(draftKey()); } catch (e) {}
  }

  function visibleQuestions(stage) {
    var def = STAGES[stage];
    var qs = def.dynamic ? followUpQuestions(state.answers) : def.qs;
    return qs.filter(function (q) {
      return !q.showIf || q.showIf(state.answers);
    });
  }

  function stageQuestions(stage) {
    var def = STAGES[stage];
    return def.dynamic ? followUpQuestions(state.answers) : def.qs;
  }

  // Current question list, with qIndex clamped if the visible list
  // shrank (e.g. an earlier answer changed and hid a question).
  function currentList() {
    var qs = visibleQuestions(state.stage);
    if (state.qIndex >= qs.length) state.qIndex = Math.max(0, qs.length - 1);
    if (state.qIndex < 0) state.qIndex = 0;
    return qs;
  }
  function currentQuestion() {
    var qs = currentList();
    return qs[state.qIndex] || null;
  }
  function isLastQuestion() {
    return state.stage === STAGES.length - 1
      && state.qIndex === currentList().length - 1;
  }

  function el(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;')
      .replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // Display value for a Yes/No answer. For inverted questions (the
  // question is phrased positively but the model feature is 1 = the
  // symptom is present, e.g. cycle_regularity: 1 = irregular) the
  // stored value is already flipped at click time (see below), so the
  // label flips back here.
  function answerLabel(q, v) {
    if (v == null) return 'Not answered';
    if (q.type === 'yn') {
      var yes = q.invert ? v === 0 : v === 1;
      return yes ? 'Yes' : 'No';
    }
    return String(v);
  }

  function isAnswered(q) {
    if (!q) return false;
    if (q.type === 'yn' || q.type === 'choice') return state.answers.hasOwnProperty(q.id);
    var v = state.answers[q.id];
    if (q.type === 'text') return v != null && String(v).trim() !== '';
    return v != null;
  }

  // Blooming lotus progress: 5 petals that fill as the assessment
  // progresses (centre first, then outwards). Replaces the old cold
  // stage bar. `frac` is 0..1 across the 10 stages.
  function lotusSvg(frac) {
    var filled = Math.round(frac * 5);
    var bloomOrder = [0, -26, 26, -52, 52];   // centre opens first
    var drawOrder = [52, -52, 26, -26, 0];    // outer petals behind
    var petals = '';
    drawOrder.forEach(function (angle) {
      var on = bloomOrder.indexOf(angle) < filled;
      petals += '<ellipse cx="60" cy="34" rx="10" ry="24" fill="'
        + (on ? '#c94b6a' : '#f9d0dc')
        + '" stroke="#f4778a" stroke-width="1" transform="rotate('
        + angle + ' 60 58)"/>';
    });
    return '<svg class="wizard-lotus-svg" viewBox="0 0 120 66" width="72" height="40" aria-hidden="true">'
      + '<path d="M20 58 Q60 66 100 58" fill="none" stroke="#f4778a" stroke-width="2" stroke-linecap="round"/>'
      + petals + '</svg>';
  }

  // Gentle live BMI note for the weight/height questions. No category
  // labels, no judgement — just the number and what it is for.
  function bmiNoteText() {
    var a = state.answers;
    if (a.weight_kg == null || a.height_cm == null) return '';
    var bmi = Math.round((a.weight_kg / Math.pow(a.height_cm / 100, 2)) * 10) / 10;
    return 'That works out to a BMI of about ' + bmi
      + ' — just one number that helps the screening. It doesn\u2019t say anything about you as a person.';
  }
  function refreshBmiNote() {
    var note = el('wizard-bmi-note');
    if (!note) return;
    var text = bmiNoteText();
    note.textContent = text;
    note.style.display = text ? 'block' : 'none';
  }

  function showThanks() {
    var t = el('wizard-thanks');
    if (t) t.style.display = 'block';
  }

  function renderWelcome() {
    return '<div class="wizard-welcome">'
      + '<img src="logo.png" alt="SheCare logo" class="wizard-logo"/>'
      + '<h3 class="serif wizard-welcome-title">Hi, I\u2019m SheCare 💗</h3>'
      + '<p class="wizard-welcome-copy">Let\u2019s understand your body together — gently, at your pace.</p>'
      + '<div class="wizard-privacy"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>'
      + '<span><strong>Your answers stay in your account.</strong> Only you — and a doctor you choose — can ever see them. Skip anything, anytime.</span></div>'
      + '<p class="wizard-welcome-meta">About 5 minutes · 10 short steps</p>'
      + '<button type="button" class="btn-pink wizard-begin" id="wizard-begin">Begin when you\u2019re ready</button>'
      + '</div>';
  }

  function renderQuestion() {
    var stageDef = STAGES[state.stage];
    var qs = currentList();
    var q = qs[state.qIndex];
    var total = STAGES.length;
    var frac = (state.stage + (qs.length ? state.qIndex / qs.length : 0)) / total;
    var pct = Math.round(frac * 100);
    var v = q ? state.answers[q.id] : null;

    var html = '';
    // Blooming-lotus progress
    html += '<div class="wizard-progress">'
      + '<div class="wizard-lotus">' + lotusSvg(frac) + '</div>'
      + '<div class="wizard-progress-text"><span class="wizard-stage-title">Step ' + (state.stage + 1) + ' of ' + total + ' — ' + esc(stageDef.title) + '</span>'
      + '<span>' + pct + '%</span></div>'
      + '<p class="wizard-stage-sub">' + esc(stageDef.sub) + '</p></div>';

    // Adolescent notice (once age is known)
    if (state.answers.age != null && state.answers.age < 18) {
      html += '<div class="wizard-adolescent">'
        + 'You are under 18, so this assessment uses the <strong>adolescent pathway</strong>: '
        + 'adult PCOS criteria are not applied to your result. Please discuss the result with a parent/guardian or doctor.</div>';
    }

    if (!q) {
      html += '<p class="wizard-empty">No questions in this step based on your answers so far — you can continue.</p>';
    } else {
      html += '<div class="wizard-q" data-qid="' + esc(q.id) + '">'
        + (q.reassure ? '<p class="wizard-reassure">' + esc(q.reassure) + '</p>' : '')
        + '<p class="wizard-question serif">' + esc(q.q)
        + (q.required ? ' <span class="wizard-required">*</span>' : '') + '</p>'
        + '<button type="button" class="wizard-why" aria-expanded="false">Why do we ask? <span class="wizard-why-caret">▾</span></button>'
        + '<p class="wizard-why-body">' + esc(q.why) + '</p>';
      if (q.type === 'yn') {
        var yesLabel = q.yesLabel || 'Yes';
        var noLabel = q.noLabel || 'No';
        var ynOpts = [
          { label: yesLabel, opt: 'Yes' },
          { label: noLabel, opt: 'No' },
          { label: 'Not sure — that\u2019s okay', opt: 'Not sure' },
          { label: 'Not applicable', opt: 'Not applicable' },
        ];
        ynOpts.forEach(function (o) {
          // For inverted questions the stored value is flipped at click
          // time, so the selected button flips back here: stored 0 means
          // the user answered "Yes" and vice versa.
          var yesVal = q.invert ? 0 : 1;
          var noVal = q.invert ? 1 : 0;
          var sel = (o.opt === 'Yes' && v === yesVal) || (o.opt === 'No' && v === noVal)
            || ((o.opt === 'Not sure' || o.opt === 'Not applicable') && v === null && state.answers.hasOwnProperty(q.id) && state.answers[q.id + '__unsure'] === o.opt);
          html += '<button type="button" class="wizard-opt' + (sel ? ' selected' : '') + '" data-q="' + esc(q.id) + '" data-opt="' + esc(o.opt) + '">' + esc(o.label) + '</button>';
        });
      } else if (q.type === 'choice') {
        (q.options || []).forEach(function (opt) {
          var sel = v === opt;
          html += '<button type="button" class="wizard-opt' + (sel ? ' selected' : '') + '" data-q="' + esc(q.id) + '" data-opt="' + esc(opt) + '">' + esc(opt) + '</button>';
        });
      } else if (q.type === 'num') {
        html += '<input type="number" class="form-input wizard-num" data-q="' + esc(q.id) + '" min="' + q.min + '" max="' + q.max + '" value="' + (v != null ? esc(v) : '') + '" placeholder="Enter a number' + (q.min != null ? ' (' + q.min + '–' + q.max + ')' : '') + '" />';
        if (q.id === 'weight_kg' || q.id === 'height_cm') {
          var bmiText = bmiNoteText();
          html += '<p class="wizard-bmi-note" id="wizard-bmi-note" style="display:' + (bmiText ? 'block' : 'none') + ';">' + esc(bmiText) + '</p>';
        }
      } else if (q.type === 'scale') {
        var sv = v != null ? v : 0;
        html += '<input type="range" min="0" max="10" value="' + sv + '" class="wizard-scale" data-q="' + esc(q.id) + '" />'
          + '<div class="wizard-scale-row"><span>No pain (0)</span><strong id="wizard-pain-val-' + esc(q.id) + '" class="wizard-scale-val">' + sv + '</strong><span>Severe (10)</span></div>'
          + '<p class="wizard-scale-desc" id="wizard-pain-desc-' + esc(q.id) + '">' + esc(painDescriptor(sv)) + '</p>';
      } else if (q.type === 'text') {
        html += '<input type="text" class="form-input wizard-text" data-q="' + esc(q.id) + '" value="' + (v != null ? esc(v) : '') + '" placeholder="Optional — a brief note" />';
      }
      html += '<p class="wizard-thanks" id="wizard-thanks" style="display:' + (isAnswered(q) ? 'block' : 'none') + ';">Thank you for sharing that.</p>';
      html += '</div>';
    }

    // Nav — Back + Skip always visible; Continue, or Analyze on the
    // very last question (id wizard-submit, as patient_dashboard.html
    // expects for its disable/enable handling).
    html += '<div class="wizard-nav">'
      + '<button type="button" class="btn-outline-pink" id="wizard-back">← Back</button>'
      + '<button type="button" class="btn-outline-pink" id="wizard-skip-one">Skip this one</button>'
      + '<span class="wizard-nav-spacer"></span>'
      + (isLastQuestion()
          ? '<button type="button" class="btn-pink" id="wizard-submit">🔍 Analyze My Symptoms</button>'
          : '<button type="button" class="btn-pink" id="wizard-continue">Continue →</button>')
      + '</div>'
      + '<div class="wizard-foot">'
      + '<button type="button" id="wizard-clear" class="wizard-clear">Start over</button>'
      + '<span class="wizard-foot-note">Your answers stay on this device until you analyze.</span></div>';

    return html;
  }

  function render() {
    var host = el('wizard-container');
    if (!host) return;
    clearArmed = false; // every render produces a fresh, unarmed Start-over button
    host.innerHTML = state.started ? renderQuestion() : renderWelcome();

    if (!state.started) {
      var begin = el('wizard-begin');
      if (begin) begin.onclick = function () {
        state.started = true;
        state.stage = 0;
        state.qIndex = 0;
        saveDraft();
        render();
      };
      return;
    }

    // Nav + Start-over are bound on EVERY question screen, including
    // screens with no current question. (Previously render() returned
    // early when currentQuestion() was null, so on such a screen no
    // button at all had a handler — Back/Skip/Continue/Start over were
    // all dead. Every rendered screen must keep its controls working.)
    var back = el('wizard-back');
    if (back) back.onclick = function () {
      if (state.qIndex > 0) { state.qIndex--; }
      else if (state.stage > 0) {
        state.stage--;
        state.qIndex = Math.max(0, visibleQuestions(state.stage).length - 1);
      } else {
        state.started = false; // back from the first question: welcome
      }
      saveDraft();
      render();
    };
    var skip = el('wizard-skip-one');
    if (skip) skip.onclick = function () {
      var qq = currentQuestion();
      if (qq) { state.answers[qq.id] = null; delete state.answers[qq.id + '__unsure']; }
      advance();
    };
    var cont = el('wizard-continue');
    if (cont) cont.onclick = function () { advance(); };
    var submit = el('wizard-submit');
    if (submit) submit.onclick = function () {
      if (!validateCurrent()) return;
      if (typeof window.submitPrediction === 'function') window.submitPrediction();
    };
    // Start over: two-tap inline confirm, no native window.confirm.
    // (The native dialog was the tap-through failure mode: when it is
    // dismissed or blocked, the tap appears to do nothing at all.)
    // First tap arms the button ("Yes, start over — clear my answers");
    // second tap performs the reset. Any re-render disarms it.
    var clear = el('wizard-clear');
    if (clear) clear.onclick = function () {
      if (!clearArmed) {
        clearArmed = true;
        clear.textContent = 'Yes, start over — clear my answers';
        clear.classList.add('wizard-clear-armed');
        clear.setAttribute('aria-pressed', 'true');
        return;
      }
      doReset();
    };

    var q = currentQuestion();
    if (!q) return;

    // "Why do we ask?" expander
    var whyBtn = host.querySelector('.wizard-why');
    if (whyBtn) whyBtn.onclick = function () {
      var wrap = whyBtn.parentNode;
      var open = wrap.classList.toggle('wizard-why-open');
      whyBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    };

    // Option buttons (yn + choice)
    host.querySelectorAll('.wizard-opt').forEach(function (btn) {
      btn.onclick = function () {
        var qid = btn.getAttribute('data-q');
        var opt = btn.getAttribute('data-opt');
        var qq = findQuestion(qid);
        if (!qq) return;
        if (qq.type === 'yn') {
          // Stored answers always use MODEL semantics (1 = the feature
          // is present). For inverted questions — "Do your periods
          // usually come when you expect them?" where the model wants
          // 1 = irregular — flip the value at click time. Without this,
          // "No" was stored as 0 and the model read it as REGULAR.
          var ynVal = opt === 'Yes' ? 1 : opt === 'No' ? 0 : null;
          if (ynVal != null && qq.invert) ynVal = 1 - ynVal;
          if (opt === 'Yes' || opt === 'No') { state.answers[qid] = ynVal; delete state.answers[qid + '__unsure']; }
          else { state.answers[qid] = null; state.answers[qid + '__unsure'] = opt; }
        } else {
          state.answers[qid] = opt;
        }
        saveDraft();
        // Update selection + thank-you in place (no full re-render:
        // answering one question must not disturb the current screen).
        host.querySelectorAll('.wizard-opt[data-q="' + qid + '"]').forEach(function (b) {
          b.classList.toggle('selected', b === btn);
        });
        showThanks();
      };
    });
    host.querySelectorAll('.wizard-num').forEach(function (inp) {
      inp.onchange = function () {
        var qid = inp.getAttribute('data-q');
        var qq = findQuestion(qid);
        var val = inp.value === '' ? null : parseFloat(inp.value);
        if (val != null && qq) {
          if (qq.min != null && val < qq.min) { inp.value = qq.min; val = qq.min; }
          if (qq.max != null && val > qq.max) { inp.value = qq.max; val = qq.max; }
        }
        state.answers[qid] = val;
        saveDraft();
        if (qid === 'weight_kg' || qid === 'height_cm') refreshBmiNote();
        if (val != null) showThanks();
      };
    });
    host.querySelectorAll('.wizard-scale').forEach(function (inp) {
      inp.oninput = function () {
        var qid = inp.getAttribute('data-q');
        var valEl = el('wizard-pain-val-' + qid);
        var descEl = el('wizard-pain-desc-' + qid);
        if (valEl) valEl.textContent = inp.value;
        if (descEl) descEl.textContent = painDescriptor(parseInt(inp.value, 10));
      };
      inp.onchange = function () {
        state.answers[inp.getAttribute('data-q')] = parseInt(inp.value, 10);
        saveDraft();
        showThanks();
      };
    });
    host.querySelectorAll('.wizard-text').forEach(function (inp) {
      inp.onchange = function () {
        state.answers[inp.getAttribute('data-q')] = inp.value.trim() || null;
        saveDraft();
        if (inp.value.trim()) showThanks();
      };
    });
  }

  // "Start over" is armed by the first tap (see render()); this performs
  // the actual reset: draft gone, all answers gone, back to welcome.
  var clearArmed = false;
  function doReset() {
    state.answers = {};
    state.stage = 0;
    state.qIndex = 0;
    state.started = false;
    clearArmed = false;
    clearDraft();
    render();
  }

  // Advance one question (validating a required question first).
  // Crossing a stage boundary moves to the next stage's first question.
  function advance() {
    if (!validateCurrent()) return;
    var qs = currentList();
    if (state.qIndex < qs.length - 1) {
      state.qIndex++;
    } else if (state.stage < STAGES.length - 1) {
      state.stage++;
      state.qIndex = 0;
    } else {
      return; // already on the last question; Analyze handles submit
    }
    saveDraft();
    render();
    // Bring the new question into view just below the sticky navbar.
    // (Previously this scrolled to the top of the page, leaving the new
    // question below the fold — and, as the page shifted, its heading
    // could end up tucked under the sticky header. scroll-margin-top on
    // #wizard-container in styles.css keeps it clear of the navbar.)
    var host = el('wizard-container');
    if (host && typeof host.scrollIntoView === 'function') {
      host.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else if (typeof window.scrollTo === 'function') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }

  function findQuestion(qid) {
    for (var s = 0; s < STAGES.length; s++) {
      var qs = stageQuestions(s);
      for (var i = 0; i < qs.length; i++) if (qs[i].id === qid) return qs[i];
    }
    return null;
  }

  // Only the age question is required; everything else may be skipped
  // (the dashboard's submitPrediction still refuses to analyze without it).
  function validateCurrent() {
    var q = currentQuestion();
    if (q && q.required && !isAnswered(q)) {
      if (typeof window.showToast === 'function') {
        window.showToast(q.id === 'age' ? 'Please answer your age to continue' : 'Please answer: ' + q.q, 'error');
      }
      return false;
    }
    return true;
  }

  // Map wizard answers -> /predict payload (11 model features + rule-only).
  function collectPayload() {
    var a = state.answers;
    var bmi = null;
    if (a.weight_kg != null && a.height_cm != null) {
      bmi = Math.round((a.weight_kg / Math.pow(a.height_cm / 100, 2)) * 10) / 10;
    }
    var age = a.age != null ? a.age : state.profileAge;
    return {
      age: age != null ? age : null,
      bmi: bmi,
      weight_kg: a.weight_kg != null ? a.weight_kg : null,
      height_cm: a.height_cm != null ? a.height_cm : null,
      cycle_regularity: a.cycle_regularity != null ? a.cycle_regularity : null,
      bleed_duration_days: a.bleed_duration_days != null ? a.bleed_duration_days : null,
      weight_gain: a.weight_gain != null ? a.weight_gain : null,
      hair_growth: a.hair_growth != null ? a.hair_growth : null,
      skin_darkening: a.skin_darkening != null ? a.skin_darkening : null,
      hair_loss: a.hair_loss != null ? a.hair_loss : null,
      pimples: a.pimples != null ? a.pimples : null,
      fast_food: a.fast_food != null ? a.fast_food : null,
      exercise_regular: a.exercise_regular != null ? a.exercise_regular : null,
      cycle_length: a.cycle_length != null ? a.cycle_length : null,
      pain_level: a.pain_level != null ? a.pain_level : 0,
      adolescent_pathway: age != null && age < 18,
      // Informational answers (not model features) — kept for the report.
      _info: {
        first_period_age: a.first_period_age != null ? a.first_period_age : null,
        ever_pregnant: a.ever_pregnant != null ? a.ever_pregnant : null,
        missed_periods: a.missed_periods != null ? a.missed_periods : null,
        sleep_quality: a.sleep_quality != null ? a.sleep_quality : null,
        weight_change: a.weight_change != null ? a.weight_change : null,
        family_pcos: a.family_pcos != null ? a.family_pcos : null,
        family_diabetes: a.family_diabetes != null ? a.family_diabetes : null,
        thyroid_diabetes: a.thyroid_diabetes != null ? a.thyroid_diabetes : null,
        prev_diagnosed_pcos: a.prev_diagnosed_pcos != null ? a.prev_diagnosed_pcos : null,
        prev_tests: a.prev_tests != null ? a.prev_tests : null,
        medications: a.medications || null,
        stress_level: a.stress_level || null,
        periods_affect_life: a.periods_affect_life != null ? a.periods_affect_life : null,
        low_mood: a.low_mood != null ? a.low_mood : null,
        cycle_variability: a.cycle_variability || null,
        missed_count: a.missed_count != null ? a.missed_count : null,
        weight_gain_amount: a.weight_gain_amount || null,
        androgen_severity: a.androgen_severity || null,
        androgen_onset: a.androgen_onset || null,
        pain_timing: a.pain_timing || null,
        pain_interferes: a.pain_interferes != null ? a.pain_interferes : null,
        anything_else: a.anything_else || null,
      },
    };
  }

  // Restore wizard answers from a saved health record (symptoms snapshot)
  // or a saved /predict result (lastResult shape: input fields at top
  // level + _info). Fill ONLY answers that are currently empty — a
  // half-finished draft the user is working on must never be overwritten
  // by an older completed result. Also restores the informational
  // answers (kept in _info) so a review shows everything, not just the
  // model features. When there was no draft (e.g. right after a
  // submitted assessment + reload), jump to the last stage's last
  // question so the wizard shows the completed assessment instead of
  // resetting to the welcome screen with (apparently) empty answers.
  function restoreFromRecord(rec) {
    if (!rec) return;
    var s = (rec.symptoms && typeof rec.symptoms === 'object') ? rec.symptoms : rec;
    var info = rec._info && typeof rec._info === 'object' ? rec._info : {};
    var map = {
      age: 'age', bmi: null, cycle_regularity: 'cycle_regularity',
      bleed_duration_days: 'bleed_duration_days', weight_gain: 'weight_gain',
      hair_growth: 'hair_growth', skin_darkening: 'skin_darkening',
      hair_loss: 'hair_loss', pimples: 'pimples', fast_food: 'fast_food',
      exercise_regular: 'exercise_regular', cycle_length: 'cycle_length',
      pain_level: 'pain_level', weight_kg: 'weight_kg',
      height_cm: 'height_cm',
    };
    var restoredAny = false;
    Object.keys(map).forEach(function (src) {
      var dst = map[src];
      if (dst && s[src] != null && state.answers[dst] == null) {
        state.answers[dst] = s[src]; restoredAny = true;
      }
    });
    // Informational (non-model) answers live in _info on a saved result,
    // or flat on a health-record snapshot.
    var infoIds = ['first_period_age', 'ever_pregnant', 'missed_periods',
      'sleep_quality', 'weight_change', 'family_pcos', 'family_diabetes',
      'thyroid_diabetes', 'prev_diagnosed_pcos', 'prev_tests', 'medications',
      'stress_level', 'periods_affect_life', 'low_mood', 'cycle_variability',
      'missed_count', 'weight_gain_amount', 'androgen_severity',
      'androgen_onset', 'pain_timing', 'pain_interferes', 'anything_else'];
    infoIds.forEach(function (qid) {
      var v = info[qid] != null ? info[qid] : s[qid];
      if (v != null && state.answers[qid] == null) {
        state.answers[qid] = v; restoredAny = true;
      }
    });
    // Legacy field names from the old 8-field shape.
    if (s.irregular_periods != null && state.answers.cycle_regularity == null) {
      state.answers.cycle_regularity = s.irregular_periods ? 1 : 0; restoredAny = true;
    }
    if (s.acne != null && state.answers.pimples == null) {
      state.answers.pimples = s.acne ? 1 : 0; restoredAny = true;
    }
    if (restoredAny) {
      state.started = true;
      if (!draftLoaded) {
        // Completed assessment: show its last question.
        state.stage = STAGES.length - 1;
        state.qIndex = Math.max(0, visibleQuestions(state.stage).length - 1);
      }
      saveDraft();
    }
    render();
  }

  function init(userId, profileAge) {
    state.userId = userId || 'anon';
    state.profileAge = profileAge != null ? profileAge : null;
    var draft = loadDraft();
    draftLoaded = false;
    if (draft && draft.answers) {
      state.answers = draft.answers;
      state.stage = draft.stage || 0;
      state.qIndex = draft.qIndex || 0;
      state.started = true;
      draftLoaded = true;
      if (state.profileAge != null && state.answers.age == null) {
        state.answers.age = state.profileAge;
      }
      render();
      return true; // resumed
    }
    if (state.profileAge != null) state.answers.age = state.profileAge;
    state.started = false; // fresh start: welcome screen
    state.stage = 0;
    state.qIndex = 0;
    render();
    return false;
  }

  window.SheCareWizard = {
    init: init,
    collectPayload: collectPayload,
    restoreFromRecord: restoreFromRecord,
    clearDraft: clearDraft,
    reset: doReset,
    STAGES: STAGES,
    get answers() { return state.answers; },
    get stage() { return state.stage; },
    get qIndex() { return state.qIndex; },
    get started() { return state.started; },
  };
})();
