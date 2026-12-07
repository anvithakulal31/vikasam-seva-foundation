(function (global) {
  "use strict";

  const OPME_ROWS = [
    { label: "Face", app: "faceAppearance", appOpts: ["Symmetrical", "Asymmetrical", "Drooling observed", "No drooling observed", "Other"], mov: "faceMovement", movOpts: ["Within normal limits", "Reduced movement", "Difficulty puffing cheeks", "Difficulty smiling", "Other"] },
    { label: "Lips", app: "lipAppearance", appOpts: ["Symmetrical", "Asymmetrical", "Deviation observed", "Other"], mov: "lipFunction", movOpts: ["Adequate lip seal", "Reduced lip seal", "Difficulty rounding lips", "Difficulty spreading lips", "Other"] },
    { label: "Jaws (Mandible/Maxilla)", app: "jawAppearance", appOpts: ["Normal occlusion", "Malocclusion observed", "Other"], mov: "jawFunction", movOpts: ["Adequate mastication", "Difficulty chewing", "Limited jaw movement", "Other"] },
    { label: "Teeth", app: "teethAppearance", appOpts: ["Age-appropriate dentition", "Missing teeth", "Irregular dentition", "Other"], mov: "teethFunction", movOpts: ["Adequate biting and chewing", "Difficulty biting", "Difficulty chewing", "Other"] },
    { label: "Tongue", app: "tongueAppearance", appOpts: ["Normal structure", "Restricted tongue movement noted", "Other"], mov: "tongueFunction", movOpts: ["Adequate lateralization", "Adequate elevation", "Adequate extension", "Reduced movement", "Other"] },
    { label: "Hard & Soft Palate", app: "palateAppearance", appOpts: ["Normal structure", "Structural difference observed", "Other"], mov: "palateFunction", movOpts: ["Adequate elevation", "Reduced elevation", "Other"] }
  ];

  const PRAGMATIC_ROWS = [
    { label: "1. Greeting skills", nv: "greetingNonVerbal", v: "greetingVerbal" },
    { label: "2. Labelling", nv: "labellingNonVerbal", v: "labellingVerbal" },
    { label: "3. Requesting", nv: "requestingNonVerbal", v: "requestingVerbal" },
    { label: "4. Turn taking", nv: "turnTakingNonVerbal", v: "turnTakingVerbal" },
    { label: "5. Topic initiation", nv: "topicInitiationNonVerbal", v: "topicInitiationVerbal" },
    { label: "6. Topic maintenance", nv: "topicMaintenanceNonVerbal", v: "topicMaintenanceVerbal" },
    { label: "7. Narration", nv: "narrationNonVerbal", v: "narrationVerbal" }
  ];

  const TSP2_DOMAINS = [
    ["1. Seeking / Seeker", "seeking"],
    ["2. Avoiding / Avoider", "avoiding"],
    ["3. Sensitivity / Sensor", "sensitivity"],
    ["4. Registration / Bystander", "registration"],
    ["5. General Processing", "generalProcessing"],
    ["6. Auditory Processing", "auditoryProcessing"],
    ["7. Visual Processing", "visualProcessing"],
    ["8. Touch Processing", "touchProcessing"],
    ["9. Movement Processing", "movementProcessing"],
    ["10. Oral / Behavioral Processing", "oralBehavioralProcessing"]
  ];

  const ABA_DOMAINS = [
    ["Pre-Requisites", "prerequisitesBaseline", "prerequisitesTargets"],
    ["Mand / Requests", "mandBaseline", "mandTargets"],
    ["Joint Attention", "jointAttentionBaseline", "jointAttentionTargets"],
    ["Instruction Following & Body Parts", "instructionFollowingBaseline", "instructionFollowingTargets"],
    ["Receptive / Tactile Identification", "receptiveTactileBaseline", "receptiveTactileTargets"],
    ["Imitation (Gross/Fine/Oral)", "imitationBaseline", "imitationTargets"],
    ["Visual Performance & Matching", "visualPerformanceBaseline", "visualPerformanceTargets"],
    ["Echoics & Intraverbals", "echoicsBaseline", "echoicsTargets"],
    ["Behaviors to Target", "behaviorsBaseline", "behaviorsTargets"]
  ];

  function selectWithOther(name, options) {
    const optsHtml = ['<option value="">Select</option>'].concat(
      options.map(function (o) { return '<option value="' + o + '">' + o + '</option>'; })
    ).join("");
    return '<select name="' + name + '" data-other-sel>' + optsHtml + '</select>' +
      '<input type="text" name="' + name + 'Other" placeholder="Specify other" style="display:none;margin-top:6px">';
  }

  function wireOtherSelects(root) {
    root.querySelectorAll("[data-other-sel]").forEach(function (sel) {
      const other = sel.parentElement.querySelector('input[name="' + sel.name + 'Other"]');
      if (!other) return;
      function sync() {
        const show = sel.value === "Other";
        other.style.display = show ? "block" : "none";
        if (!show) other.value = "";
      }
      sel.addEventListener("change", sync);
      sync();
    });
  }

  function buildSpeechHtml() {
    const opmeRows = OPME_ROWS.map(function (r) {
      return '<tr><td><strong>' + r.label + '</strong></td><td>' + selectWithOther(r.app, r.appOpts) + '</td><td>' + selectWithOther(r.mov, r.movOpts) + '</td></tr>';
    }).join("");

    const pragRows = PRAGMATIC_ROWS.map(function (r) {
      const opts = ["Present", "Absent", "Emerging", "Other"];
      return '<tr><td>' + r.label + '</td><td>' + selectWithOther(r.nv, opts) + '</td><td>' + selectWithOther(r.v, opts) + '</td></tr>';
    }).join("");

    return '' +
      '<div class="form-section-title">3A. Oral Peripheral Mechanism Examination (OPME)</div>' +
      '<div class="table-wrap mb-4"><table class="data-table"><thead><tr><th>Structure</th><th>Appearance</th><th>Movement / Function</th></tr></thead><tbody>' + opmeRows + '</tbody></table></div>' +
      '<div class="field"><label>OPME Note (Testing constraints or child compliance)</label><input type="text" name="opmeNote" placeholder="Enter testing constraints or compliance notes"></div>' +

      '<div class="form-section-title">3B. Sensory &amp; Environmental Factors</div>' +
      '<div class="form-grid">' +
        '<div class="field"><label>Auditory Skills</label><input type="text" name="auditorySkills" placeholder="Observations / Reports"></div>' +
        '<div class="field"><label>Visual Skills</label><input type="text" name="visualSkills" placeholder="Observations / Reports"></div>' +
        '<div class="field"><label>Tactile Skills</label><input type="text" name="tactileSkills" placeholder="Observations / Reports"></div>' +
        '<div class="field"><label>Speech &amp; Language Stimulation</label><input type="text" name="speechLanguageStimulation" placeholder="Environmental stimulation / Screen exposure hours"></div>' +
      '</div>' +

      '<div class="form-section-title">3C. Social, Behavioral &amp; Pre-Linguistic Profile</div>' +
      '<div class="form-grid">' +
        '<div class="field"><label>Social Smile &amp; Recognition</label>' + selectWithOther("socialSmile", ["Present", "Absent", "Inconsistent", "Other"]) + '</div>' +
        '<div class="field"><label>Stranger Response &amp; Discrimination</label>' + selectWithOther("strangerResponse", ["Age-appropriate response", "Hesitant response", "No clear response observed", "Other"]) + '</div>' +
        '<div class="field"><label>Activity Shifting &amp; Coordination</label><input type="text" name="activityShifting" placeholder="Eye contact / Eye-hand coordination notes"></div>' +
        '<div class="field"><label>Sitting Behavior &amp; Attention Span</label>' + selectWithOther("sittingBehavior", ["Poor", "Adequate", "Good", "Other"]) + '</div>' +
        '<div class="field col-span-full"><label>Emotional Regulation &amp; Behaviors</label><input type="text" name="emotionalRegulation" placeholder="Behavioral observations"></div>' +
      '</div>' +

      '<div class="form-section-title">3D. Pragmatic Skills Matrix</div>' +
      '<div class="table-wrap mb-4"><table class="data-table"><thead><tr><th>Skill Area</th><th>Non-Verbal</th><th>Verbal</th></tr></thead><tbody>' + pragRows + '</tbody></table></div>' +

      '<div class="form-section-title">3E. Communication Profile &amp; Standardized Assessment</div>' +
      '<div class="form-grid">' +
        '<div class="field"><label>Comprehension</label><input type="text" name="comprehension" placeholder="Receptive responses, name call response, etc."></div>' +
        '<div class="field"><label>Expression</label><input type="text" name="expression" placeholder="Vocalizations, babbling, gesturing, etc."></div>' +
        '<div class="field"><label>Communication Skills Summary</label><input type="text" name="communicationSkills"></div>' +
        '<div class="field"><label>Speech Development</label><input type="text" name="speechDevelopment"></div>' +
        '<div class="field"><label>Language Comprehension</label><input type="text" name="languageComprehension"></div>' +
        '<div class="field"><label>Expressive Language</label><input type="text" name="expressiveLanguage"></div>' +
        '<div class="field"><label>Vocabulary</label><input type="text" name="vocabulary"></div>' +
        '<div class="field"><label>Progress Score (0-100)</label><input type="number" name="progressScore" min="0" max="100" step="0.5"></div>' +
        '<div class="field"><label>REELS Receptive Language Age</label><input type="text" name="receptiveLanguageAge" placeholder="Range / Level"></div>' +
        '<div class="field"><label>REELS Expressive Language Age</label><input type="text" name="expressiveLanguageAge" placeholder="Range / Level"></div>' +
        '<div class="field"><label>M-CHAT Interpretation</label>' + selectWithOther("mchatInterpretation", ["Low Risk", "Moderate Risk", "High Risk", "Other"]) + '</div>' +
        '<div class="field"><label>Provisional Diagnosis</label><input type="text" name="provisionalDiagnosis" placeholder="Enter provisional diagnosis / impression"></div>' +
        '<div class="field"><label>Therapist Observations</label><textarea name="therapistObservations" rows="2"></textarea></div>' +
        '<div class="field"><label>Recommendations</label><textarea name="recommendations" rows="2"></textarea></div>' +
      '</div>';
  }

  function buildOtHtml() {
    const tspRows = TSP2_DOMAINS.map(function (pair) {
      return '<tr><td><strong>' + pair[0] + '</strong></td><td><input type="text" name="' + pair[1] + '" placeholder="Level / Result"></td></tr>';
    }).join("");

    return '' +
      '<div class="form-section-title">4A. General Observation &amp; Motor / Cognitive / Perceptual Skills</div>' +
      '<div class="form-grid">' +
        '<div class="field col-span-full"><label>General Observation</label><textarea name="generalObservation" rows="2" placeholder="Behavioral observations during OT session"></textarea></div>' +
        '<div class="field"><label>Gross Motor Skills</label><input type="text" name="grossMotorSkills" placeholder="Walking, running, stair climbing, jumping, hopping"></div>' +
        '<div class="field"><label>Fine Motor Skills</label><input type="text" name="fineMotorSkills" placeholder="Dominance, pencil grasp, pressure, scribbling"></div>' +
        '<div class="field"><label>Cognitive-Perceptual &amp; Social</label><input type="text" name="cognitivePerceptualSocial" placeholder="Eye contact, name response, orientation, memory, play"></div>' +
        '<div class="field"><label>Hand-Eye Coordination</label><input type="text" name="handEyeCoordination"></div>' +
      '</div>' +

      '<div class="form-section-title">4B. Toddler Sensory Profile 2 Summary</div>' +
      '<div class="table-wrap mb-4"><table class="data-table"><thead><tr><th>Quadrant / Processing Domain</th><th>Level / Result</th></tr></thead><tbody>' + tspRows + '</tbody></table></div>' +

      '<div class="form-section-title">4C. Play, ADL &amp; Therapist Summary</div>' +
      '<div class="form-grid">' +
        '<div class="field"><label>Play Classification</label><input type="text" name="playClassification" placeholder="Parten\'s / Takata\'s play stage"></div>' +
        '<div class="field"><label>Grooming &amp; Hygiene</label><input type="text" name="groomingHygiene" placeholder="Cooperation level, oral hygiene status"></div>' +
        '<div class="field"><label>Eating &amp; Feeding</label><input type="text" name="eatingFeeding" placeholder="Feeding independence, food consistency tolerance"></div>' +
        '<div class="field"><label>Bathing, Toileting &amp; Dressing</label><input type="text" name="bathingToiletingDressing" placeholder="Cooperation level, independence status"></div>' +
        '<div class="field"><label>Self-Care Activities</label><input type="text" name="selfCareActivities"></div>' +
        '<div class="field"><label>Daily Living Activities</label><input type="text" name="dailyLivingActivities"></div>' +
        '<div class="field"><label>Functional Independence</label><input type="text" name="functionalIndependence"></div>' +
        '<div class="field"><label>Next Review Date</label><input type="date" name="nextReviewDate"></div>' +
        '<div class="field"><label>Progress Score (0-100)</label><input type="number" name="progressScore" min="0" max="100" step="0.5"></div>' +
        '<div class="field"><label>Therapist Observations</label><textarea name="therapistObservations" rows="2"></textarea></div>' +
        '<div class="field col-span-full"><label>Recommendations</label><textarea name="recommendations" rows="2"></textarea></div>' +
      '</div>';
  }

  function buildAbaHtml() {
    const rows = ABA_DOMAINS.map(function (d) {
      return '<tr><td><strong>' + d[0] + '</strong></td>' +
        '<td><input type="text" name="' + d[1] + '" placeholder="Baseline status"></td>' +
        '<td><input type="text" name="' + d[2] + '" placeholder="Target goals"></td></tr>';
    }).join("");
    return '' +
      '<div class="form-section-title">5. Applied Behavior Analysis (ABA) Curriculum Report</div>' +
      '<div class="table-wrap mb-4"><table class="data-table"><thead><tr><th>Curriculum Area / Domain</th><th>Baseline Performance</th><th>Recommendations / Targets</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div class="field"><label>Identified Reinforcers</label><input type="text" name="identifiedReinforcers" placeholder="List effective reinforcers"></div>';
  }

  function buildRecommendationsHtml() {
    const checks = [
      ["occupational_therapy", "Occupational Therapy (OT)"],
      ["aba_therapy", "Applied Behavior Analysis (ABA) Therapy"],
      ["speech_language_therapy", "Speech & Language Therapy"],
      ["home_stimulation", "Intensive Home Stimulation Program"],
      ["parent_training", "Parent Training & Education Program"],
      ["follow_up", "Regular Follow-up & Re-evaluation"]
    ].map(function (c) {
      return '<label class="check-row" style="padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--surface-subtle)">' +
        '<input type="checkbox" name="' + c[0] + '"><span>' + c[1] + '</span></label>';
    }).join("");

    return '' +
      '<div class="form-section-title">6A. Recommended Therapy Programs</div>' +
      '<div class="form-grid mb-4">' + checks + '</div>' +
      '<div class="form-section-title">6B. Centre &amp; Evaluation Team Sign-Off</div>' +
      '<div class="form-grid">' +
        '<div class="field"><label>Centre / Clinic Name</label><input type="text" name="centre_name" placeholder="Centre Name"></div>' +
        '<div class="field"><label>Centre Location</label><input type="text" name="centre_location" placeholder="City / Location"></div>' +
        '<div class="field"><label>Head of Clinic / Consultant Name</label><input type="text" name="head_of_clinic"></div>' +
        '<div class="field"><label>Designation / Qualification</label><input type="text" name="designation"></div>' +
        '<div class="field"><label>Speech Language Pathologist</label><input type="text" name="speech_pathologist"></div>' +
        '<div class="field"><label>Occupational Therapist</label><input type="text" name="occupational_therapist"></div>' +
        '<div class="field"><label>ABA Assessor / Behavior Analyst</label><input type="text" name="aba_assessor"></div>' +
        '<div class="field"><label>Professional Remarks</label><input type="text" name="remarks"></div>' +
      '</div>';
  }

  function collectForm(form) {
    const obj = {};
    Array.from(form.elements).forEach(function (el) {
      if (!el.name) return;
      if (el.type === "checkbox") obj[el.name] = el.checked;
      else obj[el.name] = el.value;
    });
    return obj;
  }

  function fillForm(form, data) {
    if (!form || !data) return;
    Array.from(form.elements).forEach(function (el) {
      if (!el.name) return;
      if (Object.prototype.hasOwnProperty.call(data, el.name)) {
        if (el.type === "checkbox") el.checked = Boolean(data[el.name]);
        else el.value = data[el.name] ?? "";
        el.dispatchEvent(new Event("change"));
      }
    });
  }

  function renderStepTabs(containerId, activeStep, studentId) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const q = studentId ? ("?student_id=" + studentId) : "";
    const steps = [
      { id: 0, label: "0. Child Information", href: studentId ? ("/students?edit=" + studentId) : "/students?action=new" },
      { id: 1, label: "1. Case History", href: "/case-history" + q },
      { id: 2, label: "2. Developmental History", href: "/developmental-history" + q },
      { id: 3, label: "3. Speech & Language", href: "/speech-language-report" + q },
      { id: 4, label: "4. Occupational Therapy", href: "/occupational-therapy-report" + q },
      { id: 5, label: "5. ABA Report", href: "/aba-report" + q },
      { id: 6, label: "6. Recommendations & Sign-Off", href: "/recommendations-team-signoff" + q }
    ];
    el.className = "tabs";
    el.innerHTML = steps.map(function (s) {
      const active = s.id === activeStep;
      return '<a href="' + s.href + '" class="tab-btn' + (active ? " active" : "") + '" style="text-decoration:none"' +
        (active ? ' aria-current="step"' : '') + '>' + s.label + '</a>';
    }).join("");
  }

  async function initStudentPicker(selectId, activeStep, onStudentLoaded) {
    const sel = document.getElementById(selectId);
    let students = [];
    try {
      const res = await global.VSFApp.apiFetch("/api/students");
      const json = await global.VSFApp.safeJson(res);
      students = json.students || [];
    } catch (e) {
      global.VSFApp.showAlert("diagAlert", "Unable to load students list.", "error");
      return;
    }

    if (!students.length) {
      sel.innerHTML = '<option value="">No students registered yet</option>';
      sel.disabled = true;
      renderStepTabs("diagStepTabs", activeStep, "");
      global.VSFApp.showAlert("diagAlert", "No students registered yet. Please add a student first from the Students page.", "info");
      return;
    }

    sel.disabled = false;
    sel.innerHTML = students.map(function (s) {
      return '<option value="' + s.student_id + '">' + global.VSFApp.escapeHtml(s.student_name) + ' (ID #' + s.student_id + ')</option>';
    }).join("");

    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("student_id");
    const fromSess = sessionStorage.getItem("vsf_diag_student_id");
    let chosen = fromUrl || fromSess || String(students[0].student_id);
    if (chosen && students.some(function (s) { return String(s.student_id) === String(chosen); })) {
      sel.value = String(chosen);
    } else {
      sel.value = String(students[0].student_id);
    }

    async function loadOne() {
      const sid = sel.value;
      if (!sid) return;
      sessionStorage.setItem("vsf_diag_student_id", sid);
      renderStepTabs("diagStepTabs", activeStep, sid);
      sel.disabled = true;
      try {
        const r = await global.VSFApp.apiFetch("/api/students/" + sid);
        const j = await global.VSFApp.safeJson(r);
        if (r.ok && j.data) {
          onStudentLoaded(sid, j.data);
        } else {
          global.VSFApp.showAlert("diagAlert", j.message || "Could not load student record.", "error");
        }
      } catch (e) {
        global.VSFApp.showAlert("diagAlert", "Unable to load selected student record.", "error");
      } finally {
        sel.disabled = false;
      }
    }

    sel.addEventListener("change", loadOne);
    await loadOne();
  }

  global.VSFDiagnostic = {
    buildSpeechHtml: buildSpeechHtml,
    buildOtHtml: buildOtHtml,
    buildAbaHtml: buildAbaHtml,
    buildRecommendationsHtml: buildRecommendationsHtml,
    wireOtherSelects: wireOtherSelects,
    collectForm: collectForm,
    fillForm: fillForm,
    renderStepTabs: renderStepTabs,
    initStudentPicker: initStudentPicker
  };
})(window);
