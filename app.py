"""Vikasam Seva Foundation – Autism Support and Management System (Flask Backend)."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import wraps
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse
import uuid

from flask import Flask, Response, g, jsonify, render_template, request, send_from_directory, session
from flask_cors import CORS
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
import mysql.connector
from mysql.connector import pooling
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from db_migrations import _add_months, get_upload_root, run_migrations
from pdf_generator import build_student_pdf


BASE_DIR = Path(__file__).resolve().parent


def _load_local_env():
    env_path = BASE_DIR / ".env"
    if not env_path.is_file():
        return
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except OSError:
        pass


_load_local_env()

TEMPLATE_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
UPLOAD_ROOT = Path(get_upload_root(str(BASE_DIR)))

app = Flask(
    __name__,
    template_folder=str(TEMPLATE_DIR),
    static_folder=str(STATIC_DIR),
)
app.secret_key = os.getenv("VIKASAM_SECRET_KEY", "vikasam-seva-foundation-secret-key-2026")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400 if IS_VERCEL else 0
CORS(app, supports_credentials=True)

TOKEN_SERIALIZER = URLSafeTimedSerializer(app.secret_key, salt="vsf-session-token")
ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "webp"}
ALLOWED_DOC_EXT = {"pdf", "png", "jpg", "jpeg", "doc", "docx"}

_MIGRATIONS_DONE = False
_POOLS = {}
_POOL_LOCK = threading.Lock()
_CONN_LAST_OK = {}
_USER_CACHE = {}
_USER_CACHE_TTL = 30.0


def _is_db_configured():
    if os.getenv("VIKASAM_DB_URL") or os.getenv("DATABASE_URL") or os.getenv("MYSQL_URL"):
        return True
    if not IS_VERCEL:
        return True
    return bool(os.getenv("VIKASAM_DB_HOST") or os.getenv("DB_HOST") or os.getenv("MYSQL_HOST"))


def _build_db_kwargs():
    db_url = os.getenv("VIKASAM_DB_URL") or os.getenv("DATABASE_URL") or os.getenv("MYSQL_URL")
    if db_url:
        parsed = urlparse(db_url)
        qs = parse_qs(parsed.query or "")
        ssl_mode = (qs.get("ssl-mode") or qs.get("sslmode") or [os.getenv("VIKASAM_DB_SSL", "")])[0].lower()
        kwargs = {
            "host": parsed.hostname or "localhost",
            "port": parsed.port or 3306,
            "user": unquote(parsed.username or ""),
            "password": unquote(parsed.password or ""),
            "database": (parsed.path or "/vikasam_db").lstrip("/") or "vikasam_db",
            "connection_timeout": 10,
            "autocommit": True,
        }
        if ssl_mode in ("false", "0", "disabled", "disable"):
            kwargs["ssl_disabled"] = True
        return kwargs

    host = os.getenv("VIKASAM_DB_HOST") or os.getenv("DB_HOST") or os.getenv("MYSQL_HOST") or ("localhost" if not IS_VERCEL else "")
    if not host:
        raise RuntimeError(
            "Cloud MySQL database is not configured on Vercel. Set VIKASAM_DB_HOST, VIKASAM_DB_PORT, "
            "VIKASAM_DB_USER, VIKASAM_DB_PASSWORD, and VIKASAM_DB_NAME (or VIKASAM_DB_URL / DATABASE_URL) "
            "in Vercel Environment Variables."
        )
    port_raw = os.getenv("VIKASAM_DB_PORT") or os.getenv("DB_PORT") or os.getenv("MYSQL_PORT") or "3306"
    kwargs = {
        "host": host,
        "port": int(port_raw),
        "user": os.getenv("VIKASAM_DB_USER") or os.getenv("DB_USER") or os.getenv("MYSQL_USER") or "root",
        "password": os.getenv("VIKASAM_DB_PASSWORD") or os.getenv("DB_PASSWORD") or os.getenv("MYSQL_PASSWORD") or "",
        "database": os.getenv("VIKASAM_DB_NAME") or os.getenv("DB_NAME") or os.getenv("MYSQL_DATABASE") or "vikasam_db",
        "connection_timeout": 10,
        "autocommit": True,
    }
    ssl_flag = (os.getenv("VIKASAM_DB_SSL") or "").strip().lower()
    if ssl_flag in ("false", "0", "disabled", "disable"):
        kwargs["ssl_disabled"] = True
    return kwargs


def _get_or_create_pool(kwargs):
    key = (
        kwargs.get("host"),
        kwargs.get("port"),
        kwargs.get("user"),
        kwargs.get("password"),
        kwargs.get("database"),
        kwargs.get("ssl_disabled", False),
    )
    with _POOL_LOCK:
        pool = _POOLS.get(key)
        if pool is not None:
            return pool
        pool_name = f"vsf_{len(_POOLS)}"
        pool_sz = 1 if IS_VERCEL else 2
        try:
            pool = pooling.MySQLConnectionPool(
                pool_name=pool_name,
                pool_size=pool_sz,
                pool_reset_session=False,
                **kwargs,
            )
        except mysql.connector.Error as err:
            if err.errno == 1049 and kwargs.get("database"):
                db_name = str(kwargs["database"])
                if not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
                    raise
                no_db_kwargs = {k: v for k, v in kwargs.items() if k != "database"}
                tmp_conn = mysql.connector.connect(**no_db_kwargs)
                tmp_cur = tmp_conn.cursor()
                try:
                    tmp_cur.execute(
                        f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                    tmp_conn.commit()
                finally:
                    tmp_cur.close()
                    tmp_conn.close()
                pool = pooling.MySQLConnectionPool(
                    pool_name=pool_name,
                    pool_size=pool_sz,
                    pool_reset_session=False,
                    **kwargs,
                )
            else:
                raise
        _POOLS[key] = pool
        return pool


def _raw_db_connection():
    kwargs = _build_db_kwargs()
    pool = _get_or_create_pool(kwargs)
    try:
        conn = pool.get_connection()
    except pooling.PoolError:
        return mysql.connector.connect(**kwargs)
    inner_id = id(getattr(conn, "_cnx", conn))
    now = time.monotonic()
    if now - _CONN_LAST_OK.get(inner_id, 0.0) > 20.0:
        try:
            conn.ping(reconnect=True, attempts=1, delay=0)
        except mysql.connector.Error:
            try:
                conn.close()
            except Exception:
                pass
            return mysql.connector.connect(**kwargs)
    _CONN_LAST_OK[inner_id] = now
    return conn


def _ensure_db_initialized():
    global _MIGRATIONS_DONE
    if _MIGRATIONS_DONE:
        return
    if os.getenv("VIKASAM_SKIP_STARTUP_MIGRATIONS") == "1":
        _MIGRATIONS_DONE = True
        return
    run_migrations(_raw_db_connection, str(BASE_DIR))
    _MIGRATIONS_DONE = True


def get_db_connection():
    _ensure_db_initialized()
    return _raw_db_connection()


@app.errorhandler(RuntimeError)
def _handle_runtime_error(err):
    if request.path.startswith("/api/"):
        return jsonify({"status": "error", "message": str(err)}), 503
    return Response(str(err), status=503, mimetype="text/plain")


@app.errorhandler(mysql.connector.Error)
def _handle_mysql_error(err):
    if request.path.startswith("/api/"):
        return jsonify({"status": "error", "message": f"Database error: {err}"}), 500
    return Response(f"Database error: {err}", status=500, mimetype="text/plain")


# Run safe additive migrations eagerly on local startup (lazy on Vercel cold starts)
if not IS_VERCEL:
    _ensure_db_initialized()


# --------------------------------------------------
# SERIALIZATION & VALIDATION HELPERS
# --------------------------------------------------

def _ser(val):
    if isinstance(val, (date, datetime)):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, Decimal):
        return float(val)
    return val


def _ser_row(row):
    if not row:
        return None
    return {k: _ser(v) for k, v in row.items()}


def _clean_str(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _clean_date(val):
    s = _clean_str(val)
    if not s:
        return None
    datetime.strptime(s[:10], "%Y-%m-%d")
    return s[:10]


def _clean_int(val):
    if val is None or str(val).strip() == "":
        return None
    return int(val)


def _clean_score(val):
    if val is None or str(val).strip() == "":
        return None
    num = float(val)
    if num < 0 or num > 100:
        raise ValueError("Assessment scores must be between 0 and 100.")
    return round(num, 2)


def _calc_age_from_dob(dob_str):
    if not dob_str:
        return None
    dob = datetime.strptime(dob_str[:10], "%Y-%m-%d").date()
    today = date.today()
    return max(0, today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day)))


def _verify_password(stored, plain):
    if not stored or plain is None:
        return False
    if stored.startswith(("scrypt:", "pbkdf2:")):
        return check_password_hash(stored, plain)
    return stored == plain


def _issue_token(user_info):
    return TOKEN_SERIALIZER.dumps(user_info)


def _decode_token(token, max_age=60 * 60 * 24 * 30):
    if not token:
        return None
    try:
        return TOKEN_SERIALIZER.loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def _lookup_user(role, user_id):
    cache_key = (role, user_id)
    now = time.monotonic()
    cached = _USER_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _USER_CACHE_TTL:
        return dict(cached[1])
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if role == "admin":
            cursor.execute("SELECT admin_id AS id, admin_name AS name, email, username, phone, is_active FROM admin WHERE admin_id = %s", (user_id,))
        elif role == "teacher":
            cursor.execute("SELECT teacher_id AS id, teacher_name AS name, email, username, phone, specialization, is_active FROM teachers WHERE teacher_id = %s", (user_id,))
        elif role == "parent":
            cursor.execute("SELECT parent_id AS id, parent_name AS name, email, username, phone, address, is_active FROM parents WHERE parent_id = %s", (user_id,))
        else:
            return None
        row = cursor.fetchone()
        if not row or not row.get("is_active", 1):
            _USER_CACHE.pop(cache_key, None)
            return None
        row["role"] = role
        out = _ser_row(row)
        _USER_CACHE[cache_key] = (now, out)
        return dict(out)
    finally:
        cursor.close()
        db.close()


def _extract_user():
    auth_header = request.headers.get("Authorization", "")
    token = ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    elif session.get("auth_token"):
        token = session.get("auth_token")
    payload = _decode_token(token)
    if not payload:
        return None
    max_age = 60 * 60 * 24 * 30 if payload.get("remember") else 60 * 60 * 24
    payload = _decode_token(token, max_age=max_age)
    if not payload:
        return None
    return _lookup_user(payload.get("role"), payload.get("id"))


def require_roles(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _extract_user()
            if not user:
                return jsonify({"status": "error", "message": "Authentication required."}), 401
            if roles and user.get("role") not in roles:
                return jsonify({"status": "error", "message": "Access denied for your role."}), 403
            g.current_user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def _can_access_student(cursor, user, student_id):
    role = user["role"]
    if role == "admin":
        return True
    if role == "teacher":
        cursor.execute(
            "SELECT assigned_teacher_id FROM students WHERE student_id = %s AND is_deleted = 0",
            (student_id,),
        )
        row = cursor.fetchone()
        if not row:
            return False
        assigned = row["assigned_teacher_id"] if isinstance(row, dict) else row[0]
        return assigned is None or int(assigned) == int(user["id"])
    if role == "parent":
        cursor.execute(
            "SELECT can_view_reports FROM parent_student_links WHERE parent_id = %s AND student_id = %s",
            (user["id"], student_id),
        )
        row = cursor.fetchone()
        if not row:
            return False
        can_view = row["can_view_reports"] if isinstance(row, dict) else row[0]
        return bool(can_view)
    return False


def _sync_reminders_for_student(cursor, student_id, student_name, teacher_id, base_date_str, custom_next_str=None):
    if not base_date_str:
        return
    base_dt = datetime.strptime(base_date_str[:10], "%Y-%m-%d").date()
    for months, rtype in ((3, "3-Month"), (6, "6-Month")):
        due_dt = _add_months(base_dt, months)
        msg = f"{student_name} is due for a {months}-month progress assessment."
        cursor.execute(
            """
            INSERT IGNORE INTO assessment_reminders
                (student_id, teacher_id, reminder_type, base_assessment_date, due_date, status, message)
            VALUES (%s, %s, %s, %s, %s, 'pending', %s)
            """,
            (student_id, teacher_id, rtype, base_dt, due_dt, msg),
        )
    if custom_next_str:
        custom_dt = datetime.strptime(custom_next_str[:10], "%Y-%m-%d").date()
        msg = f"{student_name} is scheduled for a follow-up assessment."
        cursor.execute(
            """
            INSERT IGNORE INTO assessment_reminders
                (student_id, teacher_id, reminder_type, base_assessment_date, due_date, status, message)
            VALUES (%s, %s, 'Scheduled', %s, %s, 'pending', %s)
            """,
            (student_id, teacher_id, base_dt, custom_dt, msg),
        )


def _compute_improvement(assessments, period_filter="all"):
    completed = [a for a in assessments if not a.get("is_draft")]
    if len(completed) < 2:
        msg = (
            "Sufficient historical data is not available to calculate improvement."
            if len(completed) == 0
            else f"Only one assessment record ({completed[0].get('assessment_date')}) is available. At least two dated assessments are required to measure improvement."
        )
        return {
            "has_comparison": False,
            "assessment_count": len(completed),
            "message": msg,
            "domains": [],
            "improved_areas": [],
            "support_areas": [],
        }

    baseline = completed[0]
    latest = completed[-1]
    if period_filter in ("3-month", "6-month"):
        target_days = 90 if period_filter == "3-month" else 180
        b_dt = datetime.strptime(baseline["assessment_date"], "%Y-%m-%d").date()
        candidates = [
            a for a in completed[1:]
            if (datetime.strptime(a["assessment_date"], "%Y-%m-%d").date() - b_dt).days >= target_days - 20
        ]
        if candidates:
            latest = candidates[0]

    domain_defs = [
        ("communication_score", "Communication Development"),
        ("social_skills_score", "Social Skills"),
        ("learning_score", "Learning Abilities"),
        ("daily_living_score", "Daily Living Skills"),
        ("ot_score", "Occupational Therapy"),
        ("speech_score", "Speech & Language Therapy"),
        ("behavioural_score", "Behavioural Development"),
        ("overall_score", "Overall Progress"),
    ]
    domains = []
    improved_areas = []
    support_areas = []

    for key, label in domain_defs:
        b_val = baseline.get(key)
        l_val = latest.get(key)
        if b_val is None or l_val is None:
            continue
        b_num = float(b_val)
        l_num = float(l_val)
        change = round(l_num - b_num, 2)
        pct = round((change / b_num) * 100.0, 1) if b_num > 0 else None
        domains.append({
            "key": key,
            "label": label,
            "baseline": b_num,
            "latest": l_num,
            "change": change,
            "percent_change": pct,
        })
        if key != "overall_score":
            if change > 0:
                improved_areas.append(f"{label} ({change:+.1f})")
            elif change <= 0 or l_num < 50:
                support_areas.append(f"{label} ({l_num:.1f})")

    return {
        "has_comparison": len(domains) > 0,
        "assessment_count": len(completed),
        "baseline_date": baseline.get("assessment_date"),
        "latest_date": latest.get("assessment_date"),
        "baseline_overall": baseline.get("overall_score"),
        "latest_overall": latest.get("overall_score"),
        "message": "" if domains else "No comparable scored domains found.",
        "domains": domains,
        "improved_areas": improved_areas,
        "support_areas": support_areas,
    }


def _fetch_student_bundle(cursor, student_id, for_parent=False, period_filter="all"):
    if for_parent:
        multi_sql = """
        SELECT s.*, t.teacher_name AS assigned_teacher_name
        FROM students s
        LEFT JOIN teachers t ON t.teacher_id = s.assigned_teacher_id
        WHERE s.student_id = %s AND s.is_deleted = 0;
        SELECT * FROM occupational_therapy WHERE student_id = %s ORDER BY ot_id DESC LIMIT 1;
        SELECT * FROM speech_language_reports WHERE student_id = %s ORDER BY speech_id DESC LIMIT 1;
        SELECT * FROM behavioural_therapy WHERE student_id = %s ORDER BY behaviour_id DESC LIMIT 1;
        SELECT * FROM special_education WHERE student_id = %s ORDER BY special_ed_id DESC LIMIT 1;
        SELECT * FROM aba_reports WHERE student_id = %s ORDER BY aba_id DESC LIMIT 1;
        SELECT * FROM recommendations WHERE student_id = %s ORDER BY recommendation_id DESC LIMIT 1;
        SELECT * FROM assessments WHERE student_id = %s ORDER BY assessment_date ASC, assessment_id ASC;
        SELECT * FROM assessment_reminders WHERE student_id = %s ORDER BY due_date ASC;
        SELECT * FROM share_logs WHERE student_id = %s ORDER BY shared_at DESC, share_id DESC;
        SELECT * FROM student_documents WHERE student_id = %s ORDER BY uploaded_at DESC;
        """
        cursor.execute(multi_sql, (student_id,) * 11)
        sets = [rows for _, rows in cursor.fetchsets()]
        if not sets or not sets[0]:
            return None
        student = sets[0][0]
        ot = _ser_row(sets[1][0]) if sets[1] else None
        speech = _ser_row(sets[2][0]) if sets[2] else None
        behav = _ser_row(sets[3][0]) if sets[3] else None
        sped = _ser_row(sets[4][0]) if sets[4] else None
        aba = _ser_row(sets[5][0]) if sets[5] else None
        rec = _ser_row(sets[6][0]) if sets[6] else None
        assessments = [_ser_row(r) for r in sets[7]]
        reminders = [_ser_row(r) for r in sets[8]]
        share_logs = [_ser_row(r) for r in sets[9]]
        documents = [_ser_row(r) for r in sets[10]]
        case_h = None
        dev_h = None
        edu_h = None
        domain_assessments = []
    else:
        multi_sql = """
        SELECT s.*, t.teacher_name AS assigned_teacher_name
        FROM students s
        LEFT JOIN teachers t ON t.teacher_id = s.assigned_teacher_id
        WHERE s.student_id = %s AND s.is_deleted = 0;
        SELECT * FROM case_history WHERE student_id = %s ORDER BY case_history_id DESC LIMIT 1;
        SELECT * FROM developmental_history WHERE student_id = %s ORDER BY developmental_id DESC LIMIT 1;
        SELECT * FROM educational_history WHERE student_id = %s ORDER BY edu_id DESC LIMIT 1;
        SELECT * FROM occupational_therapy WHERE student_id = %s ORDER BY ot_id DESC LIMIT 1;
        SELECT * FROM speech_language_reports WHERE student_id = %s ORDER BY speech_id DESC LIMIT 1;
        SELECT * FROM behavioural_therapy WHERE student_id = %s ORDER BY behaviour_id DESC LIMIT 1;
        SELECT * FROM special_education WHERE student_id = %s ORDER BY special_ed_id DESC LIMIT 1;
        SELECT * FROM aba_reports WHERE student_id = %s ORDER BY aba_id DESC LIMIT 1;
        SELECT * FROM recommendations WHERE student_id = %s ORDER BY recommendation_id DESC LIMIT 1;
        SELECT * FROM assessments WHERE student_id = %s ORDER BY assessment_date ASC, assessment_id ASC;
        SELECT * FROM clinical_domain_assessments WHERE student_id = %s ORDER BY domain_key ASC;
        SELECT * FROM assessment_reminders WHERE student_id = %s ORDER BY due_date ASC;
        SELECT * FROM share_logs WHERE student_id = %s ORDER BY shared_at DESC, share_id DESC;
        SELECT * FROM student_documents WHERE student_id = %s ORDER BY uploaded_at DESC;
        """
        cursor.execute(multi_sql, (student_id,) * 15)
        sets = [rows for _, rows in cursor.fetchsets()]
        if not sets or not sets[0]:
            return None
        student = sets[0][0]
        case_h = _ser_row(sets[1][0]) if sets[1] else None
        dev_h = _ser_row(sets[2][0]) if sets[2] else None
        edu_h = _ser_row(sets[3][0]) if sets[3] else None
        ot = _ser_row(sets[4][0]) if sets[4] else None
        speech = _ser_row(sets[5][0]) if sets[5] else None
        behav = _ser_row(sets[6][0]) if sets[6] else None
        sped = _ser_row(sets[7][0]) if sets[7] else None
        aba = _ser_row(sets[8][0]) if sets[8] else None
        rec = _ser_row(sets[9][0]) if sets[9] else None
        assessments = [_ser_row(r) for r in sets[10]]
        domain_assessments = [_ser_row(r) for r in sets[11]]
        reminders = [_ser_row(r) for r in sets[12]]
        share_logs = [_ser_row(r) for r in sets[13]]
        documents = [_ser_row(r) for r in sets[14]]

    if speech:
        try:
            speech["payload"] = json.loads(speech.get("payload_json") or "{}")
        except ValueError:
            speech["payload"] = {}
    if aba:
        try:
            aba["payload"] = json.loads(aba.get("payload_json") or "{}")
        except ValueError:
            aba["payload"] = {}

    if for_parent:
        assessments = [a for a in assessments if not a.get("is_draft") and a.get("shared_with_parent")]
        ot = ot if (ot and not ot.get("is_draft") and ot.get("shared_with_parent")) else None
        speech = speech if (speech and not speech.get("is_draft") and speech.get("shared_with_parent")) else None
        behav = behav if (behav and not behav.get("is_draft") and behav.get("shared_with_parent")) else None
        sped = sped if (sped and not sped.get("is_draft") and sped.get("shared_with_parent")) else None
        aba = aba if (aba and not aba.get("is_draft") and aba.get("shared_with_parent")) else None
        documents = [d for d in documents if d.get("shared_with_parent")]

    return {
        "student": _ser_row(student),
        "case_history": case_h,
        "developmental_history": dev_h,
        "educational_history": edu_h,
        "occupational_therapy": ot,
        "speech_language": speech,
        "behavioural_therapy": behav,
        "special_education": sped,
        "aba": aba,
        "recommendations": rec,
        "assessments": assessments,
        "domain_assessments": domain_assessments,
        "improvement_summary": _compute_improvement(assessments, period_filter=period_filter),
        "reminders": reminders,
        "share_logs": share_logs,
        "documents": documents,
    }


# --------------------------------------------------
# PAGE ROUTES
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")


@app.route("/students")
def students_page():
    return render_template("students.html")


@app.route("/add-student")
def add_student_page():
    return render_template("students.html", open_form=True)


@app.route("/students/<int:student_id>")
def student_profile_page(student_id):
    return render_template("student_profile.html", student_id=student_id)


@app.route("/assessments")
def assessments_page():
    return render_template("assessments.html")


@app.route("/therapy")
def therapy_page():
    return render_template("therapy.html")


@app.route("/notifications")
def notifications_page():
    return render_template("notifications.html")


@app.route("/feedback")
@app.route("/communication")
def feedback_page():
    return render_template("feedback.html")


@app.route("/admin-management")
def admin_management_page():
    return render_template("admin_management.html")


# Preserved legacy page routes
@app.route("/case-history")
def case_history_page():
    return render_template("case history.html")


@app.route("/developmental-history")
def developmental_history_page():
    return render_template("developmental-history.html")


@app.route("/speech-language-report")
def speech_language_report_page():
    return render_template("speech-language-report.html")


@app.route("/occupational-therapy-report")
def occupational_therapy_report_page():
    return render_template("occupational-therapy-report.html")


@app.route("/aba-report")
def aba_report_page():
    return render_template("aba-report.html")


@app.route("/recommendations-team-signoff")
@app.route("/diagnostic-report")
def recommendations_signoff_page():
    if request.path == "/diagnostic-report":
        return render_template("case history.html")
    return render_template("recommendations-team-signoff.html")


# --------------------------------------------------
# HEALTH & SCHEMA INSPECTION ROUTES
# --------------------------------------------------

@app.route("/static/uploads/<path:subpath>")
def serve_uploaded_file(subpath):
    primary = UPLOAD_ROOT / subpath
    if primary.is_file():
        return send_from_directory(str(UPLOAD_ROOT), subpath)
    fallback = STATIC_DIR / "uploads" / subpath
    if fallback.is_file():
        return send_from_directory(str(STATIC_DIR / "uploads"), subpath)
    return Response("Not found", status=404)


@app.route("/api/health")
def api_health():
    info = {
        "status": "ok",
        "environment": "vercel" if IS_VERCEL else "local",
        "db_configured": _is_db_configured(),
        "db_connected": False,
    }
    if not info["db_configured"]:
        info["message"] = (
            "Cloud MySQL database is not configured. Set VIKASAM_DB_HOST, VIKASAM_DB_PORT, "
            "VIKASAM_DB_USER, VIKASAM_DB_PASSWORD, and VIKASAM_DB_NAME (or VIKASAM_DB_URL / DATABASE_URL)."
        )
        return jsonify(info), 200
    try:
        db = get_db_connection()
        cursor = db.cursor()
        try:
            cursor.execute("SELECT 1")
            cursor.fetchone()
            info["db_connected"] = True
        finally:
            cursor.close()
            db.close()
    except Exception as exc:
        info["status"] = "degraded"
        info["message"] = str(exc)
    return jsonify(info), 200


@app.route("/test-db")
def test_db():
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("SHOW TABLES")
        return jsonify({"status": "success", "tables": [r[0] for r in cursor.fetchall()]})
    finally:
        cursor.close()
        db.close()


@app.route("/student-columns")
def student_columns():
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("DESCRIBE students")
        return jsonify({
            "status": "success",
            "columns": [{"name": c[0], "type": c[1], "null": c[2], "key": c[3]} for c in cursor.fetchall()],
        })
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# AUTHENTICATION ROUTES
# --------------------------------------------------

@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    remember = bool(data.get("remember"))

    if not identifier or not password:
        return jsonify({"status": "error", "message": "Email/username and password are required."}), 400

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT 'admin' AS role, admin_id AS id, admin_name AS name, email, username, password, phone, NULL AS specialization, NULL AS address, is_active
            FROM admin WHERE LOWER(email) = %s OR LOWER(username) = %s
            UNION ALL
            SELECT 'teacher' AS role, teacher_id AS id, teacher_name AS name, email, username, password, phone, specialization, NULL AS address, is_active
            FROM teachers WHERE LOWER(email) = %s OR LOWER(username) = %s
            UNION ALL
            SELECT 'parent' AS role, parent_id AS id, parent_name AS name, email, username, password, phone, NULL AS specialization, address, is_active
            FROM parents WHERE LOWER(email) = %s OR LOWER(username) = %s
            """,
            (identifier, identifier, identifier, identifier, identifier, identifier),
        )
        found = None
        found_role = None
        for row in cursor.fetchall():
            if _verify_password(row["password"], password):
                if not row.get("is_active", 1):
                    return jsonify({"status": "error", "message": "This account is deactivated. Contact administrator."}), 403
                found = row
                found_role = row["role"]
                break

        if not found:
            return jsonify({"status": "error", "message": "Invalid email/username or password."}), 401

        token_payload = {"id": found["id"], "role": found_role, "remember": remember}
        token = _issue_token(token_payload)
        session["auth_token"] = token
        found.pop("password", None)
        user_obj = _ser_row({k: v for k, v in found.items() if v is not None or k in ("id", "name", "email", "username", "phone", "is_active", "role")})
        _USER_CACHE[(found_role, found["id"])] = (time.monotonic(), dict(user_obj))

        return jsonify({"status": "success", "token": token, "user": user_obj})
    finally:
        cursor.close()
        db.close()


