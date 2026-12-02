"""Non-destructive, idempotent MySQL schema migrations for Vikasam Seva Foundation."""

from datetime import date, timedelta
import os
import mysql.connector
from werkzeug.security import generate_password_hash


def _add_months(dt, months):
    month = dt.month - 1 + months
    year = dt.year + month // 12
    month = month % 12 + 1
    if month == 12:
        next_first = date(year + 1, 1, 1)
    else:
        next_first = date(year, month + 1, 1)
    max_day = (next_first - timedelta(days=1)).day
    return date(year, month, min(dt.day, max_day))


def get_upload_root(base_dir):
    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return "/tmp/vikasam_uploads"
    return os.path.join(base_dir, "static", "uploads")


def _load_existing_schema(cursor):
    cursor.execute(
        """
        SELECT TABLE_NAME, COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
        """
    )
    existing_map = {}
    for tbl_name, col_name in cursor.fetchall():
        existing_map.setdefault(tbl_name.lower(), set()).add(col_name.lower())
    return existing_map


def _ensure_tables(cursor, existing_map, table_ddls):
    for table_name, ddl in table_ddls:
        if table_name.lower() not in existing_map:
            cursor.execute(ddl)
            existing_map[table_name.lower()] = set()


def _ensure_columns(cursor, existing_map, table_name, columns):
    tkey = table_name.lower()
    have = existing_map.get(tkey)
    if have is None:
        return
    # Skip column diffing for newly created tables that already contain full schema
    missing = [(col_name, col_def) for col_name, col_def in columns if col_name.lower() not in have]
    if not missing:
        return
    clauses = ", ".join(f"ADD COLUMN {col_name} {col_def}" for col_name, col_def in missing)
    cursor.execute(f"ALTER TABLE {table_name} {clauses}")
    for col_name, _ in missing:
        have.add(col_name.lower())


