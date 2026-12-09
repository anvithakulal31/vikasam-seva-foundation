"""Individual Student Diagnostic, Evaluation & Progress PDF Generator for Vikasam Seva Foundation."""

from datetime import date, datetime
from io import BytesIO
import os
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


NAVY = colors.HexColor("#4A2610")
ACCENT = colors.HexColor("#C96D18")
GOLD = colors.HexColor("#E88318")
INK = colors.HexColor("#2E2219")
MUTED = colors.HexColor("#6E5A4C")
LINE = colors.HexColor("#E8D8C3")
SUBTLE = colors.HexColor("#FDF8F1")


class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        self.student_label = kwargs.pop("student_label", "")
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages):
        page_num = self._pageNumber
        width, height = A4
        self.saveState()
        if page_num > 1:
            self.setStrokeColor(NAVY)
            self.setLineWidth(1.0)
            self.line(18 * mm, height - 14 * mm, width - 18 * mm, height - 14 * mm)
            self.setFont("Helvetica-Bold", 8.5)
            self.setFillColor(NAVY)
            self.drawString(18 * mm, height - 12 * mm, "Vikasam Seva Foundation")
            self.setFont("Helvetica", 8)
            self.setFillColor(MUTED)
            self.drawRightString(width - 18 * mm, height - 12 * mm, self.student_label)

        self.setStrokeColor(LINE)
        self.setLineWidth(0.75)
        self.line(18 * mm, 14 * mm, width - 18 * mm, 14 * mm)
        self.setFont("Helvetica", 8)
        self.setFillColor(MUTED)
        self.drawString(18 * mm, 9.8 * mm, "Confidential Diagnostic & Evaluation Report · Vikasam Seva Foundation")
        self.drawRightString(width - 18 * mm, 9.8 * mm, f"Page {page_num} of {total_pages}")
        self.restoreState()


def _fmt(val):
    if val is None:
        return ""
    if isinstance(val, (date, datetime)):
        return val.strftime("%Y-%m-%d")
    return str(val).strip()


def _p(val, style):
    txt = escape(_fmt(val)).replace("\n", "<br/>")
    return Paragraph(txt or "—", style)


def _pick(payload, key, other_key=None):
    v = _fmt(payload.get(key))
    if v == "Other" and other_key and _fmt(payload.get(other_key)):
        return f"Other: {_fmt(payload.get(other_key))}"
    return v