@app.route("/api/auth/register", methods=["POST"])
def auth_register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    phone = (data.get("phone") or "").strip()
    username = (data.get("username") or "").strip().lower() or None
    password = data.get("password") or ""
    confirm = data.get("confirmPassword") or password
    role = (data.get("role") or "parent").strip().lower()

    if role not in ("teacher", "parent"):
        return jsonify({"status": "error", "message": "Public registration supports Teacher or Parent roles only."}), 400
    if not name or not email or "@" not in email:
        return jsonify({"status": "error", "message": "Valid full name and email are required."}), 400
    if len(password) < 8:
        return jsonify({"status": "error", "message": "Password must be at least 8 characters."}), 400
    if password != confirm:
        return jsonify({"status": "error", "message": "Passwords do not match."}), 400

    db = get_db_connection()
    cursor = db.cursor()
    try:
        for tbl in ("admin", "teachers", "parents"):
            cursor.execute(f"SELECT 1 FROM {tbl} WHERE LOWER(email) = %s", (email,))
            if cursor.fetchone():
                return jsonify({"status": "error", "message": "An account with this email already exists."}), 409
            if username:
                cursor.execute(f"SELECT 1 FROM {tbl} WHERE LOWER(username) = %s", (username,))
                if cursor.fetchone():
                    return jsonify({"status": "error", "message": "Username is already taken."}), 409

        hashed = generate_password_hash(password)
        if role == "teacher":
            cursor.execute(
                "INSERT INTO teachers (teacher_name, email, phone, username, password) VALUES (%s, %s, %s, %s, %s)",
                (name, email, phone[:15] or None, username, hashed),
            )
        else:
            cursor.execute(
                "INSERT INTO parents (parent_name, email, phone, username, password) VALUES (%s, %s, %s, %s, %s)",
                (name, email, phone[:15] or None, username, hashed),
            )
            new_pid = cursor.lastrowid
            # Auto-link any existing students matching parent_email or contact
            cursor.execute(
                """
                SELECT student_id, parent_relationship FROM students
                WHERE is_deleted = 0 AND (LOWER(parent_email) = %s OR (contact IS NOT NULL AND contact != '' AND contact = %s))
                """,
                (email, phone[:15] if phone else "__none__"),
            )
            for sid, rel in cursor.fetchall():
                cursor.execute(
                    "INSERT IGNORE INTO parent_student_links (parent_id, student_id, relationship) VALUES (%s, %s, %s)",
                    (new_pid, sid, rel or "Parent"),
                )

        db.commit()
        return jsonify({"status": "success", "message": "Registration successful. You can now log in."}), 201
    finally:
        cursor.close()
        db.close()


