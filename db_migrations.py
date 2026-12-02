"""Non-destructive, idempotent MySQL schema migrations for Vikasam Seva Foundation."""

from datetime import date, timedelta
import os
import mysql.connector


def _add_months(dt, months):
    month = dt.month - 1 + months
    year = dt.year + month // 12
    month = month % 12 + 1
    # Clamp day to end of target month
    if month == 12:
        next_first = date(year + 1, 1, 1)
    else:
        next_first = date(year, month + 1, 1)
    max_day = (next_first - timedelta(days=1)).day
    return date(year, month, min(dt.day, max_day))


def _column_exists(cursor, table_name, column_name):
    cursor.execute(
        """
        SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        (table_name, column_name),
    )
    return cursor.fetchone()[0] > 0


def _ensure_columns(cursor, table_name, columns):
    for col_name, col_def in columns:
        if not _column_exists(cursor, table_name, col_name):
            cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


def get_upload_root(base_dir):
    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return "/tmp/vikasam_uploads"
    return os.path.join(base_dir, "static", "uploads")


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
        # 1. Extend user tables (admin, teachers, parents) with username & active status
        _ensure_columns(
            cursor,
            "admin",
            [
                ("username", "VARCHAR(80) UNIQUE NULL"),
                ("phone", "VARCHAR(20) NULL"),
                ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
                ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
            ],
        )
        _ensure_columns(
            cursor,
            "teachers",
            [
                ("username", "VARCHAR(80) UNIQUE NULL"),
                ("specialization", "VARCHAR(120) NULL"),
                ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
                ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
            ],
        )
        _ensure_columns(
            cursor,
            "parents",
            [
                ("username", "VARCHAR(80) UNIQUE NULL"),
                ("address", "TEXT NULL"),
                ("is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
                ("created_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP"),
            ],
        )

        # 2. Extend students table for full registration, medical/treatment, assignment, and safe archival
        _ensure_columns(
            cursor,
            "students",
            [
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
        )

        # 3. Extend assessments table for all 8 domains, period tracking, observations, sharing, drafts
        _ensure_columns(
            cursor,
            "assessments",
            [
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
        )

        # 4. Extend existing clinical tables with draft, shared, review date, & observations support
        _ensure_columns(
            cursor,
            "case_history",
            [
                ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
                ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
            ],
        )
        _ensure_columns(
            cursor,
            "developmental_history",
            [
                ("additional_notes", "TEXT NULL"),
                ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
                ("updated_at", "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
            ],
        )
        _ensure_columns(
            cursor,
            "occupational_therapy",
            [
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
        )
        _ensure_columns(
            cursor,
            "speech_language_reports",
            [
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
        )
        _ensure_columns(
            cursor,
            "aba_reports",
            [
                ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
                ("shared_with_parent", "TINYINT(1) NOT NULL DEFAULT 0"),
            ],
        )
        _ensure_columns(
            cursor,
            "recommendations",
            [
                ("centre_location", "VARCHAR(150) NULL"),
                ("remarks", "TEXT NULL"),
                ("is_draft", "TINYINT(1) NOT NULL DEFAULT 0"),
            ],
        )

        # 5. Extend feedback & share_logs
        _ensure_columns(
            cursor,
            "feedback",
            [
                ("sender_name", "VARCHAR(120) NULL"),
                ("sender_role", "VARCHAR(30) NULL"),
                ("sender_id", "INT NULL"),
                ("category", "VARCHAR(80) NULL DEFAULT 'General'"),
                ("status", "VARCHAR(30) NOT NULL DEFAULT 'open'"),
                ("admin_reply", "TEXT NULL"),
                ("replied_at", "DATETIME NULL"),
            ],
        )
        _ensure_columns(
            cursor,
            "share_logs",
            [
                ("parent_id", "INT NULL"),
                ("assessment_id", "INT NULL"),
                ("report_summary", "TEXT NULL"),
                ("shared_sections_json", "TEXT NULL"),
            ],
        )

        # 6. Create new normalized tables
        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        cursor.execute(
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
            """
        )

        # 7. Idempotently generate missing 3-month and 6-month reminders for existing active students
        cursor.execute(
            """
            SELECT s.student_id, s.student_name, s.assigned_teacher_id,
                   COALESCE((SELECT MAX(a.assessment_date) FROM assessments a WHERE a.student_id = s.student_id AND a.is_draft = 0), s.assessment_date) AS last_date
            FROM students s
            WHERE s.is_deleted = 0
            """
        )
        for sid, sname, tid, last_dt in cursor.fetchall():
            if not last_dt:
                continue
            for months, rtype in ((3, "3-Month"), (6, "6-Month")):
                due = _add_months(last_dt, months)
                msg = f"{sname} is due for a {months}-month progress assessment."
                cursor.execute(
                    """
                    INSERT IGNORE INTO assessment_reminders
                        (student_id, teacher_id, reminder_type, base_assessment_date, due_date, status, message)
                    VALUES (%s, %s, %s, %s, %s, 'pending', %s)
                    """,
                    (sid, tid, rtype, last_dt, due, msg),
                )

        db.commit()
    finally:
        cursor.close()
        db.close()