BASE_TABLE_DDLS = [
    (
        "admin",
        """
        CREATE TABLE IF NOT EXISTS admin (
            admin_id INT AUTO_INCREMENT PRIMARY KEY,
            admin_name VARCHAR(100) NOT NULL,
            email VARCHAR(100) UNIQUE NULL,
            password VARCHAR(255) NULL,
            username VARCHAR(80) UNIQUE NULL,
            phone VARCHAR(20) NULL,
            is_active TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    (
        "teachers",
        """
        CREATE TABLE IF NOT EXISTS teachers (
            teacher_id INT AUTO_INCREMENT PRIMARY KEY,
            teacher_name VARCHAR(100) NOT NULL,
            email VARCHAR(100) UNIQUE NULL,
            password VARCHAR(255) NULL,
            phone VARCHAR(15) NULL,
            username VARCHAR(80) UNIQUE NULL,
            specialization VARCHAR(120) NULL,
            is_active TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    (
        "parents",
        """
        CREATE TABLE IF NOT EXISTS parents (
            parent_id INT AUTO_INCREMENT PRIMARY KEY,
            parent_name VARCHAR(100) NOT NULL,
            email VARCHAR(100) UNIQUE NULL,
            password VARCHAR(255) NULL,
            phone VARCHAR(15) NULL,
            username VARCHAR(80) UNIQUE NULL,
            address TEXT NULL,
            is_active TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    (
        "students",
        """
        CREATE TABLE IF NOT EXISTS students (
            student_id INT AUTO_INCREMENT PRIMARY KEY,
            student_name VARCHAR(100) NOT NULL,
            age INT NULL,
            gender VARCHAR(20) NULL,
            parent_name VARCHAR(100) NULL,
            contact VARCHAR(15) NULL,
            diagnosis VARCHAR(255) NULL,
            treatment_details TEXT NULL,
            date_of_birth DATE NULL,
            assessment_date DATE NULL,
            preferred_language VARCHAR(50) NULL,
            informant VARCHAR(50) NULL,
            handedness VARCHAR(30) NULL,
            bowel_bladder VARCHAR(50) NULL,
            photo_path VARCHAR(255) NULL,
            parent_email VARCHAR(120) NULL,
            address TEXT NULL,
            parent_relationship VARCHAR(60) NULL,
            medical_history TEXT NULL,
            current_treatment TEXT NULL,
            medication_info TEXT NULL,
            previous_therapy_details TEXT NULL,
            special_requirements TEXT NULL,
            assigned_teacher_id INT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'active',
            is_deleted TINYINT(1) NOT NULL DEFAULT 0,
            deleted_at DATETIME NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        )
        """,
    ),
    (
        "case_history",
        """
        CREATE TABLE IF NOT EXISTS case_history (
            case_history_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            father_name VARCHAR(100) NULL,
            father_phone VARCHAR(15) NULL,
            mother_name VARCHAR(100) NULL,
            mother_phone VARCHAR(15) NULL,
            family_details TEXT NULL,
            siblings INT NULL,
            family_type VARCHAR(50) NULL,
            pregnancy_health TEXT NULL,
            pregnancy_complications TEXT NULL,
            medication TEXT NULL,
            prenatal_notes TEXT NULL,
            delivery_type VARCHAR(50) NULL,
            gestational_age VARCHAR(30) NULL,
            birth_weight VARCHAR(30) NULL,
            birth_cry VARCHAR(30) NULL,
            birth_complications TEXT NULL,
            perinatal_notes TEXT NULL,
            nicu_admission VARCHAR(20) NULL,
            nicu_duration VARCHAR(50) NULL,
            postnatal_complications TEXT NULL,
            development_notes TEXT NULL,
            medical_history TEXT NULL,
            surgical_history TEXT NULL,
            current_medication TEXT NULL,
            medical_notes TEXT NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            KEY idx_ch_student (student_id),
            CONSTRAINT fk_ch_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "developmental_history",
        """
        CREATE TABLE IF NOT EXISTS developmental_history (
            developmental_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            head_control VARCHAR(100) NULL,
            turning_over VARCHAR(100) NULL,
            sitting VARCHAR(100) NULL,
            walking VARCHAR(100) NULL,
            babbling VARCHAR(100) NULL,
            first_word VARCHAR(100) NULL,
            phrases VARCHAR(100) NULL,
            first_sentence VARCHAR(100) NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            additional_notes TEXT NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            KEY idx_dh_student (student_id),
            CONSTRAINT fk_dh_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "assessments",
        """
        CREATE TABLE IF NOT EXISTS assessments (
            assessment_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            assessment_date DATE NOT NULL,
            communication_score DECIMAL(5,2) NULL,
            social_skills_score DECIMAL(5,2) NULL,
            learning_score DECIMAL(5,2) NULL,
            daily_living_score DECIMAL(5,2) NULL,
            overall_score DECIMAL(5,2) NULL,
            recommendations TEXT NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            assessment_period VARCHAR(40) NULL DEFAULT 'Follow-Up',
            ot_score DECIMAL(5,2) NULL,
            speech_score DECIMAL(5,2) NULL,
            behavioural_score DECIMAL(5,2) NULL,
            teacher_observations TEXT NULL,
            areas_support TEXT NULL,
            next_assessment_date DATE NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            shared_at DATETIME NULL,
            verified_by_admin TINYINT(1) NOT NULL DEFAULT 0,
            created_by_id INT NULL,
            created_by_role VARCHAR(24) NULL,
            KEY idx_ass_student (student_id),
            CONSTRAINT fk_ass_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "occupational_therapy",
        """
        CREATE TABLE IF NOT EXISTS occupational_therapy (
            ot_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            general_observation TEXT NULL,
            gross_motor_skills TEXT NULL,
            fine_motor_skills TEXT NULL,
            cognitive_perceptual_social TEXT NULL,
            seeking VARCHAR(255) NULL,
            avoiding VARCHAR(255) NULL,
            sensitivity VARCHAR(255) NULL,
            registration VARCHAR(255) NULL,
            general_processing VARCHAR(255) NULL,
            auditory_processing VARCHAR(255) NULL,
            visual_processing VARCHAR(255) NULL,
            touch_processing VARCHAR(255) NULL,
            movement_processing VARCHAR(255) NULL,
            oral_behavioral_processing VARCHAR(255) NULL,
            play_classification TEXT NULL,
            grooming_hygiene TEXT NULL,
            eating_feeding TEXT NULL,
            bathing_toileting_dressing TEXT NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            hand_eye_coordination TEXT NULL,
            self_care_activities TEXT NULL,
            daily_living_activities TEXT NULL,
            functional_independence TEXT NULL,
            therapist_observations TEXT NULL,
            recommendations TEXT NULL,
            next_review_date DATE NULL,
            progress_score DECIMAL(5,2) NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            KEY idx_ot_student (student_id),
            CONSTRAINT fk_ot_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "speech_language_reports",
        """
        CREATE TABLE IF NOT EXISTS speech_language_reports (
            speech_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            payload_json LONGTEXT NOT NULL,
            provisional_diagnosis TEXT NULL,
            mchat_interpretation VARCHAR(120) NULL,
            receptive_age VARCHAR(120) NULL,
            expressive_age VARCHAR(120) NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            communication_skills TEXT NULL,
            speech_development TEXT NULL,
            language_comprehension TEXT NULL,
            expressive_language TEXT NULL,
            vocabulary TEXT NULL,
            therapist_observations TEXT NULL,
            recommendations TEXT NULL,
            progress_score DECIMAL(5,2) NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            KEY idx_speech_student (student_id),
            CONSTRAINT fk_speech_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "aba_reports",
        """
        CREATE TABLE IF NOT EXISTS aba_reports (
            aba_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            payload_json LONGTEXT NOT NULL,
            identified_reinforcers TEXT NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            KEY idx_aba_student (student_id),
            CONSTRAINT fk_aba_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "recommendations",
        """
        CREATE TABLE IF NOT EXISTS recommendations (
            recommendation_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            occupational_therapy TINYINT(1) DEFAULT 0,
            aba_therapy TINYINT(1) DEFAULT 0,
            speech_language_therapy TINYINT(1) DEFAULT 0,
            home_stimulation TINYINT(1) DEFAULT 0,
            parent_training TINYINT(1) DEFAULT 0,
            follow_up TINYINT(1) DEFAULT 0,
            head_of_clinic VARCHAR(100) NULL,
            designation VARCHAR(100) NULL,
            centre_name VARCHAR(150) NULL,
            speech_pathologist VARCHAR(100) NULL,
            occupational_therapist VARCHAR(100) NULL,
            aba_assessor VARCHAR(100) NULL,
            created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            remarks TEXT NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            centre_location VARCHAR(150) NULL,
            KEY idx_rec_student (student_id),
            CONSTRAINT fk_rec_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "reports",
        """
        CREATE TABLE IF NOT EXISTS reports (
            report_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NULL,
            teacher_id INT NULL,
            curriculum_area VARCHAR(100) NULL,
            baseline_performance TEXT NULL,
            recommendations TEXT NULL,
            report_date DATE NULL,
            KEY idx_rep_student (student_id),
            KEY idx_rep_teacher (teacher_id),
            CONSTRAINT fk_rep_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE,
            CONSTRAINT fk_rep_teacher_base FOREIGN KEY (teacher_id) REFERENCES teachers(teacher_id) ON DELETE SET NULL
        )
        """,
    ),
    (
        "feedback",
        """
        CREATE TABLE IF NOT EXISTS feedback (
            feedback_id INT AUTO_INCREMENT PRIMARY KEY,
            parent_id INT NULL,
            student_id INT NULL,
            feedback_message TEXT NOT NULL,
            feedback_date TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            sender_name VARCHAR(120) NULL,
            sender_role VARCHAR(30) NULL,
            sender_id INT NULL,
            category VARCHAR(80) DEFAULT 'General',
            status VARCHAR(30) NOT NULL DEFAULT 'open',
            admin_reply TEXT NULL,
            replied_at DATETIME NULL,
            KEY idx_fb_parent (parent_id),
            KEY idx_fb_student (student_id),
            CONSTRAINT fk_fb_parent_base FOREIGN KEY (parent_id) REFERENCES parents(parent_id) ON DELETE SET NULL,
            CONSTRAINT fk_fb_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "share_logs",
        """
        CREATE TABLE IF NOT EXISTS share_logs (
            share_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            shared_by VARCHAR(120) NOT NULL,
            recipient_name VARCHAR(120) NULL,
            recipient_contact VARCHAR(120) NULL,
            channel VARCHAR(40) NULL,
            shared_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
            parent_id INT NULL,
            assessment_id INT NULL,
            report_summary TEXT NULL,
            shared_sections_json TEXT NULL,
            KEY idx_share_student (student_id),
            CONSTRAINT fk_share_student_base FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "parent_student_links",
        """
        CREATE TABLE IF NOT EXISTS parent_student_links (
            link_id INT AUTO_INCREMENT PRIMARY KEY,
            parent_id INT NOT NULL,
            student_id INT NOT NULL,
            relationship VARCHAR(60) NULL,
            can_view_reports TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_parent_student (parent_id, student_id),
            CONSTRAINT fk_psl_parent FOREIGN KEY (parent_id) REFERENCES parents(parent_id) ON DELETE CASCADE,
            CONSTRAINT fk_psl_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "educational_history",
        """
        CREATE TABLE IF NOT EXISTS educational_history (
            edu_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            school_name VARCHAR(150) NULL,
            grade_level VARCHAR(80) NULL,
            learning_medium VARCHAR(80) NULL,
            attendance_pattern VARCHAR(120) NULL,
            academic_strengths TEXT NULL,
            academic_challenges TEXT NULL,
            support_received TEXT NULL,
            notes TEXT NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_edu_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "clinical_domain_assessments",
        """
        CREATE TABLE IF NOT EXISTS clinical_domain_assessments (
            domain_assess_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            domain_key VARCHAR(40) NOT NULL,
            assessment_date DATE NULL,
            score DECIMAL(5,2) NULL,
            observations TEXT NULL,
            strengths TEXT NULL,
            challenges TEXT NULL,
            strategies TEXT NULL,
            recommendations TEXT NULL,
            payload_json LONGTEXT NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            created_by_name VARCHAR(120) NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_cda_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "behavioural_therapy",
        """
        CREATE TABLE IF NOT EXISTS behavioural_therapy (
            behaviour_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            therapy_date DATE NULL,
            behavioural_observations TEXT NULL,
            social_interaction TEXT NULL,
            attention_concentration TEXT NULL,
            emotional_regulation TEXT NULL,
            identified_challenges TEXT NULL,
            strategies_used TEXT NULL,
            progress_observations TEXT NULL,
            recommendations TEXT NULL,
            progress_score DECIMAL(5,2) NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_bt_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "special_education",
        """
        CREATE TABLE IF NOT EXISTS special_education (
            special_ed_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            session_date DATE NULL,
            learning_abilities TEXT NULL,
            academic_skills TEXT NULL,
            cognitive_development TEXT NULL,
            individual_goals TEXT NULL,
            activities_completed TEXT NULL,
            teacher_observations TEXT NULL,
            recommendations TEXT NULL,
            progress_score DECIMAL(5,2) NULL,
            is_draft TINYINT(1) NOT NULL DEFAULT 0,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            CONSTRAINT fk_se_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "assessment_reminders",
        """
        CREATE TABLE IF NOT EXISTS assessment_reminders (
            reminder_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            teacher_id INT NULL,
            reminder_type VARCHAR(30) NOT NULL,
            base_assessment_date DATE NOT NULL,
            due_date DATE NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'pending',
            message VARCHAR(255) NOT NULL,
            completed_at DATETIME NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_student_reminder (student_id, reminder_type, base_assessment_date),
            CONSTRAINT fk_rem_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
    (
        "student_documents",
        """
        CREATE TABLE IF NOT EXISTS student_documents (
            doc_id INT AUTO_INCREMENT PRIMARY KEY,
            student_id INT NOT NULL,
            title VARCHAR(150) NOT NULL,
            doc_type VARCHAR(60) NULL,
            file_path VARCHAR(255) NOT NULL,
            uploaded_by VARCHAR(120) NULL,
            shared_with_parent TINYINT(1) NOT NULL DEFAULT 0,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_doc_student FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
        )
        """,
    ),
]


COLUMN_UPGRADES = {
    "admin": [
        ("admin_name", "VARCHAR(100) NULL"),
        ("email", "VARCHAR(100) UNIQUE NULL"),
        ("password", "VARCHAR(255) NULL"),
        ("username", "VARCHAR(80) UNIQUE NULL"),
        ("phone", "VARCHAR(20) NULL"),
        ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
        ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
    ],
    "teachers": [
        ("teacher_name", "VARCHAR(100) NULL"),
        ("email", "VARCHAR(100) UNIQUE NULL"),
        ("password", "VARCHAR(255) NULL"),
        ("phone", "VARCHAR(15) NULL"),
        ("username", "VARCHAR(80) UNIQUE NULL"),
        ("specialization", "VARCHAR(120) NULL"),
        ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
        ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
    ],
    "parents": [
        ("parent_name", "VARCHAR(100) NULL"),
        ("email", "VARCHAR(100) UNIQUE NULL"),
        ("password", "VARCHAR(255) NULL"),
        ("phone", "VARCHAR(15) NULL"),
        ("username", "VARCHAR(80) UNIQUE NULL"),
        ("address", "TEXT NULL"),
        ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
        ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
    ],
    "students": [
        ("student_name", "VARCHAR(100) NULL"),
        ("age", "INT NULL"),
        ("gender", "VARCHAR(20) NULL"),
        ("parent_name", "VARCHAR(100) NULL"),
        ("contact", "VARCHAR(15) NULL"),
        ("diagnosis", "VARCHAR(255) NULL"),
        ("treatment_details", "TEXT NULL"),
        ("date_of_birth", "DATE NULL"),
        ("assessment_date", "DATE NULL"),
        ("preferred_language", "VARCHAR(50) NULL"),
        ("informant", "VARCHAR(50) NULL"),
        ("handedness", "VARCHAR(30) NULL"),
        ("bowel_bladder", "VARCHAR(50) NULL"),
        ("photo_path", "VARCHAR(255) NULL"),
        ("parent_email", "VARCHAR(120) NULL"),
        ("address", "TEXT NULL"),
        ("parent_relationship", "VARCHAR(60) NULL"),
        ("medical_history", "TEXT NULL"),
        ("current_treatment", "TEXT NULL"),
        ("medication_info", "TEXT NULL"),
        ("previous_therapy_details", "TEXT NULL"),
        ("special_requirements", "TEXT NULL"),
        ("assigned_teacher_id", "INT NULL"),
        ("status", "VARCHAR(24) NOT NULL DEFAULT 'active'"),
        ("is_deleted", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("deleted_at", "DATETIME NULL"),
        ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
        ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    ],
    "assessments": [
        ("assessment_period", "VARCHAR(40) NULL DEFAULT 'Follow-Up'"),
        ("ot_score", "DECIMAL(5,2) NULL"),
        ("speech_score", "DECIMAL(5,2) NULL"),
        ("behavioural_score", "DECIMAL(5,2) NULL"),
        ("teacher_observations", "TEXT NULL"),
        ("areas_support", "TEXT NULL"),
        ("next_assessment_date", "DATE NULL"),
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("shared_with_parent", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("shared_at", "DATETIME NULL"),
        ("verified_by_admin", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("created_by_id", "INT NULL"),
        ("created_by_role", "VARCHAR(24) NULL"),
    ],
    "case_history": [
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    ],
    "developmental_history": [
        ("additional_notes", "TEXT NULL"),
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    ],
    "occupational_therapy": [
        ("hand_eye_coordination", "TEXT NULL"),
        ("self_care_activities", "TEXT NULL"),
        ("daily_living_activities", "TEXT NULL"),
        ("functional_independence", "TEXT NULL"),
        ("therapist_observations", "TEXT NULL"),
        ("recommendations", "TEXT NULL"),
        ("next_review_date", "DATE NULL"),
        ("progress_score", "DECIMAL(5,2) NULL"),
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("shared_with_parent", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
    ],
    "speech_language_reports": [
        ("communication_skills", "TEXT NULL"),
        ("speech_development", "TEXT NULL"),
        ("language_comprehension", "TEXT NULL"),
        ("expressive_language", "TEXT NULL"),
        ("vocabulary", "TEXT NULL"),
        ("therapist_observations", "TEXT NULL"),
        ("recommendations", "TEXT NULL"),
        ("progress_score", "DECIMAL(5,2) NULL"),
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("shared_with_parent", "TINYINT(1) NOT NULL DEFAULT 0"),
    ],
    "aba_reports": [
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("shared_with_parent", "TINYINT(1) NOT NULL DEFAULT 0"),
    ],
    "recommendations": [
        ("centre_location", "VARCHAR(150) NULL"),
        ("remarks", "TEXT NULL"),
        ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
    ],
    "feedback": [
        ("sender_name", "VARCHAR(120) NULL"),
        ("sender_role", "VARCHAR(30) NULL"),
        ("sender_id", "INT NULL"),
        ("category", "VARCHAR(80) NULL DEFAULT 'General'"),
        ("status", "VARCHAR(30) NOT NULL DEFAULT 'open'"),
        ("admin_reply", "TEXT NULL"),
        ("replied_at", "DATETIME NULL"),
    ],
    "share_logs": [
        ("parent_id", "INT NULL"),
        ("assessment_id", "INT NULL"),
        ("report_summary", "TEXT NULL"),
        ("shared_sections_json", "TEXT NULL"),
    ],
}


def run_migrations(get_db_connection, base_dir):
    """Apply additive schema migrations and ensure upload folders exist."""
    upload_root = get_upload_root(base_dir)
    for sub in ("photos", "documents"):
        try:
            os.makedirs(os.path.join(upload_root, sub), exist_ok=True)
        except OSError:
            pass

    db = get_db_connection()
    cursor = db.cursor()
    try:
        # 1. Inspect entire schema in ONE query (fast over WAN / Aiven TLS)
        existing_map = _load_existing_schema(cursor)
        newly_created = {t.lower() for t, _ in BASE_TABLE_DDLS if t.lower() not in existing_map}

        # 2. Create any missing tables (base + normalized)
        _ensure_tables(cursor, existing_map, BASE_TABLE_DDLS)

        # 3. For any pre-existing tables, batch-add missing columns in a single ALTER TABLE per table
        for tbl_name, cols in COLUMN_UPGRADES.items():
            if tbl_name.lower() in newly_created:
                continue
            _ensure_columns(cursor, existing_map, tbl_name, cols)

        # 4. If a legacy students table had `name` instead of `student_name`, backfill `student_name`
        stu_cols = existing_map.get("students", set())
        if "name" in stu_cols and "student_name" in stu_cols:
            cursor.execute("UPDATE students SET student_name = name WHERE (student_name IS NULL OR student_name = '') AND name IS NOT NULL")

        # 5. Fast check for missing reminders or empty admin table (1 round-trip when already initialized)
        cursor.execute(
            """
            SELECT (SELECT COUNT(*) FROM admin),
                   EXISTS(
                       SELECT 1 FROM students s
                       WHERE s.is_deleted = 0
                         AND s.student_name IS NOT NULL
                         AND NOT EXISTS (SELECT 1 FROM assessment_reminders ar WHERE ar.student_id = s.student_id)
                   )
            """
        )
        admin_cnt, needs_rem_backfill = cursor.fetchone()

        if needs_rem_backfill:
            cursor.execute(
                """
                SELECT s.student_id, s.student_name, s.assigned_teacher_id,
                       COALESCE((SELECT MAX(a.assessment_date) FROM assessments a WHERE a.student_id = s.student_id AND a.is_draft = 0), s.assessment_date) AS last_date
                FROM students s
                WHERE s.is_deleted = 0
                  AND s.student_name IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM assessment_reminders ar WHERE ar.student_id = s.student_id)
                """
            )
            rem_rows = []
            for sid, sname, tid, last_dt in cursor.fetchall():
                if not last_dt:
                    continue
                for months, rtype in ((3, "3-Month"), (6, "6-Month")):
                    due = _add_months(last_dt, months)
                    msg = f"{sname} is due for a {months}-month progress assessment."
                    rem_rows.append((sid, tid, rtype, last_dt, due, msg))
            if rem_rows:
                cursor.executemany(
                    """
                    INSERT IGNORE INTO assessment_reminders
                        (student_id, teacher_id, reminder_type, base_assessment_date, due_date, status, message)
                    VALUES (%s, %s, %s, %s, %s, 'pending', %s)
                    """,
                    rem_rows,
                )

        # 6. Seed initial Admin account only if admin table is completely empty
        if admin_cnt == 0:
            admin_email = os.getenv("VIKASAM_DEFAULT_ADMIN_EMAIL", "admin@vikasam.org")
            admin_pass = os.getenv("VIKASAM_DEFAULT_ADMIN_PASSWORD", "Vikasam@2026")
            cursor.execute(
                "INSERT INTO admin (admin_name, email, username, password, is_active) VALUES (%s, %s, %s, %s, 1)",
                ("Vikasam Admin", admin_email, "admin", generate_password_hash(admin_pass)),
            )

        db.commit()
    finally:
        cursor.close()
        db.close()