@app.route("/api/auth/reset-password", methods=["POST"])
def auth_reset_password():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("email") or data.get("identifier") or "").strip().lower()
    password = data.get("password") or ""
    if not identifier or len(password) < 8:
        return jsonify({"status": "error", "message": "Valid email/username and password (8+ chars) required."}), 400

    db = get_db_connection()
    cursor = db.cursor()
    try:
        hashed = generate_password_hash(password)
        for tbl in ("admin", "teachers", "parents"):
            cursor.execute(f"UPDATE {tbl} SET password = %s WHERE LOWER(email) = %s OR LOWER(username) = %s", (hashed, identifier, identifier))
            if cursor.rowcount > 0:
                db.commit()
                _USER_CACHE.clear()
                return jsonify({"status": "success", "message": "Password updated successfully."})
        return jsonify({"status": "error", "message": "No matching account found."}), 404
    finally:
        cursor.close()
        db.close()


@app.route("/api/auth/me", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def auth_me():
    user = dict(g.current_user)
    if user["role"] == "parent":
        db = get_db_connection()
        cursor = db.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT s.student_id, s.student_name
                FROM parent_student_links psl
                JOIN students s ON s.student_id = psl.student_id
                WHERE psl.parent_id = %s AND s.is_deleted = 0
                """,
                (user["id"],),
            )
            user["linked_students"] = [_ser_row(r) for r in cursor.fetchall()]
        finally:
            cursor.close()
            db.close()
    return jsonify({"status": "success", "user": user})


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.pop("auth_token", None)
    return jsonify({"status": "success"})


# --------------------------------------------------
# DASHBOARD SUMMARY & ANALYTICS (REAL MYSQL DATA)
# --------------------------------------------------

@app.route("/api/dashboard", methods=["GET"])
@app.route("/api/dashboard-summary", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def api_dashboard():
    user = g.current_user
    role = user["role"]
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        scope_sql = "s.is_deleted = 0"
        scope_params = []
        if role == "teacher":
            scope_sql += " AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s)"
            scope_params.append(user["id"])
        elif role == "parent":
            scope_sql += " AND EXISTS (SELECT 1 FROM parent_student_links psl WHERE psl.student_id = s.student_id AND psl.parent_id = %s)"
            scope_params.append(user["id"])

        assess_where = f"a.is_draft = 0 AND {scope_sql}"
        if role == "parent":
            assess_where += " AND a.shared_with_parent = 1"

        rem_where = f"r.status = 'pending' AND {scope_sql}"
        multi_dash = f"""
            SELECT (SELECT COUNT(*) FROM teachers WHERE is_active = 1) AS total_teachers,
                   (SELECT COUNT(*) FROM parents WHERE is_active = 1) AS total_parents;
            SELECT r.*, s.student_name
            FROM assessment_reminders r
            JOIN students s ON s.student_id = r.student_id
            WHERE {rem_where}
            ORDER BY r.due_date ASC;
            SELECT s.student_id, s.student_name, s.age, s.gender, s.assessment_date, s.status, s.created_at
            FROM students s
            WHERE {scope_sql}
            ORDER BY s.student_id ASC;
            SELECT a.*, s.student_name
            FROM assessments a
            JOIN students s ON s.student_id = a.student_id
            WHERE {assess_where}
            ORDER BY a.student_id, a.assessment_date ASC, a.assessment_id ASC;
        """
        cursor.execute(multi_dash, tuple(scope_params) * 3)
        sets = [rows for _, rows in cursor.fetchsets()]
        counts_row = sets[0][0] if sets and sets[0] else {}
        total_teachers = counts_row.get("total_teachers", 0)
        total_parents = counts_row.get("total_parents", 0)

        pending_reminders = [_ser_row(r) for r in sets[1]]
        today_str = date.today().strftime("%Y-%m-%d")
        overdue_reminders = [r for r in pending_reminders if r["due_date"] <= today_str]
        upcoming_reminders = [r for r in pending_reminders if r["due_date"] > today_str]

        scoped_students = [_ser_row(r) for r in sets[2]]
        total_students = len(scoped_students)

        all_assess = [_ser_row(r) for r in sets[3]]
        total_assessments = len(all_assess)

        monthly_map = {}
        by_sid = {}
        for a in all_assess:
            ym = (a.get("assessment_date") or "")[:7]
            if ym:
                monthly_map[ym] = monthly_map.get(ym, 0) + 1
            by_sid.setdefault(a["student_id"], []).append(a)
        monthly_assessments = [{"ym": ym, "cnt": monthly_map[ym]} for ym in sorted(monthly_map.keys())[-12:]]

        improved = 0
        stable = 0
        declined = 0
        compared_rows = []
        for st in scoped_students:
            recs = by_sid.get(st["student_id"], [])
            if len(recs) >= 2 and recs[0].get("overall_score") is not None and recs[-1].get("overall_score") is not None:
                diff = round(float(recs[-1]["overall_score"]) - float(recs[0]["overall_score"]), 2)
                if diff > 0:
                    improved += 1
                elif diff == 0:
                    stable += 1
                else:
                    declined += 1
                compared_rows.append({
                    "student_id": st["student_id"],
                    "student_name": st["student_name"],
                    "initial_score": recs[0]["overall_score"],
                    "latest_score": recs[-1]["overall_score"],
                    "change": diff,
                })

        # Recently added students
        recent_students = sorted(scoped_students, key=lambda x: x["student_id"], reverse=True)[:5]

        # Recent activities (latest assessments derived without extra DB round-trip)
        recent_activities = [
            {
                "assessment_id": a["assessment_id"],
                "student_id": a["student_id"],
                "student_name": a.get("student_name"),
                "assessment_date": a.get("assessment_date"),
                "overall_score": a.get("overall_score"),
                "assessment_period": a.get("assessment_period"),
                "created_at": a.get("created_at"),
            }
            for a in sorted(all_assess, key=lambda x: (x.get("created_at") or "", x.get("assessment_id") or 0), reverse=True)[:6]
        ]

        return jsonify({
            "status": "success",
            "role": role,
            "cards": {
                "total_students": total_students,
                "total_teachers": total_teachers,
                "total_parents": total_parents,
                "total_assessments": total_assessments,
                "students_needing_review": len(overdue_reminders),
                "recent_updates": len(recent_activities),
            },
            "improvement_stats": {
                "improved": improved,
                "stable": stable,
                "declined": declined,
                "compared_count": len(compared_rows),
                "improvement_rate": round((improved / len(compared_rows)) * 100, 1) if compared_rows else 0,
            },
            "monthly_assessments": monthly_assessments,
            "progress_overview": compared_rows[:10],
            "upcoming_reminders": upcoming_reminders[:8],
            "overdue_reminders": overdue_reminders[:8],
            "recent_students": recent_students,
            "recent_activities": recent_activities,
        })
    finally:
        cursor.close()
        db.close()


@app.route("/api/progress", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def get_student_progress():
    user = g.current_user
    role = user["role"]
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        scope_sql = "s.is_deleted = 0"
        params = []
        if role == "teacher":
            scope_sql += " AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s)"
            params.append(user["id"])
        elif role == "parent":
            scope_sql += " AND EXISTS (SELECT 1 FROM parent_student_links psl WHERE psl.student_id = s.student_id AND psl.parent_id = %s)"
            params.append(user["id"])

        cursor.execute(f"SELECT s.student_id, s.student_name FROM students s WHERE {scope_sql} ORDER BY s.student_id ASC", tuple(params))
        students = cursor.fetchall()

        assess_where = "a.is_draft = 0" + (" AND a.shared_with_parent = 1" if role == "parent" else "")
        cursor.execute(f"SELECT a.* FROM assessments a WHERE {assess_where} ORDER BY a.student_id, a.assessment_date ASC, a.assessment_id ASC")
        by_sid = {}
        for row in cursor.fetchall():
            by_sid.setdefault(row["student_id"], []).append(_ser_row(row))

        out = []
        improved_count = 0
        assessed_count = 0
        for s in students:
            recs = by_sid.get(s["student_id"], [])
            initial = recs[0] if recs else None
            latest = recs[-1] if recs else None
            change = None
            if initial and latest and initial.get("overall_score") is not None and latest.get("overall_score") is not None:
                change = round(float(latest["overall_score"]) - float(initial["overall_score"]), 2)
                if len(recs) >= 2:
                    assessed_count += 1
                    if change > 0:
                        improved_count += 1
            out.append({
                "student_id": s["student_id"],
                "student_name": s["student_name"],
                "assessment_count": len(recs),
                "initial_score": initial["overall_score"] if initial else None,
                "latest_score": latest["overall_score"] if latest else None,
                "change": change,
                "latest_assessment_date": latest["assessment_date"] if latest else None,
                "assessment_history": recs,
            })
        return jsonify({
            "status": "success",
            "total_students": len(students),
            "improved_students": improved_count,
            "improvement_rate": round((improved_count / assessed_count) * 100, 2) if assessed_count else 0,
            "students": out,
        })
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# STUDENT CRUD + CONTINUOUS SERIAL NUMBERING
# --------------------------------------------------

@app.route("/api/students", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def list_students():
    user = g.current_user
    role = user["role"]
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        where = "s.is_deleted = 0"
        params = []
        if role == "teacher":
            where += " AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s)"
            params.append(user["id"])
        elif role == "parent":
            where += " AND EXISTS (SELECT 1 FROM parent_student_links psl WHERE psl.student_id = s.student_id AND psl.parent_id = %s)"
            params.append(user["id"])

        cursor.execute(
            f"""
            SELECT s.*, t.teacher_name AS assigned_teacher_name,
                   (SELECT MAX(a.assessment_date) FROM assessments a WHERE a.student_id = s.student_id AND a.is_draft = 0) AS latest_assessment_date,
                   (SELECT COUNT(*) FROM assessments a WHERE a.student_id = s.student_id AND a.is_draft = 0) AS assessment_count,
                   (SELECT MIN(r.due_date) FROM assessment_reminders r WHERE r.student_id = s.student_id AND r.status = 'pending') AS next_assessment_date
            FROM students s
            LEFT JOIN teachers t ON t.teacher_id = s.assigned_teacher_id
            WHERE {where}
            ORDER BY s.student_id ASC
            """,
            tuple(params),
        )
        rows = cursor.fetchall()
        students = []
        for idx, row in enumerate(rows, start=1):
            item = _ser_row(row)
            item["serial_no"] = idx
            students.append(item)
        return jsonify({"status": "success", "total_students": len(students), "students": students})
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def get_student(student_id):
    user = g.current_user
    period_filter = request.args.get("period", "all").lower()
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied to this student profile."}), 403
        bundle = _fetch_student_bundle(cursor, student_id, for_parent=(user["role"] == "parent"), period_filter=period_filter)
        if not bundle:
            return jsonify({"status": "error", "message": "Student not found."}), 404
        return jsonify({"status": "success", "data": bundle})
    finally:
        cursor.close()
        db.close()


def _parse_student_fields(data, existing_teacher_id=None):
    name = _clean_str(data.get("name") or data.get("student_name"))
    if not name or not re.fullmatch(r"[A-Za-z .'-]+", name):
        raise ValueError("Valid student name is required.")

    dob = _clean_date(data.get("dob") or data.get("date_of_birth"))
    age = _clean_int(data.get("age"))
    if dob and age is None:
        age = _calc_age_from_dob(dob)
    if age is None or age < 0 or age > 120:
        raise ValueError("Valid age or date of birth is required.")

    contact = (_clean_str(data.get("contact") or data.get("parentContact")) or "")[:15] or None
    status = _clean_str(data.get("status")) or "active"
    if status not in ("active", "draft"):
        status = "active"

    return {
        "student_name": name,
        "date_of_birth": dob,
        "age": age,
        "gender": _clean_str(data.get("gender")),
        "parent_name": _clean_str(data.get("parentName") or data.get("parent_name")),
        "contact": contact,
        "parent_email": _clean_str(data.get("parentEmail") or data.get("parent_email")),
        "address": _clean_str(data.get("address")),
        "parent_relationship": _clean_str(data.get("parentRelationship") or data.get("parent_relationship")),
        "diagnosis": _clean_str(data.get("diagnosis")),
        "assessment_date": _clean_date(data.get("assessmentDate") or data.get("assessment_date")),
        "preferred_language": _clean_str(data.get("preferredLanguage") or data.get("preferred_language")),
        "informant": _clean_str(data.get("informant")),
        "handedness": _clean_str(data.get("handedness")),
        "bowel_bladder": _clean_str(data.get("bowelBladder") or data.get("bowel_bladder")),
        "medical_history": _clean_str(data.get("medicalHistory") or data.get("medical_history")),
        "current_treatment": _clean_str(data.get("currentTreatment") or data.get("current_treatment") or data.get("treatmentDetails")),
        "treatment_details": _clean_str(data.get("currentTreatment") or data.get("treatmentDetails")),
        "medication_info": _clean_str(data.get("medicationInfo") or data.get("medication_info")),
        "previous_therapy_details": _clean_str(data.get("previousTherapyDetails") or data.get("previous_therapy_details")),
        "special_requirements": _clean_str(data.get("specialRequirements") or data.get("special_requirements")),
        "assigned_teacher_id": _clean_int(data.get("assigned_teacher_id")) or existing_teacher_id,
        "status": status,
    }


@app.route("/save-student", methods=["POST"])
@app.route("/api/students", methods=["POST"])
@require_roles("admin", "teacher")
def create_student():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    try:
        default_tid = user["id"] if user["role"] == "teacher" else None
        fields = _parse_student_fields(data, existing_teacher_id=default_tid)
        db = get_db_connection()
        cursor = db.cursor()
        try:
            if not db.in_transaction:
                db.start_transaction()
            cursor.execute(
                """
                INSERT INTO students (
                    student_name, age, gender, date_of_birth, assessment_date,
                    preferred_language, informant, handedness, bowel_bladder,
                    parent_name, contact, parent_email, address, parent_relationship,
                    diagnosis, treatment_details, medical_history, current_treatment,
                    medication_info, previous_therapy_details, special_requirements,
                    assigned_teacher_id, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    fields["student_name"], fields["age"], fields["gender"], fields["date_of_birth"],
                    fields["assessment_date"], fields["preferred_language"], fields["informant"],
                    fields["handedness"], fields["bowel_bladder"], fields["parent_name"],
                    fields["contact"], fields["parent_email"], fields["address"],
                    fields["parent_relationship"], fields["diagnosis"], fields["treatment_details"],
                    fields["medical_history"], fields["current_treatment"], fields["medication_info"],
                    fields["previous_therapy_details"], fields["special_requirements"],
                    fields["assigned_teacher_id"], fields["status"],
                ),
            )
            sid = cursor.lastrowid

            # Auto-link parent if matching email exists
            if fields["parent_email"]:
                cursor.execute("SELECT parent_id FROM parents WHERE LOWER(email) = LOWER(%s)", (fields["parent_email"],))
                prow = cursor.fetchone()
                if prow:
                    cursor.execute(
                        "INSERT IGNORE INTO parent_student_links (parent_id, student_id, relationship) VALUES (%s, %s, %s)",
                        (prow[0], sid, fields["parent_relationship"] or "Parent"),
                    )

            if fields["status"] == "active" and fields["assessment_date"]:
                _sync_reminders_for_student(cursor, sid, fields["student_name"], fields["assigned_teacher_id"], fields["assessment_date"])

            db.commit()
            return jsonify({"status": "success", "message": "Student saved successfully!", "student_id": sid}), 201
        except Exception:
            db.rollback()
            raise
        finally:
            cursor.close()
            db.close()
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/students/<int:student_id>", methods=["PUT"])
@require_roles("admin", "teacher")
def update_student(student_id):
    user = g.current_user
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT * FROM students WHERE student_id = %s AND is_deleted = 0", (student_id,))
        existing = cursor.fetchone()
        if not existing:
            return jsonify({"status": "error", "message": "Student not found."}), 404

        fields = _parse_student_fields(data, existing_teacher_id=existing.get("assigned_teacher_id"))
        if not db.in_transaction:
            db.start_transaction()
        cursor.execute(
            """
            UPDATE students SET
                student_name=%s, age=%s, gender=%s, date_of_birth=%s, assessment_date=%s,
                preferred_language=%s, informant=%s, handedness=%s, bowel_bladder=%s,
                parent_name=%s, contact=%s, parent_email=%s, address=%s, parent_relationship=%s,
                diagnosis=%s, treatment_details=%s, medical_history=%s, current_treatment=%s,
                medication_info=%s, previous_therapy_details=%s, special_requirements=%s,
                assigned_teacher_id=%s, status=%s
            WHERE student_id = %s
            """,
            (
                fields["student_name"], fields["age"], fields["gender"], fields["date_of_birth"],
                fields["assessment_date"], fields["preferred_language"], fields["informant"],
                fields["handedness"], fields["bowel_bladder"], fields["parent_name"],
                fields["contact"], fields["parent_email"], fields["address"],
                fields["parent_relationship"], fields["diagnosis"], fields["treatment_details"],
                fields["medical_history"], fields["current_treatment"], fields["medication_info"],
                fields["previous_therapy_details"], fields["special_requirements"],
                fields["assigned_teacher_id"], fields["status"], student_id,
            ),
        )
        if fields["status"] == "active" and fields["assessment_date"]:
            _sync_reminders_for_student(cursor, student_id, fields["student_name"], fields["assigned_teacher_id"], fields["assessment_date"])
        db.commit()
        return jsonify({"status": "success", "message": "Student updated successfully.", "student_id": student_id})
    except ValueError as ve:
        db.rollback()
        return jsonify({"status": "error", "message": str(ve)}), 400
    except Exception as e:
        db.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>", methods=["DELETE"])