def _kv_table(rows, styles, widths=(54 * mm, 120 * mm)):
    data = [
        [Paragraph(f"<b>{escape(k)}</b>", styles["label"]), _p(v, styles["cell"])]
        for k, v in rows
        if _fmt(v)
    ]
    if not data:
        return None
    t = Table(data, colWidths=list(widths))
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), SUBTLE),
                ("GRID", (0, 0), (-1, -1), 0.5, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return t


def _grid_table(headers, rows, styles, widths):
    if not rows:
        return None
    h_row = [Paragraph(f"<b>{escape(h)}</b>", styles["th"]) for h in headers]
    b_rows = [[_p(cell, styles["cell"]) for cell in row] for row in rows]
    t = Table([h_row] + b_rows, colWidths=list(widths), repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SUBTLE]),
                ("GRID", (0, 0), (-1, -1), 0.5, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return t


def _section(title, styles):
    return KeepTogether(
        [
            Spacer(1, 4.5 * mm),
            Paragraph(escape(title), styles["section"]),
            HRFlowable(width="100%", thickness=0.9, color=GOLD, spaceBefore=2, spaceAfter=5),
        ]
    )


def build_student_pdf(bundle, base_dir=""):
    student = bundle["student"]
    case_h = bundle.get("case_history") or {}
    dev_h = bundle.get("developmental_history") or {}
    edu_h = bundle.get("educational_history") or {}
    speech = bundle.get("speech_language") or {}
    ot = bundle.get("occupational_therapy") or {}
    behav = bundle.get("behavioural_therapy") or {}
    sped = bundle.get("special_education") or {}
    aba = bundle.get("aba") or {}
    assessments = [a for a in (bundle.get("assessments") or []) if not a.get("is_draft")]
    rec = bundle.get("recommendations") or {}
    imp = bundle.get("improvement_summary") or {}
    reminders = bundle.get("reminders") or []

    base_styles = getSampleStyleSheet()
    styles = {
        "org": ParagraphStyle("org", parent=base_styles["Heading1"], fontName="Helvetica-Bold", fontSize=15.5, leading=19, textColor=colors.white),
        "org_sub": ParagraphStyle("org_sub", parent=base_styles["Normal"], fontName="Helvetica", fontSize=8.8, leading=12, textColor=colors.HexColor("#FDE5C4")),
        "section": ParagraphStyle("section", parent=base_styles["Heading2"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=NAVY),
        "subhead": ParagraphStyle("subhead", parent=base_styles["Heading3"], fontName="Helvetica-Bold", fontSize=9.5, leading=13, textColor=ACCENT, spaceBefore=4, spaceAfter=3),
        "cell": ParagraphStyle("cell", parent=base_styles["Normal"], fontName="Helvetica", fontSize=8.7, leading=12, textColor=INK),
        "label": ParagraphStyle("label", parent=base_styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=12, textColor=NAVY),
        "th": ParagraphStyle("th", parent=base_styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=12, textColor=colors.white),
        "note": ParagraphStyle("note", parent=base_styles["Normal"], fontName="Helvetica-Oblique", fontSize=8.7, leading=12.5, textColor=MUTED),
    }

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=17 * mm,
        bottomMargin=19 * mm,
        title=f"Vikasam Seva Foundation - {student.get('student_name', '')}",
        author="Vikasam Seva Foundation",
    )

    story = []

    # Header Banner: Foundation / Centre Name & Location | DIAGNOSTIC & EVALUATION REPORT
    logo_path = os.path.join(base_dir, "static", "img", "vikasam-logo.jpg") if base_dir else ""
    if logo_path and os.path.isfile(logo_path):
        logo_cell = Image(logo_path, width=11 * mm, height=12.5 * mm)
    else:
        logo_cell = Paragraph("<b>V</b>", ParagraphStyle("lg", fontName="Helvetica-Bold", fontSize=16, textColor=NAVY, alignment=1))

    logo_badge = Table(
        [[logo_cell]],
        colWidths=[13 * mm],
        rowHeights=[14 * mm],
    )
    logo_badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 1),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))

    centre_name = _fmt(rec.get("centre_name")) or "Vikasam Seva Foundation"
    location = _fmt(rec.get("centre_location"))
    sub_line = f"{location} · DIAGNOSTIC & EVALUATION REPORT" if location else "DIAGNOSTIC & EVALUATION REPORT"
    generated_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    banner = Table(
        [[
            logo_badge,
            [
                Paragraph(escape(centre_name if centre_name != "Vikasam Seva Foundation" else "Vikasam Seva Foundation"), styles["org"]),
                Paragraph(escape(f"Vikasam Seva Foundation · {sub_line}" if centre_name != "Vikasam Seva Foundation" else sub_line), styles["org_sub"]),
            ],
            Paragraph(
                f"<b>Generated:</b> {escape(generated_str)}<br/><b>Student ID:</b> #{escape(str(student.get('student_id', '')))}",
                ParagraphStyle("br", parent=styles["org_sub"], alignment=2),
            ),
        ]],
        colWidths=[16 * mm, 110 * mm, 48 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LINEBELOW", (0, 0), (-1, -1), 2.5, GOLD),
    ]))
    story.append(banner)
    story.append(Spacer(1, 4 * mm))

    # Student Demographics Grid matching template
    demo_rows = [
        [
            Paragraph("<b>Name:</b>", styles["label"]), _p(student.get("student_name"), styles["cell"]),
            Paragraph("<b>Age / Gender:</b>", styles["label"]), _p(f"{_fmt(student.get('age')) or '—'} / {_fmt(student.get('gender')) or '—'}", styles["cell"]),
        ],
        [
            Paragraph("<b>Date of Birth:</b>", styles["label"]), _p(student.get("date_of_birth"), styles["cell"]),
            Paragraph("<b>Date of Assessment:</b>", styles["label"]), _p(student.get("assessment_date"), styles["cell"]),
        ],
        [
            Paragraph("<b>Language:</b>", styles["label"]), _p(student.get("preferred_language"), styles["cell"]),
            Paragraph("<b>Informant:</b>", styles["label"]), _p(student.get("informant"), styles["cell"]),
        ],
        [
            Paragraph("<b>Handedness:</b>", styles["label"]), _p(student.get("handedness"), styles["cell"]),
            Paragraph("<b>Bowel & Bladder Control:</b>", styles["label"]), _p(student.get("bowel_bladder"), styles["cell"]),
        ],
    ]
    demo_tbl = Table(demo_rows, colWidths=[34 * mm, 53 * mm, 38 * mm, 49 * mm])
    demo_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), SUBTLE),
        ("BACKGROUND", (2, 0), (2, -1), SUBTLE),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    photo_rel = student.get("photo_path")
    photo_abs = ""
    if photo_rel:
        candidates = []
        if base_dir:
            candidates.append(os.path.join(base_dir, "static", photo_rel))
        rel_sub = photo_rel[len("uploads/"):] if photo_rel.startswith("uploads/") else photo_rel
        candidates.append(os.path.join("/tmp/vikasam_uploads", rel_sub))
        for cand in candidates:
            if os.path.isfile(cand):
                photo_abs = cand
                break
    if photo_abs and os.path.isfile(photo_abs):
        try:
            img = Image(photo_abs, width=26 * mm, height=30 * mm, kind="proportional")
            demo_tbl_narrow = Table(demo_rows, colWidths=[28 * mm, 44 * mm, 32 * mm, 40 * mm])
            demo_tbl_narrow.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (0, -1), SUBTLE),
                ("BACKGROUND", (2, 0), (2, -1), SUBTLE),
                ("GRID", (0, 0), (-1, -1), 0.5, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            combo = Table([[demo_tbl_narrow, img]], colWidths=[146 * mm, 28 * mm])
            combo.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            story.append(combo)
        except Exception:
            story.append(demo_tbl)
    else:
        story.append(demo_tbl)

    # 1. CASE HISTORY
    story.append(_section("1. CASE HISTORY", styles))
    family_str = " | ".join([x for x in [
        f"Father: {case_h.get('father_name')} ({case_h.get('father_phone') or '—'})" if _fmt(case_h.get("father_name")) else "",
        f"Mother: {case_h.get('mother_name')} ({case_h.get('mother_phone') or '—'})" if _fmt(case_h.get("mother_name")) else "",
        f"Family Type: {case_h.get('family_type')}" if _fmt(case_h.get("family_type")) else "",
        f"Siblings: {case_h.get('siblings')}" if case_h.get("siblings") is not None else "",
        _fmt(case_h.get("family_details")),
    ] if x])
    prenatal_str = " | ".join([x for x in [
        _fmt(case_h.get("pregnancy_health")),
        f"Complications: {case_h.get('pregnancy_complications')}" if _fmt(case_h.get("pregnancy_complications")) else "",
        f"Medication: {case_h.get('medication')}" if _fmt(case_h.get("medication")) else "",
        _fmt(case_h.get("prenatal_notes")),
    ] if x])
    perinatal_str = " | ".join([x for x in [
        f"Delivery: {case_h.get('delivery_type')}" if _fmt(case_h.get("delivery_type")) else "",
        f"Gestational Age: {case_h.get('gestational_age')}" if _fmt(case_h.get("gestational_age")) else "",
        f"Birth Weight: {case_h.get('birth_weight')}" if _fmt(case_h.get("birth_weight")) else "",
        f"Birth Cry: {case_h.get('birth_cry')}" if _fmt(case_h.get("birth_cry")) else "",
        f"Complications: {case_h.get('birth_complications')}" if _fmt(case_h.get("birth_complications")) else "",
        _fmt(case_h.get("perinatal_notes")),
    ] if x])
    postnatal_str = " | ".join([x for x in [
        f"NICU: {case_h.get('nicu_admission')}" if _fmt(case_h.get("nicu_admission")) else "",
        f"Duration: {case_h.get('nicu_duration')}" if _fmt(case_h.get("nicu_duration")) else "",
        f"Complications: {case_h.get('postnatal_complications')}" if _fmt(case_h.get("postnatal_complications")) else "",
        _fmt(case_h.get("development_notes")),
    ] if x])
    medical_str = " | ".join([x for x in [
        _fmt(case_h.get("medical_history") or student.get("medical_history")),
        f"Surgical: {case_h.get('surgical_history')}" if _fmt(case_h.get("surgical_history")) else "",
        f"Medication: {case_h.get('current_medication') or student.get('medication_info')}" if _fmt(case_h.get("current_medication") or student.get("medication_info")) else "",
        _fmt(case_h.get("medical_notes")),
    ] if x])
    ch_tbl = _kv_table([
        ("Family History", family_str),
        ("Pre-natal History", prenatal_str),
        ("Peri-natal History", perinatal_str),
        ("Post-natal History", postnatal_str),
        ("Medical History", medical_str),
        ("Educational History", " | ".join([x for x in [_fmt(edu_h.get("school_name")), _fmt(edu_h.get("grade_level")), _fmt(edu_h.get("academic_strengths"))] if x])),
    ], styles)
    if ch_tbl:
        story.append(ch_tbl)
    else:
        story.append(Paragraph("No case history recorded yet.", styles["note"]))

    # 2. DEVELOPMENTAL HISTORY
    story.append(_section("2. DEVELOPMENTAL HISTORY", styles))
    dev_tbl = _kv_table([
        ("Motor Milestones", " | ".join([f"{lbl}: {_fmt(dev_h.get(k))}" for lbl, k in [("Head control", "head_control"), ("Turning over", "turning_over"), ("Sitting", "sitting"), ("Walking", "walking")] if _fmt(dev_h.get(k))])),
        ("Speech & Language Milestones", " | ".join([f"{lbl}: {_fmt(dev_h.get(k))}" for lbl, k in [("Babbling", "babbling"), ("First word", "first_word"), ("Phrases", "phrases"), ("First sentence", "first_sentence")] if _fmt(dev_h.get(k))])),
    ], styles)
    if dev_tbl:
        story.append(dev_tbl)
    else:
        story.append(Paragraph("No developmental milestones recorded yet.", styles["note"]))

    # 3. SPEECH AND LANGUAGE DIAGNOSTIC REPORT
    story.append(_section("3. SPEECH AND LANGUAGE DIAGNOSTIC REPORT", styles))
    sp_payload = speech.get("payload") or {}
    opme_rows = []
    for label, a_k, ao_k, m_k, mo_k in [
        ("Face", "faceAppearance", "faceAppearanceOther", "faceMovement", "faceMovementOther"),
        ("Lips", "lipAppearance", "lipAppearanceOther", "lipFunction", "lipFunctionOther"),
        ("Jaws (Mandible/Maxilla)", "jawAppearance", "jawAppearanceOther", "jawFunction", "jawFunctionOther"),
        ("Teeth", "teethAppearance", "teethAppearanceOther", "teethFunction", "teethFunctionOther"),
        ("Tongue", "tongueAppearance", "tongueAppearanceOther", "tongueFunction", "tongueFunctionOther"),
        ("Hard & Soft Palate", "palateAppearance", "palateAppearanceOther", "palateFunction", "palateFunctionOther"),
    ]:
        av = _pick(sp_payload, a_k, ao_k)
        mv = _pick(sp_payload, m_k, mo_k)
        if av or mv:
            opme_rows.append([label, av or "—", mv or "—"])

    prag_rows = []
    for label, nv_k, nvo_k, v_k, vo_k in [
        ("1. Greeting skills", "greetingNonVerbal", "greetingNonVerbalOther", "greetingVerbal", "greetingVerbalOther"),
        ("2. Labelling", "labellingNonVerbal", "labellingNonVerbalOther", "labellingVerbal", "labellingVerbalOther"),
        ("3. Requesting", "requestingNonVerbal", "requestingNonVerbalOther", "requestingVerbal", "requestingVerbalOther"),
        ("4. Turn taking", "turnTakingNonVerbal", "turnTakingNonVerbalOther", "turnTakingVerbal", "turnTakingVerbalOther"),
        ("5. Topic initiation", "topicInitiationNonVerbal", "topicInitiationNonVerbalOther", "topicInitiationVerbal", "topicInitiationVerbalOther"),
        ("6. Topic maintenance", "topicMaintenanceNonVerbal", "topicMaintenanceNonVerbalOther", "topicMaintenanceVerbal", "topicMaintenanceVerbalOther"),
        ("7. Narration", "narrationNonVerbal", "narrationNonVerbalOther", "narrationVerbal", "narrationVerbalOther"),
    ]:
        nv = _pick(sp_payload, nv_k, nvo_k)
        vv = _pick(sp_payload, v_k, vo_k)
        if nv or vv:
            prag_rows.append([label, nv or "—", vv or "—"])

    sp_added = False
    if opme_rows:
        sp_added = True
        story.append(Paragraph("Oral Peripheral Mechanism Examination (OPME)", styles["subhead"]))
        story.append(_grid_table(["Structure", "Appearance", "Movement / Function"], opme_rows, styles, [46 * mm, 64 * mm, 64 * mm]))
    if _fmt(sp_payload.get("opmeNote")):
        sp_added = True
        story.append(Spacer(1, 1.5 * mm))
        story.append(Paragraph(f"<b>Note:</b> {escape(_fmt(sp_payload.get('opmeNote')))}", styles["cell"]))

    sens_tbl = _kv_table([
        ("Auditory Skills", sp_payload.get("auditorySkills")),
        ("Visual Skills", sp_payload.get("visualSkills")),
        ("Tactile Skills", sp_payload.get("tactileSkills")),
        ("Speech & Language Stimulation", sp_payload.get("speechLanguageStimulation")),
    ], styles)
    if sens_tbl:
        sp_added = True
        story.append(Paragraph("Sensory & Environmental Factors", styles["subhead"]))
        story.append(sens_tbl)

    soc_tbl = _kv_table([
        ("Social Smile & Recognition", _pick(sp_payload, "socialSmile", "socialSmileOther")),
        ("Stranger Response & Discrimination", _pick(sp_payload, "strangerResponse", "strangerResponseOther")),
        ("Activity Shifting & Coordination", sp_payload.get("activityShifting")),
        ("Sitting Behavior & Attention Span", _pick(sp_payload, "sittingBehavior", "sittingBehaviorOther")),
        ("Emotional Regulation & Behaviors", sp_payload.get("emotionalRegulation")),
    ], styles)
    if soc_tbl:
        sp_added = True
        story.append(Paragraph("Social, Behavioral & Pre-Linguistic Profile", styles["subhead"]))
        story.append(soc_tbl)

    if prag_rows:
        sp_added = True
        story.append(Paragraph("Pragmatic Skills Matrix", styles["subhead"]))
        story.append(_grid_table(["Skill Area", "Non-Verbal", "Verbal"], prag_rows, styles, [52 * mm, 61 * mm, 61 * mm]))

    comm_tbl = _kv_table([
        ("Comprehension", sp_payload.get("comprehension") or speech.get("language_comprehension")),
        ("Expression", sp_payload.get("expression") or speech.get("expressive_language")),
        ("Speech Development / Vocabulary", " | ".join([x for x in [_fmt(speech.get("speech_development")), _fmt(speech.get("vocabulary"))] if x])),
        ("REELS (Receptive Language Age)", speech.get("receptive_age") or sp_payload.get("receptiveLanguageAge")),
        ("REELS (Expressive Language Age)", speech.get("expressive_age") or sp_payload.get("expressiveLanguageAge")),
        ("M-CHAT Interpretation", speech.get("mchat_interpretation") or _pick(sp_payload, "mchatInterpretation", "mchatInterpretationOther")),
        ("Provisional Diagnosis", speech.get("provisional_diagnosis") or sp_payload.get("provisionalDiagnosis")),
        ("Therapist Observations / Recommendations", " | ".join([x for x in [_fmt(speech.get("therapist_observations")), _fmt(speech.get("recommendations"))] if x])),
    ], styles)
    if comm_tbl:
        sp_added = True
        story.append(Paragraph("Communication Profile & Standardized Assessment", styles["subhead"]))
        story.append(comm_tbl)
    if not sp_added:
        story.append(Paragraph("No Speech and Language diagnostic report recorded yet.", styles["note"]))

    # 4. OCCUPATIONAL THERAPY EVALUATION REPORT
    story.append(_section("4. OCCUPATIONAL THERAPY EVALUATION REPORT", styles))
    ot_added = False
    ot_main = _kv_table([
        ("General Observation", ot.get("general_observation") or ot.get("therapist_observations")),
        ("Gross Motor Skills", ot.get("gross_motor_skills")),
        ("Fine Motor Skills", ot.get("fine_motor_skills")),
        ("Cognitive-Perceptual & Social", ot.get("cognitive_perceptual_social")),
        ("Hand-Eye Coordination / Independence", " | ".join([x for x in [_fmt(ot.get("hand_eye_coordination")), _fmt(ot.get("functional_independence"))] if x])),
    ], styles)
    if ot_main:
        ot_added = True
        story.append(ot_main)

    tsp_rows = [
        (lbl, _fmt(ot.get(col)))
        for lbl, col in [
            ("1. Seeking / Seeker", "seeking"),
            ("2. Avoiding / Avoider", "avoiding"),
            ("3. Sensitivity / Sensor", "sensitivity"),
            ("4. Registration / Bystander", "registration"),
            ("5. General Processing", "general_processing"),
            ("6. Auditory Processing", "auditory_processing"),
            ("7. Visual Processing", "visual_processing"),
            ("8. Touch Processing", "touch_processing"),
            ("9. Movement Processing", "movement_processing"),
            ("10. Oral / Behavioral Processing", "oral_behavioral_processing"),
        ]
        if _fmt(ot.get(col))
    ]
    if tsp_rows:
        ot_added = True
        story.append(Paragraph("Toddler Sensory Profile 2 Summary", styles["subhead"]))
        story.append(_grid_table(["Quadrant / Processing Domain", "Level / Result"], tsp_rows, styles, [82 * mm, 92 * mm]))

    adl_tbl = _kv_table([
        ("Play Classification", ot.get("play_classification")),
        ("Grooming & Hygiene", ot.get("grooming_hygiene") or ot.get("self_care_activities")),
        ("Eating & Feeding", ot.get("eating_feeding") or ot.get("daily_living_activities")),
        ("Bathing, Toileting & Dressing", ot.get("bathing_toileting_dressing")),
        ("OT Recommendations / Next Review", " | ".join([x for x in [_fmt(ot.get("recommendations")), _fmt(ot.get("next_review_date"))] if x])),
    ], styles)
    if adl_tbl:
        ot_added = True
        story.append(Paragraph("Play & Activities of Daily Living (ADL)", styles["subhead"]))
        story.append(adl_tbl)
    if not ot_added:
        story.append(Paragraph("No Occupational Therapy evaluation recorded yet.", styles["note"]))

    # 5. APPLIED BEHAVIOR ANALYSIS (ABA) REPORT
    story.append(_section("5. APPLIED BEHAVIOR ANALYSIS (ABA) REPORT", styles))
    aba_payload = aba.get("payload") or {}
    aba_rows = []
    for label, bk, tk in [
        ("Pre-Requisites", "prerequisitesBaseline", "prerequisitesTargets"),
        ("Mand / Requests", "mandBaseline", "mandTargets"),
        ("Joint Attention", "jointAttentionBaseline", "jointAttentionTargets"),
        ("Instruction Following & Body Parts", "instructionFollowingBaseline", "instructionFollowingTargets"),
        ("Receptive / Tactile Identification", "receptiveTactileBaseline", "receptiveTactileTargets"),
        ("Imitation (Gross/Fine/Oral)", "imitationBaseline", "imitationTargets"),
        ("Visual Performance & Matching", "visualPerformanceBaseline", "visualPerformanceTargets"),
        ("Echoics & Intraverbals", "echoicsBaseline", "echoicsTargets"),
        ("Behaviors to Target", "behaviorsBaseline", "behaviorsTargets"),
    ]:
        bv = _fmt(aba_payload.get(bk))
        tv = _fmt(aba_payload.get(tk))
        if bv or tv:
            aba_rows.append([label, bv or "—", tv or "—"])

    reinforcers = aba.get("identified_reinforcers") or aba_payload.get("identifiedReinforcers")
    if aba_rows or _fmt(reinforcers):
        if aba_rows:
            story.append(_grid_table(["Curriculum Area / Domain", "Baseline Performance", "Recommendations / Targets"], aba_rows, styles, [54 * mm, 60 * mm, 60 * mm]))
        if _fmt(reinforcers):
            story.append(Spacer(1, 2 * mm))
            story.append(_kv_table([("Identified Reinforcers", reinforcers)], styles))
    else:
        story.append(Paragraph("No ABA report recorded yet.", styles["note"]))

    # 6. RECOMMENDATIONS & TEAM SIGN-OFF
    story.append(_section("6. RECOMMENDATIONS & TEAM SIGN-OFF", styles))
    therapies = [
        lbl for lbl, key in [
            ("Occupational Therapy (OT)", "occupational_therapy"),
            ("Applied Behavior Analysis (ABA) Therapy", "aba_therapy"),
            ("Speech & Language Therapy", "speech_language_therapy"),
            ("Intensive Home Stimulation Program", "home_stimulation"),
            ("Parent Training & Education Program", "parent_training"),
            ("Regular Follow-up & Re-evaluation", "follow_up"),
        ] if rec.get(key)
    ]
    rec_tbl = _kv_table([
        ("Recommended Therapies", ", ".join(therapies)),
        ("Clinical Remarks", rec.get("remarks")),
        ("Head of Clinic / Consultant", " | ".join([x for x in [_fmt(rec.get("head_of_clinic")), _fmt(rec.get("designation")), _fmt(rec.get("centre_name")), _fmt(rec.get("centre_location"))] if x])),
        ("Speech Language Pathologist", rec.get("speech_pathologist")),
        ("Occupational Therapist", rec.get("occupational_therapist")),
        ("ABA Assessor / Behavior Analyst", rec.get("aba_assessor")),
    ], styles)
    if rec_tbl:
        story.append(rec_tbl)
    else:
        story.append(Paragraph("No recommendations or team sign-off recorded yet.", styles["note"]))

    # 7. PERIODIC PROGRESS & IMPROVEMENT SUMMARY
    story.append(_section("7. PERIODIC PROGRESS & IMPROVEMENT SUMMARY", styles))
    if assessments:
        a_rows = [
            [
                f"{_fmt(a.get('assessment_date'))}\n({a.get('assessment_period') or 'Assessment'})",
                _fmt(a.get("communication_score")) or "—",
                _fmt(a.get("social_skills_score")) or "—",
                _fmt(a.get("learning_score")) or "—",
                _fmt(a.get("daily_living_score")) or "—",
                _fmt(a.get("ot_score")) or "—",
                _fmt(a.get("speech_score")) or "—",
                _fmt(a.get("behavioural_score")) or "—",
                _fmt(a.get("overall_score")) or "—",
            ]
            for a in assessments
        ]
        story.append(_grid_table(["Date / Period", "Comm.", "Social", "Learn", "Daily", "OT", "Speech", "Behav.", "Overall"], a_rows, styles, [29 * mm, 17 * mm, 17 * mm, 17 * mm, 17 * mm, 16 * mm, 19 * mm, 20 * mm, 22 * mm]))
        story.append(Spacer(1, 3 * mm))

    if imp.get("has_comparison"):
        imp_rows = [[d["label"], f"{d['baseline']:.2f}", f"{d['latest']:.2f}", f"{d['change']:+.2f}" + (f" ({d['percent_change']:+.1f}%)" if d["percent_change"] is not None else "")] for d in imp.get("domains", [])]
        story.append(_grid_table(["Domain", "Previous", "Latest", "Change"], imp_rows, styles, [56 * mm, 38 * mm, 38 * mm, 42 * mm]))
    else:
        story.append(Paragraph(escape(imp.get("message") or "Sufficient historical data is not available to calculate improvement."), styles["note"]))

    # Include Behavioural & Special Ed updates if recorded
    extra_th = _kv_table([
        ("Behavioural Therapy Summary", " | ".join([x for x in [_fmt(behav.get("behavioural_observations")), _fmt(behav.get("strategies_used")), _fmt(behav.get("progress_observations"))] if x])),
        ("Special Education Summary", " | ".join([x for x in [_fmt(sped.get("learning_abilities")), _fmt(sped.get("individual_goals")), _fmt(sped.get("teacher_observations"))] if x])),
        ("Next Scheduled Review", pending_rems[0].get("due_date") if (pending_rems := [r for r in reminders if r.get("status") == "pending"]) else ""),
    ], styles)
    if extra_th:
        story.append(Spacer(1, 2 * mm))
        story.append(extra_th)

    student_label = f"Student: {student.get('student_name', '')} (ID #{student.get('student_id', '')})"
    doc.build(story, canvasmaker=lambda *args, **kwargs: NumberedCanvas(*args, student_label=student_label, **kwargs))
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