@require_roles("admin", "teacher")
def delete_student(student_id):
    user = g.current_user
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        if not db.in_transaction:
            db.start_transaction()
        cursor.execute("SELECT student_name FROM students WHERE student_id = %s AND is_deleted = 0 FOR UPDATE", (student_id,))
        row = cursor.fetchone()
        if not row:
            db.rollback()
            return jsonify({"status": "error", "message": "Student not found."}), 404

        # Safe archival mechanism: preserves permanent student_id integrity while removing from active lists and cancelling pending reminders
        cursor.execute(
            "UPDATE students SET is_deleted = 1, status = 'archived', deleted_at = NOW() WHERE student_id = %s",
            (student_id,),
        )
        cursor.execute(
            "UPDATE assessment_reminders SET status = 'archived' WHERE student_id = %s AND status = 'pending'",
            (student_id,),
        )
        db.commit()
        return jsonify({"status": "success", "message": "Student record safely archived.", "deleted_student_id": student_id})
    except Exception as e:
        db.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/photo", methods=["POST"])
@require_roles("admin", "teacher")
def upload_student_photo(student_id):
    if "photo" not in request.files:
        return jsonify({"status": "error", "message": "No photo file provided."}), 400
    file = request.files["photo"]
    if not file.filename or "." not in file.filename:
        return jsonify({"status": "error", "message": "Invalid image file."}), 400
    ext = file.filename.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_IMAGE_EXT:
        return jsonify({"status": "error", "message": "Allowed formats: PNG, JPG, JPEG, WEBP."}), 400

    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        fname = f"student_{student_id}_{uuid.uuid4().hex[:8]}.{ext}"
        rel_path = f"uploads/photos/{fname}"
        photo_dir = UPLOAD_ROOT / "photos"
        photo_dir.mkdir(parents=True, exist_ok=True)
        file.save(str(photo_dir / fname))
        cursor.execute("UPDATE students SET photo_path = %s WHERE student_id = %s", (rel_path, student_id))
        db.commit()
        return jsonify({"status": "success", "photo_path": rel_path})
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# HISTORY, CLINICAL ASSESSMENTS, THERAPY & SIGN-OFF
# --------------------------------------------------

@app.route("/save-case-history", methods=["POST"])
@app.route("/api/students/<int:student_id>/history/case", methods=["POST"])
@require_roles("admin", "teacher")
def save_case_history(student_id=None):
    data = request.get_json(silent=True) or {}
    sid = student_id or _clean_int(data.get("student_id"))
    if not sid:
        return jsonify({"status": "error", "message": "Student ID is missing."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, sid):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT case_history_id FROM case_history WHERE student_id = %s ORDER BY case_history_id DESC LIMIT 1", (sid,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        vals = (
            data.get("fatherName"), data.get("fatherPhone"), data.get("motherName"), data.get("motherPhone"),
            data.get("familyDetails"), _clean_int(data.get("siblings")), data.get("familyType"),
            data.get("pregnancyHealth"), data.get("pregnancyComplications"), data.get("medication"),
            data.get("prenatalNotes"), data.get("deliveryType"), data.get("gestationalAge"),
            data.get("birthWeight"), data.get("birthCry"), data.get("birthComplications"),
            data.get("perinatalNotes"), data.get("nicuAdmission"), data.get("nicuDuration"),
            data.get("postnatalComplications"), data.get("developmentNotes"),
            data.get("medicalHistory"), data.get("surgicalHistory"), data.get("currentMedication"),
            data.get("medicalNotes"), is_draft,
        )
        if existing:
            cursor.execute(
                """
                UPDATE case_history SET
                    father_name=%s, father_phone=%s, mother_name=%s, mother_phone=%s,
                    family_details=%s, siblings=%s, family_type=%s, pregnancy_health=%s,
                    pregnancy_complications=%s, medication=%s, prenatal_notes=%s,
                    delivery_type=%s, gestational_age=%s, birth_weight=%s, birth_cry=%s,
                    birth_complications=%s, perinatal_notes=%s, nicu_admission=%s,
                    nicu_duration=%s, postnatal_complications=%s, development_notes=%s,
                    medical_history=%s, surgical_history=%s, current_medication=%s,
                    medical_notes=%s, is_draft=%s
                WHERE case_history_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO case_history (
                    student_id, father_name, father_phone, mother_name, mother_phone,
                    family_details, siblings, family_type, pregnancy_health,
                    pregnancy_complications, medication, prenatal_notes,
                    delivery_type, gestational_age, birth_weight, birth_cry,
                    birth_complications, perinatal_notes, nicu_admission,
                    nicu_duration, postnatal_complications, development_notes,
                    medical_history, surgical_history, current_medication, medical_notes, is_draft
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (sid,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Case & Family/Medical History saved."})
    finally:
        cursor.close()
        db.close()


@app.route("/save-developmental-history", methods=["POST"])
@app.route("/api/students/<int:student_id>/history/developmental", methods=["POST"])
@require_roles("admin", "teacher")
def save_developmental_history(student_id=None):
    data = request.get_json(silent=True) or {}
    sid = student_id or _clean_int(data.get("student_id"))
    if not sid:
        return jsonify({"status": "error", "message": "Student ID is missing."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, sid):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT developmental_id FROM developmental_history WHERE student_id = %s ORDER BY developmental_id DESC LIMIT 1", (sid,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        vals = (
            data.get("headControl"), data.get("turningOver"), data.get("sitting"), data.get("walking"),
            data.get("babbling"), data.get("firstWord"), data.get("phrases"), data.get("firstSentence"),
            data.get("additionalNotes"), is_draft,
        )
        if existing:
            cursor.execute(
                """
                UPDATE developmental_history SET
                    head_control=%s, turning_over=%s, sitting=%s, walking=%s,
                    babbling=%s, first_word=%s, phrases=%s, first_sentence=%s,
                    additional_notes=%s, is_draft=%s
                WHERE developmental_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO developmental_history (
                    student_id, head_control, turning_over, sitting, walking,
                    babbling, first_word, phrases, first_sentence, additional_notes, is_draft
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (sid,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Developmental history saved."})
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/history/educational", methods=["POST"])
@require_roles("admin", "teacher")
def save_educational_history(student_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT edu_id FROM educational_history WHERE student_id = %s ORDER BY edu_id DESC LIMIT 1", (student_id,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        vals = (
            data.get("schoolName"), data.get("gradeLevel"), data.get("learningMedium"),
            data.get("attendancePattern"), data.get("academicStrengths"), data.get("academicChallenges"),
            data.get("supportReceived"), data.get("notes"), is_draft,
        )
        if existing:
            cursor.execute(
                """
                UPDATE educational_history SET
                    school_name=%s, grade_level=%s, learning_medium=%s, attendance_pattern=%s,
                    academic_strengths=%s, academic_challenges=%s, support_received=%s, notes=%s, is_draft=%s
                WHERE edu_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO educational_history (
                    student_id, school_name, grade_level, learning_medium, attendance_pattern,
                    academic_strengths, academic_challenges, support_received, notes, is_draft
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (student_id,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Educational history saved."})
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/domain-assessment", methods=["POST"])
@require_roles("admin", "teacher")
def save_domain_assessment(student_id):
    data = request.get_json(silent=True) or {}
    domain_key = (data.get("domainKey") or "").strip().lower()
    if domain_key not in ("behavioural", "communication", "social", "learning", "daily_living"):
        return jsonify({"status": "error", "message": "Invalid domain assessment key."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute(
            "SELECT domain_assess_id FROM clinical_domain_assessments WHERE student_id = %s AND domain_key = %s ORDER BY domain_assess_id DESC LIMIT 1",
            (student_id, domain_key),
        )
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        score = _clean_score(data.get("score"))
        adate = _clean_date(data.get("assessmentDate"))
        vals = (
            adate, score, data.get("observations"), data.get("strengths"),
            data.get("challenges"), data.get("strategies"), data.get("recommendations"),
            json.dumps(data.get("extra") or {}), is_draft, g.current_user["name"],
        )
        if existing:
            cursor.execute(
                """
                UPDATE clinical_domain_assessments SET
                    assessment_date=%s, score=%s, observations=%s, strengths=%s,
                    challenges=%s, strategies=%s, recommendations=%s, payload_json=%s,
                    is_draft=%s, created_by_name=%s
                WHERE domain_assess_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO clinical_domain_assessments (
                    student_id, domain_key, assessment_date, score, observations, strengths,
                    challenges, strategies, recommendations, payload_json, is_draft, created_by_name
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (student_id, domain_key) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": f"{domain_key.replace('_', ' ').title()} assessment saved."})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/save-occupational-therapy", methods=["POST"])
@app.route("/api/students/<int:student_id>/therapy/occupational", methods=["POST"])
@require_roles("admin", "teacher")
def save_ot(student_id=None):
    data = request.get_json(silent=True) or {}
    sid = student_id or _clean_int(data.get("student_id"))
    if not sid:
        return jsonify({"status": "error", "message": "Student ID is missing."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, sid):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT ot_id FROM occupational_therapy WHERE student_id = %s ORDER BY ot_id DESC LIMIT 1", (sid,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if data.get("shared_with_parent") else 0
        next_rev = _clean_date(data.get("nextReviewDate"))
        score = _clean_score(data.get("progressScore"))
        vals = (
            data.get("generalObservation"), data.get("grossMotorSkills"), data.get("fineMotorSkills"),
            data.get("cognitivePerceptualSocial"),
            data.get("seeking"), data.get("avoiding"), data.get("sensitivity"), data.get("registration"),
            data.get("generalProcessing") or data.get("sensoryProcessing"),
            data.get("auditoryProcessing"), data.get("visualProcessing"), data.get("touchProcessing"),
            data.get("movementProcessing"), data.get("oralBehavioralProcessing"),
            data.get("playClassification"), data.get("groomingHygiene"),
            data.get("eatingFeeding"), data.get("bathingToiletingDressing"),
            data.get("handEyeCoordination"), data.get("selfCareActivities"), data.get("dailyLivingActivities"),
            data.get("functionalIndependence"), data.get("therapistObservations"), data.get("recommendations"),
            next_rev, score, is_draft, shared,
        )
        if existing:
            cursor.execute(
                """
                UPDATE occupational_therapy SET
                    general_observation=%s, gross_motor_skills=%s, fine_motor_skills=%s,
                    cognitive_perceptual_social=%s,
                    seeking=%s, avoiding=%s, sensitivity=%s, registration=%s,
                    general_processing=%s, auditory_processing=%s, visual_processing=%s,
                    touch_processing=%s, movement_processing=%s, oral_behavioral_processing=%s,
                    play_classification=%s, grooming_hygiene=%s, eating_feeding=%s, bathing_toileting_dressing=%s,
                    hand_eye_coordination=%s, self_care_activities=%s, daily_living_activities=%s,
                    functional_independence=%s, therapist_observations=%s, recommendations=%s,
                    next_review_date=%s, progress_score=%s, is_draft=%s, shared_with_parent=%s
                WHERE ot_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO occupational_therapy (
                    student_id, general_observation, gross_motor_skills, fine_motor_skills,
                    cognitive_perceptual_social,
                    seeking, avoiding, sensitivity, registration,
                    general_processing, auditory_processing, visual_processing,
                    touch_processing, movement_processing, oral_behavioral_processing,
                    play_classification, grooming_hygiene, eating_feeding, bathing_toileting_dressing,
                    hand_eye_coordination, self_care_activities, daily_living_activities,
                    functional_independence, therapist_observations, recommendations,
                    next_review_date, progress_score, is_draft, shared_with_parent
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (sid,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Occupational Therapy record saved."})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/therapy/speech", methods=["POST"])
@require_roles("admin", "teacher")
def save_speech(student_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT speech_id FROM speech_language_reports WHERE student_id = %s ORDER BY speech_id DESC LIMIT 1", (student_id,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if data.get("shared_with_parent") else 0
        score = _clean_score(data.get("progressScore"))
        vals = (
            json.dumps(data), data.get("provisionalDiagnosis"), data.get("mchatInterpretation"),
            data.get("receptiveLanguageAge"), data.get("expressiveLanguageAge"),
            data.get("communicationSkills"), data.get("speechDevelopment"),
            data.get("languageComprehension"), data.get("expressiveLanguage"),
            data.get("vocabulary"), data.get("therapistObservations"),
            data.get("recommendations"), score, is_draft, shared,
        )
        if existing:
            cursor.execute(
                """
                UPDATE speech_language_reports SET
                    payload_json=%s, provisional_diagnosis=%s, mchat_interpretation=%s,
                    receptive_age=%s, expressive_age=%s, communication_skills=%s,
                    speech_development=%s, language_comprehension=%s, expressive_language=%s,
                    vocabulary=%s, therapist_observations=%s, recommendations=%s,
                    progress_score=%s, is_draft=%s, shared_with_parent=%s
                WHERE speech_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO speech_language_reports (
                    student_id, payload_json, provisional_diagnosis, mchat_interpretation,
                    receptive_age, expressive_age, communication_skills, speech_development,
                    language_comprehension, expressive_language, vocabulary,
                    therapist_observations, recommendations, progress_score, is_draft, shared_with_parent
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (student_id,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Speech & Language Therapy record saved."})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/therapy/behavioural", methods=["POST"])
@require_roles("admin", "teacher")
def save_behavioural(student_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT behaviour_id FROM behavioural_therapy WHERE student_id = %s ORDER BY behaviour_id DESC LIMIT 1", (student_id,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if data.get("shared_with_parent") else 0
        tdate = _clean_date(data.get("therapyDate"))
        score = _clean_score(data.get("progressScore"))
        vals = (
            tdate, data.get("behaviouralObservations"), data.get("socialInteraction"),
            data.get("attentionConcentration"), data.get("emotionalRegulation"),
            data.get("identifiedChallenges"), data.get("strategiesUsed"),
            data.get("progressObservations"), data.get("recommendations"),
            score, is_draft, shared,
        )
        if existing:
            cursor.execute(
                """
                UPDATE behavioural_therapy SET
                    therapy_date=%s, behavioural_observations=%s, social_interaction=%s,
                    attention_concentration=%s, emotional_regulation=%s, identified_challenges=%s,
                    strategies_used=%s, progress_observations=%s, recommendations=%s,
                    progress_score=%s, is_draft=%s, shared_with_parent=%s
                WHERE behaviour_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO behavioural_therapy (
                    student_id, therapy_date, behavioural_observations, social_interaction,
                    attention_concentration, emotional_regulation, identified_challenges,
                    strategies_used, progress_observations, recommendations, progress_score,
                    is_draft, shared_with_parent
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (student_id,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Behavioural Therapy record saved."})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/therapy/special_education", methods=["POST"])
@require_roles("admin", "teacher")
def save_special_education(student_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT special_ed_id FROM special_education WHERE student_id = %s ORDER BY special_ed_id DESC LIMIT 1", (student_id,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if data.get("shared_with_parent") else 0
        sdate = _clean_date(data.get("sessionDate"))
        score = _clean_score(data.get("progressScore"))
        vals = (
            sdate, data.get("learningAbilities"), data.get("academicSkills"),
            data.get("cognitiveDevelopment"), data.get("individualGoals"),
            data.get("activitiesCompleted"), data.get("teacherObservations"),
            data.get("recommendations"), score, is_draft, shared,
        )
        if existing:
            cursor.execute(
                """
                UPDATE special_education SET
                    session_date=%s, learning_abilities=%s, academic_skills=%s,
                    cognitive_development=%s, individual_goals=%s, activities_completed=%s,
                    teacher_observations=%s, recommendations=%s, progress_score=%s,
                    is_draft=%s, shared_with_parent=%s
                WHERE special_ed_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO special_education (
                    student_id, session_date, learning_abilities, academic_skills,
                    cognitive_development, individual_goals, activities_completed,
                    teacher_observations, recommendations, progress_score, is_draft, shared_with_parent
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (student_id,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Special Education record saved."})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/therapy/aba", methods=["POST"])
@require_roles("admin", "teacher")
def save_aba(student_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT aba_id FROM aba_reports WHERE student_id = %s ORDER BY aba_id DESC LIMIT 1", (student_id,))
        existing = cursor.fetchone()
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if data.get("shared_with_parent") else 0
        payload_json = json.dumps(data)
        reinforcers = data.get("identifiedReinforcers") or ""
        if existing:
            cursor.execute(
                "UPDATE aba_reports SET payload_json=%s, identified_reinforcers=%s, is_draft=%s, shared_with_parent=%s WHERE aba_id = %s",
                (payload_json, reinforcers, is_draft, shared, existing[0]),
            )
        else:
            cursor.execute(
                "INSERT INTO aba_reports (student_id, payload_json, identified_reinforcers, is_draft, shared_with_parent) VALUES (%s,%s,%s,%s,%s)",
                (student_id, payload_json, reinforcers, is_draft, shared),
            )
        db.commit()
        return jsonify({"status": "success", "message": "ABA report saved."})
    finally:
        cursor.close()
        db.close()


@app.route("/save-recommendations", methods=["POST"])
@app.route("/api/students/<int:student_id>/recommendations", methods=["POST"])
@require_roles("admin", "teacher")
def save_recommendations(student_id=None):
    data = request.get_json(silent=True) or {}
    sid = student_id or _clean_int(data.get("student_id"))
    if not sid:
        return jsonify({"status": "error", "message": "Student ID is required."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, sid):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT recommendation_id FROM recommendations WHERE student_id = %s ORDER BY recommendation_id DESC LIMIT 1", (sid,))
        existing = cursor.fetchone()
        vals = (
            1 if data.get("occupational_therapy") else 0,
            1 if data.get("aba_therapy") else 0,
            1 if data.get("speech_language_therapy") else 0,
            1 if data.get("home_stimulation") else 0,
            1 if data.get("parent_training") else 0,
            1 if data.get("follow_up") else 0,
            data.get("head_of_clinic"), data.get("designation"), data.get("centre_name"),
            data.get("centre_location"),
            data.get("speech_pathologist"), data.get("occupational_therapist"), data.get("aba_assessor"),
            data.get("remarks"), 1 if data.get("is_draft") else 0,
        )
        if existing:
            cursor.execute(
                """
                UPDATE recommendations SET
                    occupational_therapy=%s, aba_therapy=%s, speech_language_therapy=%s,
                    home_stimulation=%s, parent_training=%s, follow_up=%s,
                    head_of_clinic=%s, designation=%s, centre_name=%s, centre_location=%s,
                    speech_pathologist=%s, occupational_therapist=%s, aba_assessor=%s,
                    remarks=%s, is_draft=%s
                WHERE recommendation_id = %s
                """,
                vals + (existing[0],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO recommendations (
                    student_id, occupational_therapy, aba_therapy, speech_language_therapy,
                    home_stimulation, parent_training, follow_up,
                    head_of_clinic, designation, centre_name, centre_location,
                    speech_pathologist, occupational_therapist, aba_assessor, remarks, is_draft
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (sid,) + vals,
            )
        db.commit()
        return jsonify({"status": "success", "message": "Recommendations & sign-off saved."})
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# PERIODIC ASSESSMENTS (8 DOMAINS + HISTORY)
# --------------------------------------------------

@app.route("/api/students/<int:student_id>/assessments", methods=["POST"])
@require_roles("admin", "teacher")
def create_assessment(student_id):
    user = g.current_user
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT student_name, assigned_teacher_id FROM students WHERE student_id = %s AND is_deleted = 0", (student_id,))
        st = cursor.fetchone()
        if not st:
            return jsonify({"status": "error", "message": "Student not found."}), 404

        adate = _clean_date(data.get("assessment_date"))
        if not adate:
            return jsonify({"status": "error", "message": "Assessment date is required."}), 400

        comm = _clean_score(data.get("communication_score"))
        social = _clean_score(data.get("social_skills_score"))
        learn = _clean_score(data.get("learning_score"))
        daily = _clean_score(data.get("daily_living_score"))
        ot = _clean_score(data.get("ot_score"))
        speech = _clean_score(data.get("speech_score"))
        behav = _clean_score(data.get("behavioural_score"))
        scores = [x for x in (comm, social, learn, daily, ot, speech, behav) if x is not None]
        if not scores:
            return jsonify({"status": "error", "message": "Enter at least one domain score."}), 400
        overall = _clean_score(data.get("overall_score"))
        if overall is None:
            overall = round(sum(scores) / len(scores), 2)

        period = _clean_str(data.get("assessment_period")) or "Follow-Up"
        next_date = _clean_date(data.get("next_assessment_date"))
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if (data.get("shared_with_parent") and not is_draft) else 0

        if not db.in_transaction:
            db.start_transaction()
        cursor.execute(
            """
            INSERT INTO assessments (
                student_id, assessment_date, assessment_period,
                communication_score, social_skills_score, learning_score, daily_living_score,
                ot_score, speech_score, behavioural_score, overall_score,
                teacher_observations, areas_support, recommendations,
                next_assessment_date, is_draft, shared_with_parent, shared_at,
                created_by_id, created_by_role
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                student_id, adate, period, comm, social, learn, daily, ot, speech, behav, overall,
                _clean_str(data.get("teacher_observations")), _clean_str(data.get("areas_support")),
                _clean_str(data.get("recommendations")), next_date, is_draft, shared,
                datetime.now() if shared else None, user["id"], user["role"],
            ),
        )
        aid = cursor.lastrowid

        if not is_draft:
            _sync_reminders_for_student(cursor, student_id, st["student_name"], st["assigned_teacher_id"], adate, next_date)

        db.commit()
        return jsonify({"status": "success", "assessment_id": aid, "overall_score": overall}), 201
    except ValueError as ve:
        db.rollback()
        return jsonify({"status": "error", "message": str(ve)}), 400
    except Exception as e:
        db.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/assessments/<int:assessment_id>", methods=["PUT", "DELETE"])
@require_roles("admin", "teacher")
def modify_assessment(student_id, assessment_id):
    user = g.current_user
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        if request.method == "DELETE":
            cursor.execute("DELETE FROM assessments WHERE assessment_id = %s AND student_id = %s", (assessment_id, student_id))
            db.commit()
            return jsonify({"status": "success"})

        data = request.get_json(silent=True) or {}
        adate = _clean_date(data.get("assessment_date"))
        comm = _clean_score(data.get("communication_score"))
        social = _clean_score(data.get("social_skills_score"))
        learn = _clean_score(data.get("learning_score"))
        daily = _clean_score(data.get("daily_living_score"))
        ot = _clean_score(data.get("ot_score"))
        speech = _clean_score(data.get("speech_score"))
        behav = _clean_score(data.get("behavioural_score"))
        scores = [x for x in (comm, social, learn, daily, ot, speech, behav) if x is not None]
        overall = _clean_score(data.get("overall_score"))
        if overall is None and scores:
            overall = round(sum(scores) / len(scores), 2)
        is_draft = 1 if data.get("is_draft") else 0
        shared = 1 if (data.get("shared_with_parent") and not is_draft) else 0
        next_date = _clean_date(data.get("next_assessment_date"))

        cursor.execute(
            """
            UPDATE assessments SET
                assessment_date=%s, assessment_period=%s,
                communication_score=%s, social_skills_score=%s, learning_score=%s, daily_living_score=%s,
                ot_score=%s, speech_score=%s, behavioural_score=%s, overall_score=%s,
                teacher_observations=%s, areas_support=%s, recommendations=%s,
                next_assessment_date=%s, is_draft=%s, shared_with_parent=%s,
                shared_at = COALESCE(shared_at, %s)
            WHERE assessment_id = %s AND student_id = %s
            """,
            (
                adate, _clean_str(data.get("assessment_period")) or "Follow-Up",
                comm, social, learn, daily, ot, speech, behav, overall,
                _clean_str(data.get("teacher_observations")), _clean_str(data.get("areas_support")),
                _clean_str(data.get("recommendations")), next_date, is_draft, shared,
                datetime.now() if shared else None, assessment_id, student_id,
            ),
        )
        db.commit()
        return jsonify({"status": "success"})
    except ValueError as ve:
        return jsonify({"status": "error", "message": str(ve)}), 400
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# PARENT SHARING, PDF REPORT & DOCUMENTS
# --------------------------------------------------

@app.route("/api/students/<int:student_id>/share-progress", methods=["POST"])
@require_roles("admin", "teacher")
def share_progress_with_parent(student_id):
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if data.get("confirmed") is not True:
        return jsonify({"status": "error", "message": "Explicit confirmation is required before sharing."}), 400
    expected_id = data.get("expected_student_id")
    if expected_id is not None and int(expected_id) != student_id:
        return jsonify({"status": "error", "message": "Student ID mismatch. Sharing aborted."}), 400

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT student_id, student_name, parent_name, contact FROM students WHERE student_id = %s AND is_deleted = 0", (student_id,))
        st = cursor.fetchone()
        if not st:
            return jsonify({"status": "error", "message": "Student not found."}), 404

        sections = data.get("sections") or ["assessments", "ot", "speech", "behavioural", "special_education", "aba"]
        if not db.in_transaction:
            db.start_transaction()
        if "assessments" in sections:
            cursor.execute("UPDATE assessments SET shared_with_parent = 1, shared_at = COALESCE(shared_at, NOW()) WHERE student_id = %s AND is_draft = 0", (student_id,))
        if "ot" in sections:
            cursor.execute("UPDATE occupational_therapy SET shared_with_parent = 1 WHERE student_id = %s AND is_draft = 0", (student_id,))
        if "speech" in sections:
            cursor.execute("UPDATE speech_language_reports SET shared_with_parent = 1 WHERE student_id = %s AND is_draft = 0", (student_id,))
        if "behavioural" in sections:
            cursor.execute("UPDATE behavioural_therapy SET shared_with_parent = 1 WHERE student_id = %s AND is_draft = 0", (student_id,))
        if "special_education" in sections:
            cursor.execute("UPDATE special_education SET shared_with_parent = 1 WHERE student_id = %s AND is_draft = 0", (student_id,))
        if "aba" in sections:
            cursor.execute("UPDATE aba_reports SET shared_with_parent = 1 WHERE student_id = %s AND is_draft = 0", (student_id,))

        cursor.execute("SELECT parent_id FROM parent_student_links WHERE student_id = %s LIMIT 1", (student_id,))
        prow = cursor.fetchone()
        pid = prow["parent_id"] if prow else None

        rec_name = _clean_str(data.get("recipient_name")) or st.get("parent_name") or "Linked Parent"
        rec_contact = _clean_str(data.get("recipient_contact")) or st.get("contact") or "Parent Dashboard"
        channel = _clean_str(data.get("channel")) or "parent_portal"
        summary = _clean_str(data.get("summary")) or f"Shared latest progress & therapy updates for {st['student_name']}."

        cursor.execute(
            """
            INSERT INTO share_logs (student_id, parent_id, shared_by, recipient_name, recipient_contact, channel, report_summary, shared_sections_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (student_id, pid, user["email"], rec_name[:120], rec_contact[:120], channel[:40], summary, json.dumps(sections)),
        )
        db.commit()
        return jsonify({"status": "success", "message": f"Progress shared with parent for {st['student_name']}."}), 201
    except Exception as e:
        db.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/pdf", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def generate_pdf(student_id):
    user = g.current_user
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        bundle = _fetch_student_bundle(cursor, student_id, for_parent=(user["role"] == "parent"))
        if not bundle:
            return jsonify({"status": "error", "message": "Student not found."}), 404
        pdf_bytes = build_student_pdf(bundle, base_dir=str(BASE_DIR))
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", bundle["student"]["student_name"] or "Student").strip("_")
        filename = f"Vikasam_Report_{student_id}_{safe_name}.pdf"
        disp = "inline" if request.args.get("inline") == "1" else "attachment"
        return Response(pdf_bytes, mimetype="application/pdf", headers={"Content-Disposition": f'{disp}; filename="{filename}"', "Cache-Control": "no-store"})
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/documents", methods=["POST"])
@require_roles("admin", "teacher")
def upload_document(student_id):
    if "file" not in request.files:
        return jsonify({"status": "error", "message": "No file uploaded."}), 400
    file = request.files["file"]
    title = _clean_str(request.form.get("title")) or file.filename
    doc_type = _clean_str(request.form.get("doc_type")) or "Clinical Report"
    shared = 1 if request.form.get("shared_with_parent") in ("1", "true", "on") else 0
    if not file.filename or "." not in file.filename:
        return jsonify({"status": "error", "message": "Invalid filename."}), 400
    ext = file.filename.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_DOC_EXT:
        return jsonify({"status": "error", "message": "Unsupported file type."}), 400

    db = get_db_connection()
    cursor = db.cursor()
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        fname = f"doc_{student_id}_{uuid.uuid4().hex[:8]}_{secure_filename(file.filename)}"
        rel = f"uploads/documents/{fname}"
        doc_dir = UPLOAD_ROOT / "documents"
        doc_dir.mkdir(parents=True, exist_ok=True)
        file.save(str(doc_dir / fname))
        cursor.execute(
            "INSERT INTO student_documents (student_id, title, doc_type, file_path, uploaded_by, shared_with_parent) VALUES (%s,%s,%s,%s,%s,%s)",
            (student_id, title[:150], doc_type[:60], rel, g.current_user["name"], shared),
        )
        db.commit()
        return jsonify({"status": "success", "file_path": rel}), 201
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# REMINDERS & NOTIFICATIONS
# --------------------------------------------------

@app.route("/api/reminders/summary", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def reminders_summary():
    user = g.current_user
    role = user["role"]
    db = get_db_connection()
    cursor = db.cursor()
    try:
        where = "r.status = 'pending' AND s.is_deleted = 0 AND r.due_date <= CURDATE()"
        params = []
        if role == "teacher":
            where += " AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s)"
            params.append(user["id"])
        elif role == "parent":
            where += " AND EXISTS (SELECT 1 FROM parent_student_links psl WHERE psl.student_id = s.student_id AND psl.parent_id = %s)"
            params.append(user["id"])
        cursor.execute(f"SELECT COUNT(*) FROM assessment_reminders r JOIN students s ON s.student_id = r.student_id WHERE {where}", tuple(params))
        return jsonify({"status": "success", "due_count": cursor.fetchone()[0]})
    finally:
        cursor.close()
        db.close()


@app.route("/api/reminders", methods=["GET"])
@require_roles("admin", "teacher", "parent")
def list_reminders():
    user = g.current_user
    role = user["role"]
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        where = "s.is_deleted = 0 AND r.status != 'archived'"
        params = []
        if role == "teacher":
            where += " AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s)"
            params.append(user["id"])
        elif role == "parent":
            where += " AND EXISTS (SELECT 1 FROM parent_student_links psl WHERE psl.student_id = s.student_id AND psl.parent_id = %s)"
            params.append(user["id"])
        cursor.execute(
            f"""
            SELECT r.*, s.student_name, t.teacher_name
            FROM assessment_reminders r
            JOIN students s ON s.student_id = r.student_id
            LEFT JOIN teachers t ON t.teacher_id = s.assigned_teacher_id
            WHERE {where}
            ORDER BY FIELD(r.status, 'pending', 'completed'), r.due_date ASC
            """,
            tuple(params),
        )
        today_str = date.today().strftime("%Y-%m-%d")
        items = []
        for r in cursor.fetchall():
            item = _ser_row(r)
            item["is_overdue"] = item["status"] == "pending" and item["due_date"] <= today_str
            items.append(item)
        return jsonify({"status": "success", "reminders": items})
    finally:
        cursor.close()
        db.close()


@app.route("/api/reminders/<int:reminder_id>/complete", methods=["POST"])
@require_roles("admin", "teacher")
def complete_reminder(reminder_id):
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("UPDATE assessment_reminders SET status = 'completed', completed_at = NOW() WHERE reminder_id = %s", (reminder_id,))
        db.commit()
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


@app.route("/api/students/<int:student_id>/reminders", methods=["POST"])
@require_roles("admin", "teacher")
def schedule_reminder(student_id):
    data = request.get_json(silent=True) or {}
    due = _clean_date(data.get("due_date"))
    rtype = _clean_str(data.get("reminder_type")) or "Scheduled"
    if not due:
        return jsonify({"status": "error", "message": "Next assessment due date is required."}), 400
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if not _can_access_student(cursor, g.current_user, student_id):
            return jsonify({"status": "error", "message": "Access denied."}), 403
        cursor.execute("SELECT student_name, assigned_teacher_id FROM students WHERE student_id = %s AND is_deleted = 0", (student_id,))
        st = cursor.fetchone()
        if not st:
            return jsonify({"status": "error", "message": "Student not found."}), 404
        msg = _clean_str(data.get("message")) or f"{st['student_name']} is scheduled for a {rtype} progress assessment."
        cursor.execute(
            """
            INSERT INTO assessment_reminders (student_id, teacher_id, reminder_type, base_assessment_date, due_date, status, message)
            VALUES (%s, %s, %s, CURDATE(), %s, 'pending', %s)
            ON DUPLICATE KEY UPDATE due_date = VALUES(due_date), message = VALUES(message), status = 'pending'
            """,
            (student_id, st["assigned_teacher_id"], rtype[:30], due, msg[:255]),
        )
        db.commit()
        return jsonify({"status": "success", "message": "Assessment reminder scheduled."}), 201
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# FEEDBACK MODULE
# --------------------------------------------------

@app.route("/api/feedback", methods=["GET", "POST"])
@require_roles("admin", "teacher", "parent")
def feedback_endpoint():
    user = g.current_user
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        if request.method == "GET":
            if user["role"] == "admin":
                cursor.execute(
                    """
                    SELECT f.*, s.student_name
                    FROM feedback f
                    LEFT JOIN students s ON s.student_id = f.student_id
                    ORDER BY f.feedback_date DESC
                    """
                )
            elif user["role"] == "teacher":
                cursor.execute(
                    """
                    SELECT f.*, s.student_name
                    FROM feedback f
                    LEFT JOIN students s ON s.student_id = f.student_id
                    WHERE (f.sender_role = 'teacher' AND f.sender_id = %s)
                       OR (f.student_id IS NOT NULL AND (s.assigned_teacher_id IS NULL OR s.assigned_teacher_id = %s))
                    ORDER BY f.feedback_date DESC
                    """,
                    (user["id"], user["id"]),
                )
            else:
                cursor.execute(
                    """
                    SELECT f.*, s.student_name
                    FROM feedback f
                    LEFT JOIN students s ON s.student_id = f.student_id
                    WHERE f.sender_role = %s AND f.sender_id = %s
                    ORDER BY f.feedback_date DESC
                    """,
                    (user["role"], user["id"]),
                )
            return jsonify({"status": "success", "feedback": [_ser_row(r) for r in cursor.fetchall()]})

        data = request.get_json(silent=True) or {}
        msg = _clean_str(data.get("feedback_message"))
        if not msg:
            return jsonify({"status": "error", "message": "Feedback message is required."}), 400
        sid = _clean_int(data.get("student_id"))
        if sid and not _can_access_student(cursor, user, sid):
            return jsonify({"status": "error", "message": "You cannot submit feedback for an unlinked student."}), 403

        pid = user["id"] if user["role"] == "parent" else None
        cursor.execute(
            """
            INSERT INTO feedback (parent_id, student_id, sender_name, sender_role, sender_id, category, feedback_message)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (pid, sid, _clean_str(data.get("sender_name")) or user["name"], user["role"], user["id"], _clean_str(data.get("category")) or "General", msg),
        )
        db.commit()
        return jsonify({"status": "success", "feedback_id": cursor.lastrowid}), 201
    finally:
        cursor.close()
        db.close()


@app.route("/api/feedback/<int:feedback_id>", methods=["PUT"])
@require_roles("admin", "teacher")
def manage_feedback(feedback_id):
    data = request.get_json(silent=True) or {}
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "UPDATE feedback SET status = %s, admin_reply = %s, replied_at = NOW() WHERE feedback_id = %s",
            (_clean_str(data.get("status")) or "reviewed", _clean_str(data.get("admin_reply")), feedback_id),
        )
        db.commit()
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


# --------------------------------------------------
# ADMIN MANAGEMENT ROUTES
# --------------------------------------------------

@app.route("/api/admin/overview", methods=["GET"])
@require_roles("admin")
def admin_overview():
    db = get_db_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT teacher_id, teacher_name, email, username, phone, specialization, is_active, created_at
            FROM teachers ORDER BY teacher_id DESC;
            SELECT p.parent_id, p.parent_name, p.email, p.username, p.phone, p.is_active,
                   GROUP_CONCAT(CONCAT(s.student_name, ' (#', s.student_id, ')') SEPARATOR ', ') AS linked_children
            FROM parents p
            LEFT JOIN parent_student_links psl ON psl.parent_id = p.parent_id
            LEFT JOIN students s ON s.student_id = psl.student_id AND s.is_deleted = 0
            GROUP BY p.parent_id
            ORDER BY p.parent_id DESC;
            SELECT a.assessment_id, a.student_id, s.student_name, a.assessment_date, a.assessment_period, a.overall_score, a.verified_by_admin, a.shared_with_parent
            FROM assessments a
            JOIN students s ON s.student_id = a.student_id
            WHERE s.is_deleted = 0 AND a.is_draft = 0
            ORDER BY a.assessment_date DESC, a.assessment_id DESC
            LIMIT 30;
            """
        )
        sets = [rows for _, rows in cursor.fetchsets()]
        teachers = [_ser_row(r) for r in sets[0]]
        parents = [_ser_row(r) for r in sets[1]]
        assessments = [_ser_row(r) for r in sets[2]]

        return jsonify({"status": "success", "teachers": teachers, "parents": parents, "assessments": assessments})
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/teachers", methods=["POST"])
@require_roles("admin")
def admin_create_teacher():
    data = request.get_json(silent=True) or {}
    name = _clean_str(data.get("name"))
    email = (_clean_str(data.get("email")) or "").lower()
    password = data.get("password") or ""
    if not name or not email or len(password) < 8:
        return jsonify({"status": "error", "message": "Name, email, and 8+ char password are required."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "INSERT INTO teachers (teacher_name, email, phone, username, specialization, password) VALUES (%s,%s,%s,%s,%s,%s)",
            (name, email, (_clean_str(data.get("phone")) or "")[:15] or None, _clean_str(data.get("username")), _clean_str(data.get("specialization")), generate_password_hash(password)),
        )
        db.commit()
        return jsonify({"status": "success", "teacher_id": cursor.lastrowid}), 201
    except mysql.connector.Error as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/teachers/<int:teacher_id>/toggle", methods=["POST"])
@require_roles("admin")
def admin_toggle_teacher(teacher_id):
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("UPDATE teachers SET is_active = NOT is_active WHERE teacher_id = %s", (teacher_id,))
        db.commit()
        _USER_CACHE.pop(("teacher", teacher_id), None)
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/parents", methods=["POST"])
@require_roles("admin")
def admin_create_parent():
    data = request.get_json(silent=True) or {}
    name = _clean_str(data.get("name"))
    email = (_clean_str(data.get("email")) or "").lower()
    password = data.get("password") or ""
    if not name or not email or len(password) < 8:
        return jsonify({"status": "error", "message": "Name, email, and 8+ char password are required."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "INSERT INTO parents (parent_name, email, phone, username, password) VALUES (%s,%s,%s,%s,%s)",
            (name, email, (_clean_str(data.get("phone")) or "")[:15] or None, _clean_str(data.get("username")), generate_password_hash(password)),
        )
        pid = cursor.lastrowid
        sid = _clean_int(data.get("student_id"))
        if sid:
            cursor.execute("INSERT IGNORE INTO parent_student_links (parent_id, student_id, relationship) VALUES (%s, %s, %s)", (pid, sid, _clean_str(data.get("relationship")) or "Parent"))
        db.commit()
        return jsonify({"status": "success", "parent_id": pid}), 201
    except mysql.connector.Error as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/link-parent", methods=["POST"])
@require_roles("admin")
def admin_link_parent():
    data = request.get_json(silent=True) or {}
    pid = _clean_int(data.get("parent_id"))
    sid = _clean_int(data.get("student_id"))
    if not pid or not sid:
        return jsonify({"status": "error", "message": "Parent ID and Student ID are required."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "INSERT INTO parent_student_links (parent_id, student_id, relationship) VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE relationship = VALUES(relationship), can_view_reports = 1",
            (pid, sid, _clean_str(data.get("relationship")) or "Parent"),
        )
        db.commit()
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/assign-teacher", methods=["POST"])
@require_roles("admin")
def admin_assign_teacher():
    data = request.get_json(silent=True) or {}
    sid = _clean_int(data.get("student_id"))
    tid = _clean_int(data.get("teacher_id"))
    if not sid:
        return jsonify({"status": "error", "message": "Student ID is required."}), 400
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("UPDATE students SET assigned_teacher_id = %s WHERE student_id = %s", (tid, sid))
        cursor.execute("UPDATE assessment_reminders SET teacher_id = %s WHERE student_id = %s AND status = 'pending'", (tid, sid))
        db.commit()
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


@app.route("/api/admin/verify-assessment/<int:assessment_id>", methods=["POST"])
@require_roles("admin")
def admin_verify_assessment(assessment_id):
    db = get_db_connection()
    cursor = db.cursor()
    try:
        cursor.execute("UPDATE assessments SET verified_by_admin = 1 WHERE assessment_id = %s", (assessment_id,))
        db.commit()
        return jsonify({"status": "success"})
    finally:
        cursor.close()
        db.close()


if __name__ == "__main__":
    print("Starting Vikasam Seva Foundation server...")
    app.run(host="127.0.0.1", port=5000, debug=True)
