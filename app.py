import os
import sys
import random
import time
import sqlite3
import secrets
import re
import json
import ssl
import hashlib
import smtplib
import threading
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from datetime import datetime, timedelta
from urllib.parse import urlparse
from functools import wraps

import requests
import pandas as pd
from flask import (
    Flask,
    render_template,
    jsonify,
    request,
    redirect,
    url_for,
    session,
    render_template_string
)
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_env_file(path):
    """โหลดตัวแปรจากไฟล์ .env (รูปแบบ KEY=VALUE บรรทัดละหนึ่งค่า ไม่รองรับคอมเมนต์ท้ายบรรทัด)
    ไม่ทับตัวแปรที่ตั้งไว้ใน environment อยู่แล้ว และไม่มีไฟล์ก็ข้ามได้"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                if key.startswith("export "):
                    key = key[len("export "):].strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                if key and key not in os.environ:
                    os.environ[key] = value
    except FileNotFoundError:
        pass


_load_env_file(os.path.join(BASE_DIR, ".env"))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
    static_url_path="/static"
)

# SECRET_KEY: ควรตั้ง FLASK_SECRET_KEY (อย่างน้อย 32 ตัวอักษร) ใน .env ไม่เช่นนั้นจะสุ่มใหม่ทุกครั้งที่เริ่มระบบ (session เดิมหลุด)
# สร้างค่าด้วย: python -c "import secrets; print(secrets.token_hex(32))"
_secret_env = os.environ.get("FLASK_SECRET_KEY", "")
SECRET_KEY_FROM_ENV = len(_secret_env) >= 32
app.secret_key = _secret_env if SECRET_KEY_FROM_ENV else secrets.token_hex(32)

# คุกกี้ session: HttpOnly (JavaScript อ่านไม่ได้), SameSite=Lax (ไม่ส่งไปกับคำขอ POST ข้ามเว็บ), อายุ 8 ชั่วโมง
# SESSION_COOKIE_SECURE=1 ใช้เมื่อเปิดผ่าน HTTPS เท่านั้น (ถ้าเปิดเป็น HTTP แล้วตั้งค่านี้ เบราว์เซอร์จะไม่เก็บคุกกี้)
# ตั้งชื่อคุกกี้เฉพาะ เพราะคุกกี้ของ localhost ใช้ร่วมกันทุกพอร์ต (กันชนกับแอป Flask อื่นบนเครื่องเดียวกัน)
SESSION_COOKIE_SECURE_ON = os.environ.get("SESSION_COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes"}
app.config.update(
    SESSION_COOKIE_NAME="nids_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=SESSION_COOKIE_SECURE_ON,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=max(1, int(os.environ.get("SESSION_LIFETIME_HOURS", "8")))),
)


# ---------------------------------------------------------------------------
# 0. Security hooks (CSRF: ตรวจต้นทางของคำขอที่เปลี่ยนข้อมูล, ส่วนหัวความปลอดภัย)
# ---------------------------------------------------------------------------
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.before_request
def same_origin_guard():
    """คำขอ POST/PUT/PATCH/DELETE จากเบราว์เซอร์ต้องมาจากเว็บเดียวกัน (ตรวจส่วนหัว Origin หรือ Referer)
    ใช้คู่กับ SameSite=Lax ไม่ต้องแก้ฟอร์ม/JavaScript ของหน้าเว็บ ถ้าไม่มีทั้งสองส่วนหัวถือว่าไม่ใช่เบราว์เซอร์
    (เช่น requests/curl/สคริปต์ benchmark) ซึ่งไม่เป็นช่องทาง CSRF เพราะต้องมีคุกกี้ของเหยื่อ"""
    if request.method in _SAFE_METHODS:
        return None
    source = request.headers.get("Origin") or request.headers.get("Referer")
    if not source:
        return None
    allowed = {request.host}
    if APP_BASE_URL:
        allowed.add(urlparse(APP_BASE_URL).netloc)
    if urlparse(source).netloc not in allowed:
        return jsonify({"success": False, "error": "คำขอข้ามต้นทาง (cross-origin) ถูกปฏิเสธ"}), 403
    return None


@app.after_request
def add_security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    # same-origin: ไม่ส่ง Referer (ซึ่งอาจมีโทเคนในลิงก์ยืนยัน/รีเซ็ต) ไปยังเว็บอื่นหรือ CDN แต่ยังส่ง Origin ตามปกติ
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.context_processor
def inject_asset_helpers():
    """asset_url: ต่อเลขเวอร์ชัน (เวลาแก้ไขไฟล์) ท้ายลิงก์ไฟล์ static เพื่อให้เบราว์เซอร์ไม่ใช้ไฟล์เก่าจากแคช
    fonts_local / chart_local: มีไฟล์ในเครื่อง (static/fonts, static/vendor จาก vendor_assets.py) หรือไม่
    ถ้ามีจะใช้ไฟล์ในเครื่อง (ทำงานออฟไลน์ได้) ถ้าไม่มีจะใช้ CDN เหมือนเดิม"""
    static_dir = app.static_folder

    def asset_url(filename):
        path = os.path.join(static_dir, filename)
        v = int(os.path.getmtime(path)) if os.path.exists(path) else 0
        return url_for("static", filename=filename, v=v)

    return {
        "asset_url": asset_url,
        "fonts_local": os.path.exists(os.path.join(static_dir, "fonts", "fonts.css")),
        "chart_local": os.path.exists(os.path.join(static_dir, "vendor", "chart.umd.min.js")),
    }

total_simulated_flows = 0
normal_simulated_flows = 0

DB_PATH = os.path.abspath(os.environ.get("NIDS_DB_PATH", os.path.join(BASE_DIR, "nids.db")))


# ---------------------------------------------------------------------------
# 1. Database Setup
# ---------------------------------------------------------------------------

def get_db_conn():
    """สร้าง connection พร้อม WAL mode + timeout"""
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_conn()
    cursor = conn.cursor()

    # Admin
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS admins (
            admin_id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            email_verified INTEGER NOT NULL DEFAULT 1,
            verify_token_hash TEXT,
            verify_token_expires INTEGER,
            reset_token_hash TEXT,
            reset_token_expires INTEGER,
            pending_email TEXT,
            pending_email_token_hash TEXT,
            pending_email_expires INTEGER,
            session_version INTEGER NOT NULL DEFAULT 0
        )
    ''')

    # Migrate: เพิ่มคอลัมน์ยืนยันอีเมล (บัญชีเดิมถือว่ายืนยันแล้ว)
    cursor.execute("PRAGMA table_info(admins)")
    admin_cols = [row[1] for row in cursor.fetchall()]
    if "email_verified" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")
    if "verify_token_hash" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN verify_token_hash TEXT")
    if "verify_token_expires" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN verify_token_expires INTEGER")
    if "reset_token_hash" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN reset_token_hash TEXT")
    if "reset_token_expires" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN reset_token_expires INTEGER")
    # Migrate: เปลี่ยนอีเมลโดยต้องยืนยันที่อีเมลใหม่ก่อน + เวอร์ชัน session (ใช้ทำให้ session เก่าหมดอายุหลังเปลี่ยน/รีเซ็ตรหัสผ่าน)
    if "pending_email" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN pending_email TEXT")
    if "pending_email_token_hash" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN pending_email_token_hash TEXT")
    if "pending_email_expires" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN pending_email_expires INTEGER")
    if "session_version" not in admin_cols:
        cursor.execute("ALTER TABLE admins ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")

    # Models
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS models (
            model_id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            model_name TEXT NOT NULL,
            model_type TEXT NOT NULL,
            accuracy REAL,
            precision_score REAL,
            recall_score REAL,
            f1_score REAL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (admin_id) REFERENCES admins (admin_id)
        )
    ''')

    # Incident Logs
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS incident_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            src_ip TEXT NOT NULL,
            dst_ip TEXT NOT NULL,
            actual_label TEXT,
            attack_type TEXT NOT NULL,
            detection_type TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            risk_score INTEGER NOT NULL,
            processing_time_ms REAL NOT NULL,
            admin_id INTEGER,
            model_id INTEGER,
            FOREIGN KEY (admin_id) REFERENCES admins (admin_id),
            FOREIGN KEY (model_id) REFERENCES models (model_id)
        )
    ''')

    # Notifications
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sent_at TEXT NOT NULL,
            incident_id INTEGER,
            attack_type TEXT,
            recipient TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'LINE'
        )
    ''')

    # Migrate: ฐานข้อมูลเดิมที่ยังไม่มีคอลัมน์ channel (ข้อมูลเดิมถือเป็น LINE)
    cursor.execute("PRAGMA table_info(notifications)")
    if "channel" not in [row[1] for row in cursor.fetchall()]:
        cursor.execute("ALTER TABLE notifications ADD COLUMN channel TEXT NOT NULL DEFAULT 'LINE'")

    # Latency Logs
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS latency_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            ml_processing_ms REAL NOT NULL,
            result_processing_ms REAL NOT NULL,
            database_logging_ms REAL NOT NULL,
            notification_ms REAL NOT NULL,
            server_e2e_ms REAL NOT NULL,
            detection_type TEXT NOT NULL,
            risk_level TEXT NOT NULL
        )
    ''')

    # Indexes (เพิ่มความเร็ว)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_incident_ts ON incident_logs(timestamp)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_incident_risk ON incident_logs(risk_level)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_latency_ts ON latency_logs(timestamp)")

    conn.commit()
    conn.close()


init_db()


def seed_default_admin():
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM admins")
    count = cursor.fetchone()[0]
    if count == 0:
        # ใช้รหัสผ่านจาก NIDS_ADMIN_PASSWORD (อย่างน้อย 8 ตัวอักษร) ถ้าไม่ตั้งจะสุ่มให้และแสดงครั้งเดียวในหน้าต่างนี้
        env_pw = os.environ.get("NIDS_ADMIN_PASSWORD", "")
        use_env = len(env_pw) >= 8
        initial_pw = env_pw if use_env else secrets.token_urlsafe(12)
        cursor.execute('''
            INSERT INTO admins (username, email, password_hash, created_at)
            VALUES (?, ?, ?, ?)
        ''', (
            "admin",
            "admin@nids.local",
            generate_password_hash(initial_pw),
            time.strftime('%Y-%m-%d %H:%M:%S')
        ))
        conn.commit()
        if use_env:
            print("[SEED] สร้างบัญชี Admin เริ่มต้น: admin@nids.local (รหัสผ่านตามที่ตั้งใน NIDS_ADMIN_PASSWORD)")
        else:
            print(f"[SEED] สร้างบัญชี Admin เริ่มต้น: admin@nids.local | รหัสผ่านชั่วคราว: {initial_pw}")
            print("[SEED] ⚠️ รหัสผ่านนี้แสดงครั้งเดียว กรุณาจดไว้แล้วเปลี่ยนที่หน้าโปรไฟล์หลังเข้าสู่ระบบ")
    conn.close()


seed_default_admin()


# ---------------------------------------------------------------------------
# 2. Auth Helpers
# ---------------------------------------------------------------------------

def _session_is_valid():
    """session ต้องมี admin_id ที่ยังอยู่ในระบบ และเวอร์ชัน (sv) ตรงกับในฐานข้อมูล
    เวอร์ชันจะเพิ่มเมื่อรีเซ็ต/เปลี่ยนรหัสผ่านหรือเปลี่ยนอีเมล ทำให้ session เดิมที่ออกไปก่อนหน้าใช้ไม่ได้"""
    admin_id = session.get("admin_id")
    if not admin_id:
        return False
    conn = get_db_conn()
    try:
        row = conn.execute("SELECT session_version FROM admins WHERE admin_id = ?", (admin_id,)).fetchone()
    finally:
        conn.close()
    return row is not None and session.get("sv") == row["session_version"]


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not _session_is_valid():
            session.clear()
            if request.path.startswith("/api/"):
                resp = jsonify({"error": "Unauthorized. Please login first."})
                resp.status_code = 401
                resp.headers["X-Session-Expired"] = "1"
                return resp
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)
    return wrapped


# จำกัดการเดารหัสผ่าน: ผิดเกิน LOGIN_MAX_FAILS ครั้งต่อ (IP, อีเมล) หรือเกิน LOGIN_IP_MAX_FAILS ครั้งต่อ IP
# ภายใน LOGIN_WINDOW_SEC จะถูกล็อก LOGIN_LOCK_SEC (เก็บในหน่วยความจำ รีสตาร์ทแล้วรีเซ็ต)
LOGIN_MAX_FAILS = 5
LOGIN_IP_MAX_FAILS = 30
LOGIN_WINDOW_SEC = 10 * 60
LOGIN_LOCK_SEC = 10 * 60
_login_fails = {}
_login_locked_until = {}
_login_lock = threading.Lock()
# แฮชหลอกไว้ตรวจเมื่อไม่พบอีเมล เพื่อให้เวลาตอบใกล้เคียงกัน (กันเดาว่ามีอีเมลนี้ในระบบจากเวลาตอบ)
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(16))


def _login_keys(ip, email):
    return (("p", ip, email[:254]), LOGIN_MAX_FAILS), (("i", ip), LOGIN_IP_MAX_FAILS)


def _login_retry_after(ip, email):
    """คืนจำนวนวินาทีที่ต้องรอ (0 = ล็อกอินได้)"""
    now = time.monotonic()
    with _login_lock:
        until = max(_login_locked_until.get(k, 0) for k, _ in _login_keys(ip, email))
    return int(until - now) + 1 if until > now else 0


def _login_record_failure(ip, email):
    now = time.monotonic()
    with _login_lock:
        if len(_login_fails) > 5000:   # กันหน่วยความจำโตไม่จำกัดเมื่อถูกยิงด้วยอีเมลแปลกๆ จำนวนมาก
            for k in [k for k, v in _login_fails.items() if not v or now - v[-1] > LOGIN_WINDOW_SEC]:
                _login_fails.pop(k, None)
            for k in [k for k, v in _login_locked_until.items() if v <= now]:
                _login_locked_until.pop(k, None)
        for key, limit in _login_keys(ip, email):
            recent = [x for x in _login_fails.get(key, []) if now - x < LOGIN_WINDOW_SEC]
            recent.append(now)
            if len(recent) >= limit:
                _login_locked_until[key] = now + LOGIN_LOCK_SEC
                recent = []
            _login_fails[key] = recent


def _login_clear(ip, email):
    with _login_lock:
        _login_fails.pop(("p", ip, email[:254]), None)


def get_current_admin_id():
    return session.get("admin_id")


def get_latest_model_id():
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT model_id FROM models ORDER BY created_at DESC, model_id DESC LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# 3. DB Helpers
# ---------------------------------------------------------------------------

def save_incident_to_db(log_data):
    try:
        conn = get_db_conn()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO incident_logs (timestamp, src_ip, dst_ip, actual_label,
                attack_type, detection_type, risk_level, risk_score,
                processing_time_ms, admin_id, model_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            log_data["timestamp"],
            log_data["src_ip"],
            log_data["dst_ip"],
            log_data["actual_label"],
            log_data["attack_type"],
            log_data["detection_type"],
            log_data["risk_level"],
            log_data["risk_score"],
            log_data["processing_time_ms"],
            log_data.get("admin_id"),
            log_data.get("model_id")
        ))
        inc_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return inc_id
    except Exception as e:
        print(f"[DB ERROR] บันทึก Log ล้มเหลว: {e}")
        return None


def save_notification_to_db(incident_id, attack_type, recipient, message, status, channel="LINE"):
    try:
        conn = get_db_conn()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO notifications (sent_at, incident_id, attack_type, recipient, message, status, channel)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (time.strftime('%Y-%m-%d %H:%M:%S'), incident_id, attack_type, recipient, message, status, channel))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[DB ERROR] บันทึก Notification ล้มเหลว: {e}")


def save_latency_to_db(ml_ms, result_ms, db_ms, noti_ms, e2e_ms, detection_type, risk_level):
    try:
        conn = get_db_conn()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO latency_logs (timestamp, ml_processing_ms, result_processing_ms,
                database_logging_ms, notification_ms, server_e2e_ms, detection_type, risk_level)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (time.strftime('%Y-%m-%d %H:%M:%S'), ml_ms, result_ms, db_ms, noti_ms, e2e_ms, detection_type, risk_level))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[LATENCY DB ERROR] {e}")


# ---------------------------------------------------------------------------
# 4. Hybrid Engine + Dataset
# ---------------------------------------------------------------------------

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

detector = None
try:
    from hybrid_engine import HybridDetector
except ImportError as e:
    print(f"[NIDS ENGINE] ❌ Import hybrid_engine.py ล้มเหลว: {e}")
else:
    try:
        detector = HybridDetector()
        print("[NIDS ENGINE] ✅ โหลดโมเดล HybridDetector (RF + IF) สำเร็จ พร้อมใช้งานจริง")
    except Exception as e:
        print(f"[NIDS ENGINE] ❌ โหลด HybridDetector ไม่สำเร็จ: {type(e).__name__} {e}")

from config import MODEL_DIR
from src.model_registry import register_evaluation


def register_existing_model():
    """ฐานข้อมูลใหม่ (ตาราง models ว่าง) แต่มีโมเดลที่ฝึกไว้แล้ว: ลงทะเบียนจาก test_metrics.json ที่ main_train.py บันทึกไว้
    ไม่ต้องฝึกใหม่ และเหตุการณ์ใหม่จะอ้างอิง model_id ได้ ; เวลาที่ลงทะเบียน = เวลาของไฟล์โมเดล (ตรงกับ "ฝึกล่าสุด" บนหน้าเว็บ)"""
    if detector is None or get_latest_model_id() is not None:
        return
    try:
        with open(os.path.join(MODEL_DIR, "test_metrics.json"), encoding="utf-8") as f:
            metrics = json.load(f)
        trained = max(os.path.getmtime(os.path.join(MODEL_DIR, n)) for n in ("rf_model.pkl", "if_model.pkl"))
        # ให้ Hybrid เป็นแถวสุดท้าย = โมเดลล่าสุด
        ordered = {n: metrics[n] for n in ("Random Forest", "Isolation Forest", "Hybrid (RF -> IF)")}
        register_evaluation(ordered, DB_PATH, when=trained)
        print("[NIDS ENGINE] ลงทะเบียนโมเดลที่มีอยู่ลงตาราง models แล้ว")
    except Exception as e:
        print(f"[NIDS ENGINE] ลงทะเบียนโมเดลที่มีอยู่ไม่สำเร็จ: {type(e).__name__}: {e}")


register_existing_model()

# ---------------------------------------------------------------------------
# Replay: ใช้ Test set (20%) ที่ main_train.py บันทึกไว้ (models/test_split.pkl)
# เป็นข้อมูลที่โมเดลไม่เคยเห็นตอนเทรน ผ่านขั้นตอนทำความสะอาดแล้ว และป้ายกำกับสะอาดตรงกับชื่อคลาสของโมเดล
# ---------------------------------------------------------------------------
import joblib

TEST_SPLIT_PATH = os.path.join(MODEL_DIR, "test_split.pkl")
replay_X = None        # numpy array (แถว x ฟีเจอร์)
replay_cols = None     # ชื่อฟีเจอร์ตามลำดับคอลัมน์ของ replay_X
replay_labels = None   # ป้ายชนิดทราฟฟิกจริง (Label) ของแต่ละแถว

try:
    _split = joblib.load(TEST_SPLIT_PATH)
    _X = _split["X"]
    replay_cols = list(_X.columns)
    replay_X = _X.to_numpy(dtype="float64")
    replay_labels = _split["y_multi"].to_numpy()
    if len(replay_X) == 0 or len(replay_X) != len(replay_labels):
        raise ValueError("test_split.pkl ว่างเปล่า หรือจำนวนแถวไม่ตรงกับป้ายกำกับ")
    del _split, _X
    print(f"[NIDS DATA] ✅ โหลด Test set สำหรับ Replay สำเร็จ ({len(replay_X):,} flows, {len(replay_cols)} ฟีเจอร์)")
except Exception as e:
    replay_X = replay_cols = replay_labels = None
    print(f"[NIDS DATA] ❌ โหลด {TEST_SPLIT_PATH} ไม่สำเร็จ: {type(e).__name__}: {e}")

# ตรวจว่าฟีเจอร์ใน Replay ครบตามที่โมเดลต้องการ (กันความคลาดเคลื่อนระหว่าง test_split.pkl กับโมเดลที่ใช้งาน)
if detector is not None and replay_X is not None:
    _missing = [f for f in detector.features if f not in replay_cols]
    if _missing:
        print(f"[NIDS DATA] ❌ test_split.pkl ขาดฟีเจอร์ที่โมเดลต้องการ: {_missing[:5]} — ปิดการ Replay (ให้รัน main_train.py ใหม่)")
        replay_X = replay_cols = replay_labels = None


# อุ่นเครื่อง: ทำนาย 1 ครั้งตอนเริ่มระบบ เพื่อให้คำขอแรกไม่ช้ากว่าปกติ (cold start) และไม่ดึงค่าเฉลี่ย latency ขึ้น
if detector is not None and replay_X is not None:
    try:
        detector.predict_flow(dict(zip(replay_cols, replay_X[0])))
    except Exception as e:
        print(f"[NIDS ENGINE] ⚠️ อุ่นเครื่องโมเดลไม่สำเร็จ: {type(e).__name__}: {e}")


# ---------------------------------------------------------------------------
# 5. LINE Messaging
# ---------------------------------------------------------------------------

LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
LINE_USER_ID = os.environ.get("LINE_USER_ID", "")
LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


_line_warned = False

# ตัวจำกัดการส่ง LINE (กันท่วมกล่องข้อความและโควตาข้อความรายเดือนของบัญชี LINE Official Account)
#   LINE_COOLDOWN_SEC : ประเภทการโจมตีเดียวกันส่งซ้ำได้ไม่เกิน 1 ข้อความต่อช่วงนี้ (ค่าเริ่มต้น 60 วินาที, 0 = ไม่จำกัด)
#   LINE_MAX_PER_DAY  : เพดานจำนวนข้อความต่อวัน (ค่าเริ่มต้น 10, 0 = ไม่จำกัด)
# ข้อความที่ถูกข้ามเพราะครบเพดานรายวันจะบันทึกในประวัติแจ้งเตือนเป็นสถานะ skipped
# เหตุการณ์ที่ถูกข้ามยังถูกบันทึกในบันทึกเหตุการณ์ตามปกติ เพียงไม่ส่ง LINE (ตัวนับเก็บในหน่วยความจำ รีสตาร์ทแล้วเริ่มใหม่)
LINE_COOLDOWN_SEC = int(os.environ.get("LINE_COOLDOWN_SEC", "60"))
LINE_MAX_PER_DAY = int(os.environ.get("LINE_MAX_PER_DAY", "10"))
_line_last_sent = {}
_line_day = {"date": "", "count": 0}
_line_suppressed = 0
_line_lock = threading.Lock()


def _line_reserve(attack_type, check_cooldown=True):
    """คืน "ok" = ส่งได้ (จองโควตาแล้ว) / "cooldown" = ข้ามเพราะเพิ่งส่งประเภทนี้ / "cap" = ข้ามเพราะครบเพดานรายวัน
    check_cooldown=False ใช้กับข้อความสรุปยอด (ช่วงเวลาของสรุปยอดเป็นตัวจำกัดความถี่อยู่แล้ว เหลือเฉพาะเพดานรายวัน)"""
    global _line_suppressed
    now = time.monotonic()
    today = time.strftime("%Y-%m-%d")
    key = attack_type or "_"
    with _line_lock:
        if _line_day["date"] != today:
            _line_day["date"], _line_day["count"] = today, 0
        last = _line_last_sent.get(key)
        in_cooldown = check_cooldown and LINE_COOLDOWN_SEC > 0 and last is not None and (now - last) < LINE_COOLDOWN_SEC
        over_cap = LINE_MAX_PER_DAY > 0 and _line_day["count"] >= LINE_MAX_PER_DAY
        if in_cooldown:
            _line_suppressed += 1
            return "cooldown"
        _line_last_sent[key] = now   # นับรวมกรณีครบเพดาน เพื่อให้บันทึก "ข้าม" ไม่ถี่กว่าช่วง cooldown
        if over_cap:
            _line_suppressed += 1
            return "cap"
        _line_day["count"] += 1
        return "ok"


def _line_release():
    """ส่งไม่สำเร็จ: คืนโควตารายวัน (ข้อความไม่ได้ถูกนับกับ LINE) แต่คง cooldown ไว้ กันยิงซ้ำถี่ๆ"""
    with _line_lock:
        _line_day["count"] = max(0, _line_day["count"] - 1)


def send_line_alert(message: str, incident_id=None, attack_type="", respect_limits=True, digest=False):
    """ส่ง LINE คืน True เมื่อส่งสำเร็จ (รายละเอียดพารามิเตอร์ดู _send_line)"""
    return _send_line(message, incident_id, attack_type, respect_limits, digest) == "sent"


def _send_line(message: str, incident_id=None, attack_type="", respect_limits=True, digest=False):
    """คืน "sent" / "cooldown" / "cap" / "unconfigured" / "error"
    respect_limits=False ใช้กับการกด 'ส่งซ้ำ' เอง (ข้าม cooldown/เพดาน แต่ยังนับจำนวนที่ส่ง)
    digest=True ใช้กับข้อความสรุปยอด (ไม่ตรวจ LINE_COOLDOWN_SEC ตรวจเฉพาะเพดานรายวัน)"""
    global _line_warned
    recipient = "ทีมเฝ้าระวังเครือข่าย"
    reserved = False
    if LINE_CHANNEL_ACCESS_TOKEN and LINE_USER_ID:
        if respect_limits:
            verdict = _line_reserve(attack_type, check_cooldown=not digest)
            if verdict != "ok":
                if verdict == "cap":   # ไม่ข้ามแบบเงียบ: ให้เห็นในประวัติแจ้งเตือนและกดส่งซ้ำเองได้
                    save_notification_to_db(incident_id, attack_type, recipient, message, "skipped")
                return verdict
            reserved = True
        else:
            with _line_lock:
                _line_day["count"] += 1
            reserved = True
    if not LINE_CHANNEL_ACCESS_TOKEN or not LINE_USER_ID:
        if not _line_warned:   # แจ้งเตือนครั้งเดียว ไม่ท่วมเทอร์มินัล
            print("[LINE] ❌ ยังไม่ได้ตั้งค่า LINE_CHANNEL_ACCESS_TOKEN / LINE_USER_ID ในหน้าต่างนี้ จึงส่งแจ้งเตือนไม่ได้")
            _line_warned = True
        save_notification_to_db(incident_id, attack_type, recipient, message, "failed")
        return "unconfigured"
    headers = {"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {"to": LINE_USER_ID, "messages": [{"type": "text", "text": message[:5000]}]}
    try:
        resp = requests.post(LINE_PUSH_URL, headers=headers, json=payload, timeout=5)
        status = "success" if resp.status_code == 200 else "failed"
        if resp.status_code != 200:
            print(f"[LINE ERROR] HTTP {resp.status_code}: {resp.text[:200]}")
            if reserved:
                _line_release()
        save_notification_to_db(incident_id, attack_type, recipient, message, status)
        return "sent" if status == "success" else "error"
    except Exception as e:
        print(f"[LINE ERROR] {type(e).__name__}: {e}")
        if reserved:
            _line_release()
        save_notification_to_db(incident_id, attack_type, recipient, message, "failed")
        return "error"


# ---------------------------------------------------------------------------
# 5.1 Email Notification (SMTP)
# ---------------------------------------------------------------------------
# ตั้งค่าผ่าน Environment Variable เท่านั้น (ห้ามเขียนรหัสผ่านลงในโค้ด)
#   SMTP_HOST (ค่าเริ่มต้น smtp.gmail.com), SMTP_PORT (587), SMTP_USE_SSL (0 = STARTTLS, 1 = SSL/465)
#   SMTP_USER, SMTP_PASSWORD, EMAIL_FROM (ไม่ระบุ = ใช้ SMTP_USER)
#   EMAIL_TO (ผู้รับ คั่นหลายคนด้วยคอมมา), EMAIL_COOLDOWN_SEC (ค่าเริ่มต้น 60 วินาทีต่อประเภทการโจมตี)

SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USE_SSL = os.environ.get("SMTP_USE_SSL", "0").strip().lower() in {"1", "true", "yes"}
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", "") or SMTP_USER
EMAIL_TO = [a.strip() for a in os.environ.get("EMAIL_TO", "").split(",") if a.strip()]
EMAIL_COOLDOWN_SEC = int(os.environ.get("EMAIL_COOLDOWN_SEC", "60"))
EMAIL_ENABLED = bool(SMTP_USER and SMTP_PASSWORD and EMAIL_FROM and EMAIL_TO)

# ส่งอีเมลใน Thread แยก เพื่อไม่ให้ SMTP (ช้ากว่า LINE มาก) ไปเพิ่มเวลา End-to-End ของการตรวจจับ
_email_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")
_email_last_sent = {}
_email_suppressed = 0
_email_lock = threading.Lock()


def _smtp_send(subject: str, body: str, recipients: list):
    """ส่งอีเมลข้อความธรรมดาผ่าน SMTP (blocking) ถ้าล้มเหลวจะ raise exception"""
    msg = EmailMessage()
    msg["Subject"] = " ".join(subject.split())   # กัน header injection (ตัดขึ้นบรรทัดใหม่)
    msg["From"] = EMAIL_FROM
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    context = ssl.create_default_context()
    if SMTP_USE_SSL:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10, context=context) as server:
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls(context=context)
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)


def deliver_email_alert(subject: str, body: str, incident_id=None, attack_type=""):
    """ส่งอีเมลแบบ blocking แล้วบันทึกผลลง notifications (ใช้กับ Resend และ Thread เบื้องหลัง)"""
    recipient = ", ".join(EMAIL_TO) if EMAIL_TO else "(ยังไม่ได้ตั้งค่าผู้รับ)"
    if not EMAIL_ENABLED:
        save_notification_to_db(incident_id, attack_type, recipient, body, "failed", channel="Email")
        return False
    try:
        _smtp_send(subject, body, EMAIL_TO)
        save_notification_to_db(incident_id, attack_type, recipient, body, "success", channel="Email")
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {type(e).__name__}: {e}")
        save_notification_to_db(incident_id, attack_type, recipient, body, "failed", channel="Email")
        return False


def queue_email_alert(subject: str, body: str, incident_id=None, attack_type=""):
    """ส่งอีเมลเบื้องหลัง พร้อม Cooldown ต่อประเภทการโจมตี เพื่อไม่ให้ท่วมกล่องจดหมาย/ถูก SMTP จำกัดโควตา"""
    global _email_suppressed
    if not EMAIL_ENABLED:
        return False
    key = attack_type or "_"
    now = time.monotonic()
    with _email_lock:
        last = _email_last_sent.get(key)
        if last is not None and (now - last) < EMAIL_COOLDOWN_SEC:
            _email_suppressed += 1
            return False
        _email_last_sent[key] = now
    _email_executor.submit(deliver_email_alert, subject, body, incident_id, attack_type)
    return True


# ---------------------------------------------------------------------------
# 5.1.1 ข้อความสรุปยอด (Alert Digest) — ส่งในเธรดเบื้องหลัง ไม่เพิ่มเวลาตอบสนองของการตรวจจับ
# ---------------------------------------------------------------------------
# เหตุการณ์ระดับ High (รวม Unknown Anomaly ที่คะแนนถึงระดับ High)
#   ALERT_DIGEST_SEC   : รวบรวมแล้วส่งอีเมลสรุป 1 ฉบับทุกช่วงนี้ (ค่าเริ่มต้น 60, 0 = ส่งทีละเหตุการณ์แบบเดิมพร้อม cooldown)
#   LINE_REPEAT_SEC    : LINE ตรวจทุก ALERT_DIGEST_SEC เช่นกัน แต่ส่งเมื่อมีประเภทการโจมตีที่ยังไม่เคยแจ้งทาง LINE
#                        หรือแจ้งครั้งล่าสุดนานเกินช่วงนี้แล้วเท่านั้น (ค่าเริ่มต้น 1800, 0 = ส่งทุกช่วงสรุปยอด)
#                        เหตุการณ์ระหว่างนั้นสะสมไว้แล้วรวมในข้อความ LINE ถัดไป และยังนับเพดาน LINE_MAX_PER_DAY
# Unknown Anomaly ระดับ Medium
#   UNKNOWN_DIGEST_SEC : ส่งอีเมลสรุปแยก 1 ฉบับหลังพบเหตุการณ์แรกครบช่วงนี้ ไม่ส่ง LINE (ค่าเริ่มต้น 900, 0 = ไม่แจ้งเตือน)
# Known Attack ระดับ Medium: บันทึกเหตุการณ์อย่างเดียว ไม่แจ้งเตือน
# ถ้าไม่มีเหตุการณ์จะไม่ส่งอะไร และเหตุการณ์ที่ค้างในบัฟเฟอร์ตอนปิดเซิร์ฟเวอร์จะไม่ถูกส่ง (ตัวนับและบัฟเฟอร์อยู่ในหน่วยความจำ)

ALERT_DIGEST_SEC = max(0, int(os.environ.get("ALERT_DIGEST_SEC", "60")))
LINE_REPEAT_SEC = max(0, int(os.environ.get("LINE_REPEAT_SEC", "1800")))
UNKNOWN_DIGEST_SEC = max(0, int(os.environ.get("UNKNOWN_DIGEST_SEC", "900")))
LINE_DIGEST_RETRIES = 3       # ส่ง LINE สรุปยอดไม่สำเร็จติดกันครบจำนวนนี้แล้วหยุดลองเอง (กดส่งซ้ำได้ที่ประวัติแจ้งเตือน)
DIGEST_LIST_MAX = 20          # จำนวนเหตุการณ์ล่าสุดที่แสดงรายตัวในอีเมล
DIGEST_TYPES_MAX = 8          # จำนวนประเภทการโจมตีที่แสดงในข้อความ
_digest_lock = threading.Lock()
_digest_sent = 0
_digest_thread = None


def _digest_empty():
    return {"count": 0, "types": Counter(), "src": Counter(), "events": deque(maxlen=DIGEST_LIST_MAX),
            "first_ts": None, "last_ts": None, "first_id": None, "last_id": None}


_digest = _digest_empty()            # High รอสรุปยอดรอบถัดไป
_line_pending = _digest_empty()      # High ที่ยังไม่ได้แจ้งทาง LINE (ใช้ในเธรดสรุปยอดเท่านั้น)
_line_reported = {}                  # ประเภทการโจมตี -> เวลาที่แจ้งทาง LINE ครั้งล่าสุด (monotonic)
_line_errors = 0
_unknown = _digest_empty()           # Unknown Anomaly ระดับ Medium รออีเมลสรุปแยก
_unknown_since = None                # เวลา (monotonic) ของเหตุการณ์แรกในบัฟเฟอร์ _unknown


def _digest_put(d, timestamp, attack_type, src_ip, dst_ip, risk_score, incident_id):
    d["count"] += 1
    d["types"][attack_type] += 1
    d["src"][src_ip] += 1
    d["events"].append((timestamp, attack_type, src_ip, dst_ip, risk_score, incident_id))
    if d["first_ts"] is None:
        d["first_ts"], d["first_id"] = timestamp, incident_id
    d["last_ts"], d["last_id"] = timestamp, incident_id


def _digest_merge(d, new):
    """รวม new (เหตุการณ์ใหม่กว่า) เข้ากับ d"""
    d["count"] += new["count"]
    d["types"].update(new["types"])
    d["src"].update(new["src"])
    d["events"].extend(new["events"])
    if d["first_ts"] is None:
        d["first_ts"], d["first_id"] = new["first_ts"], new["first_id"]
    d["last_ts"], d["last_id"] = new["last_ts"], new["last_id"]


def digest_add(*event):
    """เพิ่มเหตุการณ์ High ลงบัฟเฟอร์สรุปยอด (เรียกในคำขอตรวจจับ ใช้เวลาน้อยมาก ไม่เรียกเครือข่าย)
    event = (timestamp, attack_type, src_ip, dst_ip, risk_score, incident_id)"""
    with _digest_lock:
        _digest_put(_digest, *event)


def unknown_add(*event):
    """เพิ่ม Unknown Anomaly ระดับ Medium ลงบัฟเฟอร์อีเมลสรุปแยก (พารามิเตอร์เหมือน digest_add)"""
    global _unknown_since
    with _digest_lock:
        if _unknown_since is None:
            _unknown_since = time.monotonic()
        _digest_put(_unknown, *event)


def digest_pending():
    with _digest_lock:
        return _digest["count"]


def unknown_pending():
    with _digest_lock:
        return _unknown["count"]


def _digest_summary(d, title):
    """ส่วนหัวของข้อความสรุป ใช้ร่วมกันทั้ง LINE และอีเมล"""
    id_range = f"#{d['first_id']}" if d["first_id"] == d["last_id"] else f"#{d['first_id']}–#{d['last_id']}"
    types = d["types"].most_common()
    type_lines = [f"- {t}: {c}" for t, c in types[:DIGEST_TYPES_MAX]]
    if len(types) > DIGEST_TYPES_MAX:
        type_lines.append(f"- อื่น ๆ: {sum(c for _, c in types[DIGEST_TYPES_MAX:])}")
    top_src = ", ".join(f"{ip} ({c})" for ip, c in d["src"].most_common(3))
    return (f"ช่วงเวลา: {d['first_ts']} ถึง {d['last_ts']}\n"
            f"{title}: {d['count']} เหตุการณ์ (IP ต้นทางไม่ซ้ำ {len(d['src'])} IP)\n"
            "ประเภท:\n" + "\n".join(type_lines) + "\n"
            f"IP ต้นทางสูงสุด: {top_src}\n"
            f"รหัสเหตุการณ์: {id_range}\n")


def _digest_events(d):
    """รายการเหตุการณ์ล่าสุดสำหรับอีเมล"""
    shown = list(d["events"])
    rows = "\n".join(f"{ts}  {t}  {s} -> {dst}  คะแนน {sc}  #{iid}" for ts, t, s, dst, sc, iid in shown)
    rest = d["count"] - len(shown)
    more = f"\nและอีก {rest} เหตุการณ์ (ดูทั้งหมดที่หน้าบันทึกเหตุการณ์)" if rest > 0 else ""
    return f"\nเหตุการณ์ล่าสุด (สูงสุด {DIGEST_LIST_MAX} รายการ):\n" + rows + more


def _digest_flush():
    """ส่งอีเมลสรุปของเหตุการณ์ High ที่สะสมไว้ แล้วส่ง LINE ถ้าถึงเงื่อนไข คืน True ถ้ามีเหตุการณ์ High ใหม่ในรอบนี้"""
    global _digest, _digest_sent
    with _digest_lock:
        d = _digest
        _digest = _digest_empty()
    if d["count"]:
        _digest_merge(_line_pending, d)
        if EMAIL_ENABLED:
            body = "[NIDS Alert] สรุปยอดภัยคุกคามระดับสูง\n" + _digest_summary(d, "ภัยระดับ High") + _digest_events(d)
            # incident_id ของรายการสรุปยอด = เหตุการณ์ล่าสุดในช่วงนั้น (รหัสทั้งช่วงอยู่ในข้อความ)
            _email_executor.submit(deliver_email_alert, f"[NIDS Alert] สรุปยอด {d['count']} เหตุการณ์ระดับ High",
                                   body, d["last_id"], f"สรุปยอด {d['count']} เหตุการณ์")
        _digest_sent += 1
    _line_flush()
    return d["count"] > 0


def _line_due(now):
    """มีประเภทการโจมตีรอแจ้งที่ยังไม่เคยแจ้งทาง LINE หรือแจ้งครั้งล่าสุดครบ LINE_REPEAT_SEC แล้ว"""
    return any(t not in _line_reported or now - _line_reported[t] >= LINE_REPEAT_SEC for t in _line_pending["types"])


def _line_flush():
    """ส่ง LINE สรุปของเหตุการณ์ High ที่ยังไม่ได้แจ้ง เมื่อ _line_due ข้อความเดียวรวมทุกประเภทที่รออยู่"""
    global _line_pending, _line_errors
    now = time.monotonic()
    if not _line_due(now):
        return False
    d = _line_pending
    msg = "[NIDS สรุปยอดแจ้งเตือน]\n" + _digest_summary(d, "ภัยระดับ High") + "ดูรายละเอียดที่หน้าบันทึกเหตุการณ์"
    result = _send_line(msg[:5000], incident_id=d["last_id"], attack_type=f"สรุปยอด {d['count']} เหตุการณ์", digest=True)
    if result == "error":
        _line_errors += 1
        if _line_errors < LINE_DIGEST_RETRIES:
            return False                       # เก็บไว้ลองใหม่ในรอบถัดไป
    # ครบเพดาน / ไม่ได้ตั้งค่า LINE / ล้มเหลวครบจำนวนครั้ง: อยู่ในประวัติแจ้งเตือนแล้ว จึงเริ่มนับช่วงใหม่เหมือนส่งสำเร็จ
    _line_errors = 0
    for attack_type in d["types"]:
        _line_reported[attack_type] = now
    _line_pending = _digest_empty()
    return result == "sent"


def _unknown_flush():
    """ส่งอีเมลสรุป Unknown Anomaly ระดับ Medium เมื่อครบ UNKNOWN_DIGEST_SEC นับจากเหตุการณ์แรกในบัฟเฟอร์"""
    global _unknown, _unknown_since
    with _digest_lock:
        if _unknown_since is None or time.monotonic() - _unknown_since < UNKNOWN_DIGEST_SEC:
            return False
        d = _unknown
        _unknown, _unknown_since = _digest_empty(), None
    if not EMAIL_ENABLED:
        return False
    body = ("[NIDS] พบพฤติกรรมน่าสงสัย ควรตรวจสอบ\n" + _digest_summary(d, "ความผิดปกติระดับ Medium") +
            "Isolation Forest พบว่าทราฟฟิกต่างจากปกติแต่ไม่ตรงกับการโจมตีที่รู้จัก อาจเป็นการโจมตีใหม่หรือการเตือนผิด\n" +
            _digest_events(d))
    _email_executor.submit(deliver_email_alert, f"[NIDS] พบพฤติกรรมน่าสงสัย ควรตรวจสอบ ({d['count']} เหตุการณ์)",
                           body, d["last_id"], f"พฤติกรรมน่าสงสัย {d['count']} เหตุการณ์")
    return True


def _digest_loop():
    nxt = time.monotonic() + ALERT_DIGEST_SEC
    while True:
        time.sleep(1.0 if ALERT_DIGEST_SEC == 0 else max(0.2, min(1.0, nxt - time.monotonic())))
        try:
            _unknown_flush()
            now = time.monotonic()
            if ALERT_DIGEST_SEC > 0 and now >= nxt:
                nxt = max(nxt + ALERT_DIGEST_SEC, now + 1)
                _digest_flush()
        except Exception as e:
            print(f"[DIGEST ERROR] {type(e).__name__}: {e}")


def start_digest_thread():
    global _digest_thread
    if (ALERT_DIGEST_SEC > 0 or UNKNOWN_DIGEST_SEC > 0) and _digest_thread is None:
        _digest_thread = threading.Thread(target=_digest_loop, name="alert-digest", daemon=True)
        _digest_thread.start()


start_digest_thread()


# ---------------------------------------------------------------------------
# 5.2 Email Verification (ยืนยันอีเมลของบัญชีผู้ดูแลที่สมัครใหม่)
# ---------------------------------------------------------------------------
# APP_BASE_URL (ไม่บังคับ): ที่อยู่ที่ผู้รับเปิดลิงก์ได้จริง เช่น http://192.168.1.10:5000
# ถ้าไม่ตั้ง จะใช้ที่อยู่ที่แอดมินใช้เปิดเว็บ (127.0.0.1 จะเปิดได้เฉพาะบนเครื่องเดียวกับเซิร์ฟเวอร์)

APP_BASE_URL = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
SMTP_READY = bool(SMTP_USER and SMTP_PASSWORD and EMAIL_FROM)   # ส่งอีเมลยืนยันได้ (ไม่ต้องมี EMAIL_TO)
VERIFY_TOKEN_TTL_SEC = 24 * 3600
VERIFY_RESEND_COOLDOWN_SEC = 60
_EMAIL_RE = re.compile(r"^[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"']+$")   # ไม่รับ , ; < > ' " (กันที่อยู่ปลอมแฝงผู้รับเพิ่ม)
_verify_last_sent = {}
_verify_lock = threading.Lock()


def _new_verify_token():
    """คืน (โทเคน, แฮช SHA-256, เวลาหมดอายุ) ในฐานข้อมูลเก็บเฉพาะแฮช ไม่เก็บโทเคนจริง"""
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode("utf-8")).hexdigest(), int(time.time()) + VERIFY_TOKEN_TTL_SEC


def _base_url():
    return APP_BASE_URL or request.url_root.rstrip("/")


def send_verification_email(to_email: str, username: str, link: str) -> bool:
    body = (
        f"เรียนคุณ {username}\n\n"
        "บัญชีผู้ดูแลระบบ Hybrid NIDS ถูกสร้างด้วยอีเมลนี้ "
        "กรุณายืนยันอีเมลโดยเปิดลิงก์ด้านล่าง (ลิงก์ใช้ได้ภายใน 24 ชั่วโมง และใช้ได้ครั้งเดียว)\n\n"
        f"{link}\n\n"
        "หากไม่ได้คาดหวังอีเมลนี้ ให้เพิกเฉยได้ บัญชีจะยังไม่สามารถเข้าสู่ระบบได้"
    )
    try:
        _smtp_send("[NIDS] ยืนยันอีเมลสำหรับบัญชีผู้ดูแลระบบ", body, [to_email])
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] ส่งอีเมลยืนยันไม่สำเร็จ: {type(e).__name__}: {e}")
        return False


def resend_verification_in_background(admin_row, base_url: str) -> bool:
    """ออกโทเคนใหม่ (ทับของเดิม) แล้วส่งลิงก์เบื้องหลัง มี Cooldown ต่อบัญชี"""
    if not SMTP_READY:
        return False
    admin_id = admin_row["admin_id"]
    now = time.monotonic()
    with _verify_lock:
        last = _verify_last_sent.get(admin_id)
        if last is not None and (now - last) < VERIFY_RESEND_COOLDOWN_SEC:
            return False
        _verify_last_sent[admin_id] = now
    token, token_hash, expires = _new_verify_token()
    conn = get_db_conn()
    conn.execute(
        "UPDATE admins SET verify_token_hash = ?, verify_token_expires = ? WHERE admin_id = ? AND email_verified = 0",
        (token_hash, expires, admin_id),
    )
    conn.commit()
    conn.close()
    _email_executor.submit(send_verification_email, admin_row["email"], admin_row["username"], f"{base_url}/verify-email/{token}")
    return True


def _verify_page(ok: bool, message: str):
    html = render_template_string(
        "<!doctype html><html lang=\"th\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>ยืนยันอีเมล - Hybrid NIDS</title><style>"
        "body{font-family:system-ui,sans-serif;background:#f6f3fa;display:flex;min-height:100vh;"
        "align-items:center;justify-content:center;margin:0}"
        ".card{background:#fff;padding:40px;border-radius:16px;max-width:420px;text-align:center;"
        "box-shadow:0 4px 24px rgba(0,0,0,.08)}"
        "h1{font-size:1.3rem;color:{{ color }}}"
        "a{display:inline-block;margin-top:20px;padding:12px 28px;background:#6a0dad;color:#fff;"
        "border-radius:10px;text-decoration:none}"
        "</style></head><body><div class=\"card\"><h1>{{ message }}</h1>"
        "<a href=\"{{ url_for('login') }}\">ไปหน้าเข้าสู่ระบบ</a></div></body></html>",
        message=message, color="#1b7f3b" if ok else "#c8102e",
    )
    return html, (200 if ok else 400)


# ---------------------------------------------------------------------------
# 5.3 Password Reset (ลืมรหัสผ่าน: ส่งลิงก์ตั้งรหัสผ่านใหม่ทางอีเมล)
# ---------------------------------------------------------------------------
# ลิงก์ใช้ได้ 30 นาที ครั้งเดียว เก็บเฉพาะแฮชของโทเคน และตอบผู้ขอเหมือนกันทุกกรณี (ไม่เปิดเผยว่ามีอีเมลนี้ในระบบหรือไม่)

RESET_TOKEN_TTL_SEC = 30 * 60
RESET_RESEND_COOLDOWN_SEC = 60
_reset_last_sent = {}


def _new_reset_token():
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode("utf-8")).hexdigest(), int(time.time()) + RESET_TOKEN_TTL_SEC


def _safe_base_url():
    """ที่อยู่สำหรับสร้างลิงก์รีเซ็ต: ใช้ APP_BASE_URL หรือ localhost เท่านั้น
    (ไม่เชื่อค่า Host จากคำขอที่ไม่ได้ล็อกอิน เพื่อกันการปลอม Host แล้วหลอกให้ลิงก์ชี้ไปเว็บอื่น)"""
    if APP_BASE_URL:
        return APP_BASE_URL
    if request.host.split(":")[0] in {"127.0.0.1", "localhost"}:
        return request.url_root.rstrip("/")
    return None


def send_reset_email(to_email: str, username: str, link: str) -> bool:
    body = (
        f"เรียนคุณ {username}\n\n"
        "มีการขอตั้งรหัสผ่านใหม่สำหรับบัญชีผู้ดูแลระบบ Hybrid NIDS "
        "เปิดลิงก์ด้านล่างเพื่อกำหนดรหัสผ่านใหม่ (ใช้ได้ภายใน 30 นาที และใช้ได้ครั้งเดียว)\n\n"
        f"{link}\n\n"
        "หากคุณไม่ได้เป็นผู้ขอ ให้เพิกเฉยต่ออีเมลนี้ รหัสผ่านเดิมจะยังใช้งานได้ตามปกติ"
    )
    try:
        _smtp_send("[NIDS] ตั้งรหัสผ่านใหม่", body, [to_email])
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] ส่งอีเมลรีเซ็ตรหัสผ่านไม่สำเร็จ: {type(e).__name__}: {e}")
        return False


def start_password_reset(email: str) -> bool:
    """ออกลิงก์รีเซ็ตและส่งเบื้องหลัง คืน True เมื่อเข้าคิวส่งแล้ว (ผู้เรียกไม่ควรเปิดเผยผลนี้ให้ผู้ขอทราบ)"""
    if not SMTP_READY:
        print("[RESET] ไม่ได้ส่งลิงก์: ยังไม่ได้ตั้งค่า SMTP_USER/SMTP_PASSWORD")
        return False
    conn = get_db_conn()
    row = conn.execute("SELECT admin_id, username, email_verified FROM admins WHERE email = ?", (email,)).fetchone()
    if row is None or row["email_verified"] == 0:
        conn.close()
        return False
    base = _safe_base_url()
    if base is None:
        conn.close()
        print("[RESET] ไม่ได้ส่งลิงก์: คำขอมาจากที่อยู่ที่ไม่ใช่ localhost ให้ตั้ง APP_BASE_URL ใน .env")
        return False
    now = time.monotonic()
    with _verify_lock:
        last = _reset_last_sent.get(row["admin_id"])
        if last is not None and (now - last) < RESET_RESEND_COOLDOWN_SEC:
            conn.close()
            return False
        _reset_last_sent[row["admin_id"]] = now
    token, token_hash, expires = _new_reset_token()
    conn.execute("UPDATE admins SET reset_token_hash = ?, reset_token_expires = ? WHERE admin_id = ?",
                 (token_hash, expires, row["admin_id"]))
    conn.commit()
    conn.close()
    _email_executor.submit(send_reset_email, email, row["username"], f"{base}/reset-password/{token}")
    return True


def _find_reset_row(cursor, token: str):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cursor.execute("SELECT admin_id, reset_token_expires FROM admins WHERE reset_token_hash = ?", (token_hash,))
    row = cursor.fetchone()
    if row is None or (row["reset_token_expires"] or 0) < time.time():
        return None
    return row


# ---------------------------------------------------------------------------
# 5.4 เปลี่ยนอีเมลจากหน้าโปรไฟล์ (ต้องยืนยันผ่านลิงก์ที่ส่งไปอีเมลใหม่ก่อนจึงมีผล)
# ---------------------------------------------------------------------------
# อีเมลเดิมใช้งานได้จนกว่าจะยืนยัน ลิงก์ใช้ได้ 60 นาที ครั้งเดียว เก็บเฉพาะแฮชของโทเคน
# และแจ้งเตือนไปอีเมลเดิมด้วย (ถ้าเป็นอีเมลที่ส่งถึงได้) เพื่อให้เจ้าของบัญชีรู้ตัวหากไม่ได้เป็นผู้ขอ

EMAIL_CHANGE_TTL_SEC = 60 * 60
EMAIL_CHANGE_COOLDOWN_SEC = 60
_email_change_last_sent = {}


def _new_email_change_token():
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode("utf-8")).hexdigest(), int(time.time()) + EMAIL_CHANGE_TTL_SEC


def _mask_email(addr: str) -> str:
    local, _, domain = addr.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def send_email_change_email(to_email: str, username: str, link: str) -> bool:
    body = (
        f"เรียนคุณ {username}\n\n"
        "มีคำขอเปลี่ยนอีเมลของบัญชีผู้ดูแลระบบ Hybrid NIDS มาเป็นอีเมลนี้ "
        "กรุณายืนยันโดยเปิดลิงก์ด้านล่าง (ใช้ได้ภายใน 60 นาที และใช้ได้ครั้งเดียว)\n\n"
        f"{link}\n\n"
        "หากไม่ได้เป็นผู้ขอ ให้เพิกเฉยต่ออีเมลนี้ อีเมลของบัญชีจะไม่ถูกเปลี่ยน"
    )
    try:
        _smtp_send("[NIDS] ยืนยันอีเมลใหม่ของบัญชีผู้ดูแลระบบ", body, [to_email])
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] ส่งอีเมลยืนยันการเปลี่ยนอีเมลไม่สำเร็จ: {type(e).__name__}: {e}")
        return False


def send_email_change_notice(old_email: str, username: str, new_email: str) -> bool:
    """แจ้งอีเมลเดิมว่ามีคำขอเปลี่ยนอีเมล (ส่งแบบพยายามส่ง ไม่กระทบผลของคำขอ)"""
    body = (
        f"เรียนคุณ {username}\n\n"
        f"มีคำขอเปลี่ยนอีเมลของบัญชีผู้ดูแลระบบ Hybrid NIDS เป็น {_mask_email(new_email)} "
        "(จะมีผลก็ต่อเมื่อมีการยืนยันที่อีเมลใหม่)\n\n"
        "หากไม่ใช่คุณ ให้เปลี่ยนรหัสผ่านของบัญชีทันที และแจ้งผู้ดูแลระบบ"
    )
    try:
        _smtp_send("[NIDS] มีคำขอเปลี่ยนอีเมลของบัญชี", body, [old_email])
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] ส่งการแจ้งเตือนไปอีเมลเดิมไม่สำเร็จ: {type(e).__name__}: {e}")
        return False


# ---------------------------------------------------------------------------
# 6. Web Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return redirect(url_for("dashboard") if session.get("admin_id") else url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", active_page="dashboard")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin_id"):
        return redirect(url_for("dashboard"))
    if request.method == "GET":
        return render_template("login.html")
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not email or not password:
        return jsonify({"success": False, "error": "กรุณากรอกอีเมลและรหัสผ่าน"}), 400
    ip = request.remote_addr or "?"
    wait = _login_retry_after(ip, email)
    if wait:
        resp = jsonify({"success": False, "error": f"ล็อกอินผิดหลายครั้งเกินไป กรุณารอประมาณ {-(-wait // 60)} นาทีแล้วลองใหม่"})
        resp.status_code = 429
        resp.headers["Retry-After"] = str(wait)
        return resp
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM admins WHERE email = ?", (email,))
    admin = cursor.fetchone()
    conn.close()
    if admin is None:
        check_password_hash(_DUMMY_PASSWORD_HASH, password)   # ใช้เวลาใกล้เคียงกรณีมีอีเมล
        _login_record_failure(ip, email)
        return jsonify({"success": False, "error": "อีเมลหรือรหัสผ่านไม่ถูกต้อง"}), 401
    if not check_password_hash(admin["password_hash"], password):
        _login_record_failure(ip, email)
        return jsonify({"success": False, "error": "อีเมลหรือรหัสผ่านไม่ถูกต้อง"}), 401
    _login_clear(ip, email)
    if admin["email_verified"] == 0:
        # ใช้ที่อยู่ที่เชื่อถือได้ (APP_BASE_URL/localhost) เท่านั้น ไม่เชื่อ Host จากคำขอที่ยังไม่ได้ล็อกอิน
        base = _safe_base_url()
        if base and resend_verification_in_background(admin, base):
            msg = "บัญชีนี้ยังไม่ได้ยืนยันอีเมล ระบบได้ส่งลิงก์ยืนยันไปที่อีเมลของบัญชีแล้ว (ตรวจโฟลเดอร์สแปมด้วย)"
        else:
            msg = "บัญชีนี้ยังไม่ได้ยืนยันอีเมล กรุณาเปิดลิงก์ยืนยันที่ส่งไปก่อนหน้านี้ (หากเพิ่งขอลิงก์ ให้รอ 1 นาทีแล้วลองใหม่)"
        return jsonify({"success": False, "error": msg}), 403
    session.clear()
    session["admin_id"] = admin["admin_id"]
    session["username"] = admin["username"]
    session["sv"] = admin["session_version"]
    session.permanent = True   # อายุตาม PERMANENT_SESSION_LIFETIME (ค่าเริ่มต้น 8 ชั่วโมง)
    return jsonify({"success": True, "redirect": url_for("dashboard")})


@app.route("/signup", methods=["GET", "POST"])
@login_required
def signup():
    if request.method == "GET":
        return render_template("signup.html")
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password") or ""
    if not all([email, username, password, confirm_password]):
        return jsonify({"success": False, "error": "กรุณากรอกข้อมูลให้ครบทุกช่อง"}), 400
    if password != confirm_password:
        return jsonify({"success": False, "error": "รหัสผ่านและการยืนยันรหัสผ่านไม่ตรงกัน"}), 400
    if len(password) < 8:
        return jsonify({"success": False, "error": "รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร"}), 400
    if not _EMAIL_RE.match(email):
        return jsonify({"success": False, "error": "รูปแบบอีเมลไม่ถูกต้อง"}), 400
    if not SMTP_READY:
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า SMTP_USER/SMTP_PASSWORD จึงส่งลิงก์ยืนยันอีเมลไม่ได้"}), 503
    password_hash = generate_password_hash(password)
    token, token_hash, expires = _new_verify_token()
    try:
        conn = get_db_conn()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO admins (username, email, password_hash, created_at,
                                email_verified, verify_token_hash, verify_token_expires)
            VALUES (?, ?, ?, ?, 0, ?, ?)
        ''', (username, email, password_hash, time.strftime('%Y-%m-%d %H:%M:%S'), token_hash, expires))
        new_admin_id = cursor.lastrowid
        conn.commit()
        conn.close()
    except sqlite3.IntegrityError:
        conn.close()   # ปิดการเชื่อมต่อ ไม่ให้ค้างล็อกฐานข้อมูลเมื่อสมัครซ้ำ
        return jsonify({"success": False, "error": "อีเมลหรือชื่อผู้ใช้งานนี้มีอยู่ในระบบแล้ว"}), 409
    if not send_verification_email(email, username, f"{_base_url()}/verify-email/{token}"):
        conn = get_db_conn()
        conn.execute("DELETE FROM admins WHERE admin_id = ?", (new_admin_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": False, "error": "ส่งอีเมลยืนยันไม่สำเร็จ จึงยกเลิกการสร้างบัญชี กรุณาตรวจสอบอีเมลและการตั้งค่า SMTP แล้วลองใหม่"}), 502
    return jsonify({
        "success": True,
        "redirect": url_for("settings"),
        "message": f"สร้างบัญชีแล้ว ส่งลิงก์ยืนยันอีเมลไปที่ {email} บัญชีจะเข้าสู่ระบบได้หลังยืนยัน",
    })


@app.route("/verify-email/<token>")
def verify_email(token):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT admin_id, verify_token_expires FROM admins WHERE verify_token_hash = ? AND email_verified = 0",
        (token_hash,),
    )
    row = cursor.fetchone()
    if row is None or (row["verify_token_expires"] or 0) < time.time():
        conn.close()
        return _verify_page(False, "ลิงก์ยืนยันไม่ถูกต้อง ถูกใช้ไปแล้ว หรือหมดอายุ (ลองเข้าสู่ระบบเพื่อขอลิงก์ใหม่)")
    cursor.execute(
        "UPDATE admins SET email_verified = 1, verify_token_hash = NULL, verify_token_expires = NULL WHERE admin_id = ?",
        (row["admin_id"],),
    )
    conn.commit()
    conn.close()
    return _verify_page(True, "ยืนยันอีเมลเรียบร้อยแล้ว ตอนนี้เข้าสู่ระบบได้")


@app.route("/verify-email-change/<token>")
def verify_email_change(token):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    conn = get_db_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT admin_id, pending_email, pending_email_expires FROM admins WHERE pending_email_token_hash = ?",
            (token_hash,),
        )
        row = cursor.fetchone()
        if row is None or not row["pending_email"] or (row["pending_email_expires"] or 0) < time.time():
            return _verify_page(False, "ลิงก์เปลี่ยนอีเมลไม่ถูกต้อง ถูกใช้ไปแล้ว หรือหมดอายุ (ขอเปลี่ยนอีเมลใหม่จากหน้าโปรไฟล์)")
        try:
            # เปลี่ยนอีเมล + ยกเลิกลิงก์ค้างอื่นๆ + เพิ่มเวอร์ชัน session (ทุก session เดิมต้องเข้าสู่ระบบใหม่)
            cursor.execute(
                "UPDATE admins SET email = ?, email_verified = 1, verify_token_hash = NULL, verify_token_expires = NULL, "
                "reset_token_hash = NULL, reset_token_expires = NULL, pending_email = NULL, "
                "pending_email_token_hash = NULL, pending_email_expires = NULL, "
                "session_version = session_version + 1 WHERE admin_id = ?",
                (row["pending_email"], row["admin_id"]),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            cursor.execute(
                "UPDATE admins SET pending_email = NULL, pending_email_token_hash = NULL, pending_email_expires = NULL "
                "WHERE admin_id = ?", (row["admin_id"],))
            conn.commit()
            return _verify_page(False, "อีเมลนี้ถูกใช้งานโดยบัญชีอื่นแล้ว จึงเปลี่ยนไม่ได้")
    finally:
        conn.close()
    return _verify_page(True, "เปลี่ยนอีเมลเรียบร้อยแล้ว กรุณาเข้าสู่ระบบใหม่ด้วยอีเมลใหม่")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        return render_template("forgot.html")
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    if not _EMAIL_RE.match(email):
        return jsonify({"success": False, "error": "รูปแบบอีเมลไม่ถูกต้อง"}), 400
    start_password_reset(email)   # ไม่เปิดเผยว่ามีอีเมลนี้ในระบบหรือไม่
    return jsonify({
        "success": True,
        "message": "หากอีเมลนี้มีบัญชีอยู่ในระบบ จะได้รับลิงก์ตั้งรหัสผ่านใหม่ภายในไม่กี่นาที (ลิงก์ใช้ได้ 30 นาที)",
    })


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    conn = get_db_conn()
    cursor = conn.cursor()
    row = _find_reset_row(cursor, token)
    if request.method == "GET":
        conn.close()
        if row is None:
            return render_template("reset_password.html", invalid=True, token=""), 400
        return render_template("reset_password.html", invalid=False, token=token)
    data = request.get_json(silent=True) or request.form
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password") or ""
    if row is None:
        conn.close()
        return jsonify({"success": False, "error": "ลิงก์ไม่ถูกต้อง ถูกใช้ไปแล้ว หรือหมดอายุ กรุณาขอลิงก์ใหม่"}), 400
    if len(password) < 8:
        conn.close()
        return jsonify({"success": False, "error": "รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร"}), 400
    if password != confirm_password:
        conn.close()
        return jsonify({"success": False, "error": "รหัสผ่านและการยืนยันรหัสผ่านไม่ตรงกัน"}), 400
    cursor.execute(
        "UPDATE admins SET password_hash = ?, reset_token_hash = NULL, reset_token_expires = NULL, "
        "session_version = session_version + 1 WHERE admin_id = ?",
        (generate_password_hash(password), row["admin_id"]),
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "redirect": url_for("login"), "message": "ตั้งรหัสผ่านใหม่เรียบร้อยแล้ว"})


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/live-monitoring")
@login_required
def live_monitoring():
    return render_template("live_monitoring.html", active_page="live")


@app.route("/incidents")
@login_required
def incidents():
    return render_template("incidents.html", active_page="logs")


@app.route("/incidents/<int:incident_id>")
@login_required
def incident_detail(incident_id):
    return render_template("incident_detail.html", incident_id=incident_id, active_page="logs")


@app.route("/notifications")
@login_required
def notifications():
    return render_template("notifications.html", active_page="noti")


@app.route("/train")
@login_required
def train_model():
    return render_template("train.html", active_page="train")


@app.route("/settings")
@login_required
def settings():
    return render_template("settings.html", active_page="settings")


@app.route("/profile")
@login_required
def profile():
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM admins WHERE admin_id = ?", (session.get("admin_id"),))
    admin = cursor.fetchone()
    conn.close()
    return render_template("profile.html", active_page="profile", admin=admin)


# ---------------------------------------------------------------------------
# 7. REST API
# ---------------------------------------------------------------------------

@app.route("/api/simulate_traffic", methods=["POST"])
@login_required
def simulate_traffic():
    global total_simulated_flows, normal_simulated_flows

    # ระบบต้องมีทั้งโมเดลและข้อมูล Replay จริง — ไม่สร้างผลปลอมแทน
    if detector is None or replay_X is None:
        return jsonify({
            "error": "ระบบตรวจจับยังไม่พร้อม: ต้องมีโมเดล (models/rf_model.pkl, if_model.pkl) และ models/test_split.pkl จาก main_train.py",
            "engine_ready": detector is not None,
            "replay_ready": replay_X is not None,
        }), 503

    e2e_start = time.perf_counter()
    total_simulated_flows += 1
    actual_label = "BENIGN"
    ml_processing_ms = 0.0
    result_processing_ms = 0.0
    database_logging_ms = 0.0
    notification_ms = 0.0

    # หมายเหตุ: ml_processing_ms รวมการสุ่มแถวจาก Test set (Replay) ซึ่งไม่มีในการใช้งานจริง
    ml_start = time.perf_counter()

    try:
        idx = random.randrange(len(replay_X))
        actual_label = str(replay_labels[idx])
        res = detector.predict_flow(dict(zip(replay_cols, replay_X[idx])))
        det_type = res.get("detection_type", "")
        if res.get("attack_type") == "BENIGN" or det_type in ["Normal Traffic", "Hybrid Pass"]:
            group_type = "Normal Traffic"
        elif "Isolation" in det_type or det_type == "Unknown Attack":
            group_type = "Unknown Attack"
        else:
            group_type = "Known Attack"
        result = {
            "attack_type": res.get("attack_type", "BENIGN"),
            "detection_type": group_type,
            "risk_level": res.get("risk_level", "Low"),
            "risk_score": res.get("risk_score", 10),
            # Known/Normal = สัดส่วนเสียงโหวต RF (ไม่ได้สอบเทียบ) | Unknown = คะแนนความผิดปกติของ IF
            "confidence": round(float(res["confidence"]), 4) if res.get("confidence") is not None else None
        }
    except Exception as e:
        # ไม่กลืนข้อผิดพลาดเป็น "ปกติ": แจ้งว่าล้มเหลว และไม่บันทึก Incident/Latency ของคำขอนี้
        print(f"[NIDS ERROR] Hybrid prediction error: {type(e).__name__}: {e}")
        return jsonify({"error": f"การตรวจจับล้มเหลว ({type(e).__name__}) ดูรายละเอียดที่ log ของเซิร์ฟเวอร์"}), 500

    ml_processing_ms = (time.perf_counter() - ml_start) * 1000

    result_start = time.perf_counter()
    if result["detection_type"] == "Normal Traffic":
        normal_simulated_flows += 1
    src_ip = f"192.168.1.{random.randint(2, 254)}"
    dst_ip = f"10.0.0.{random.randint(2, 254)}"
    curr_time = time.strftime("%Y-%m-%d %H:%M:%S")
    result_processing_ms = (time.perf_counter() - result_start) * 1000

    log_entry = {
        "timestamp": curr_time,
        "src_ip": src_ip,
        "dst_ip": dst_ip,
        "actual_label": actual_label,
        "attack_type": result["attack_type"],
        "detection_type": result["detection_type"],
        "risk_level": result["risk_level"],
        "risk_score": result["risk_score"],
        "confidence": result["confidence"],
        "processing_time_ms": round(ml_processing_ms, 2),
        "ml_processing_time_ms": round(ml_processing_ms, 2),
        "result_processing_time_ms": round(result_processing_ms, 2),
        "database_logging_time_ms": 0.0,
        "notification_time_ms": 0.0,
        "server_e2e_time_ms": 0.0,
        "admin_id": get_current_admin_id(),
        "model_id": get_latest_model_id()
    }

    database_start = time.perf_counter()
    inc_id = None
    if result["risk_level"] in ["Medium", "High"]:
        inc_id = save_incident_to_db(log_entry)
    database_logging_ms = (time.perf_counter() - database_start) * 1000
    log_entry["database_logging_time_ms"] = round(database_logging_ms, 2)

    notification_start = time.perf_counter()
    if (result["risk_level"] == "Medium" and result["detection_type"] == "Unknown Attack"
            and inc_id is not None and UNKNOWN_DIGEST_SEC > 0):
        unknown_add(curr_time, result["attack_type"], src_ip, dst_ip, result["risk_score"], inc_id)
    elif result["risk_level"] == "High" and inc_id is not None and ALERT_DIGEST_SEC > 0:
        # โหมดสรุปยอด: เก็บเข้าบัฟเฟอร์ แล้วเธรดเบื้องหลังส่งเป็นข้อความสรุป (ดูหัวข้อ 5.1.1)
        digest_add(curr_time, result["attack_type"], src_ip, dst_ip, result["risk_score"], inc_id)
    elif result["risk_level"] == "High" and inc_id is not None:
        alert_msg = f"[NIDS Alert]\nTime: {curr_time}\nType: {result['attack_type']}\nSource IP: {src_ip}\nRisk: High"
        send_line_alert(alert_msg, incident_id=inc_id, attack_type=result["attack_type"])
        email_body = (
            "[NIDS Alert] ตรวจพบภัยคุกคามระดับสูง\n"
            f"เวลา: {curr_time}\n"
            f"ประเภทการโจมตี: {result['attack_type']}\n"
            f"วิธีตรวจจับ: {result['detection_type']}\n"
            f"IP ต้นทาง: {src_ip}\n"
            f"IP ปลายทาง: {dst_ip}\n"
            f"ระดับความเสี่ยง: {result['risk_level']} (คะแนน {result['risk_score']})\n"
            f"รหัสเหตุการณ์: #{inc_id}"
        )
        queue_email_alert(
            f"[NIDS Alert] {result['attack_type']} - Risk {result['risk_level']}",
            email_body, incident_id=inc_id, attack_type=result["attack_type"]
        )
    notification_ms = (time.perf_counter() - notification_start) * 1000
    log_entry["notification_time_ms"] = round(notification_ms, 2)

    server_e2e_ms = (time.perf_counter() - e2e_start) * 1000
    log_entry["server_e2e_time_ms"] = round(server_e2e_ms, 2)

    # ✅ บันทึก Latency ลง DB ทุกครั้ง
    save_latency_to_db(
        ml_ms=round(ml_processing_ms, 2),
        result_ms=round(result_processing_ms, 2),
        db_ms=round(database_logging_ms, 2),
        noti_ms=round(notification_ms, 2),
        e2e_ms=round(server_e2e_ms, 2),
        detection_type=result["detection_type"],
        risk_level=result["risk_level"]
    )

    return jsonify(log_entry)


@app.route("/api/stats", methods=["GET"])
@login_required
def get_stats():
    conn = get_db_conn()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM latency_logs")
    total_flows = cursor.fetchone()[0] or 0

    cursor.execute("SELECT COUNT(*) FROM latency_logs WHERE detection_type = 'Known Attack'")
    known_count = cursor.fetchone()[0] or 0

    cursor.execute("SELECT COUNT(*) FROM latency_logs WHERE detection_type = 'Unknown Attack'")
    unknown_count = cursor.fetchone()[0] or 0

    cursor.execute("SELECT COUNT(*) FROM latency_logs WHERE detection_type = 'Normal Traffic'")
    normal_count = cursor.fetchone()[0] or 0

    cursor.execute("SELECT COUNT(*) FROM latency_logs WHERE risk_level = 'High'")
    high_count = cursor.fetchone()[0] or 0

    cursor.execute("SELECT COUNT(*) FROM incident_logs")
    total_incidents = cursor.fetchone()[0] or 0

    # ✅ Debug: ดูค่าจริงจาก DB
    cursor.execute("SELECT AVG(ml_processing_ms) FROM latency_logs")
    avg_ml_raw = cursor.fetchone()[0]
    avg_ml = avg_ml_raw if avg_ml_raw is not None else 0.0

    cursor.execute("SELECT AVG(result_processing_ms) FROM latency_logs")
    avg_result = cursor.fetchone()[0] or 0

    cursor.execute("SELECT AVG(database_logging_ms) FROM latency_logs")
    avg_database = cursor.fetchone()[0] or 0

    cursor.execute("SELECT AVG(notification_ms) FROM latency_logs")
    avg_notification = cursor.fetchone()[0] or 0

    cursor.execute("SELECT AVG(server_e2e_ms) FROM latency_logs")
    avg_e2e = cursor.fetchone()[0] or 0

    cursor.execute("SELECT MAX(server_e2e_ms) FROM latency_logs")
    max_e2e = cursor.fetchone()[0] or 0

    conn.close()

    return jsonify({
        "total": total_flows,
        "known": known_count,
        "unknown": unknown_count,
        "normal": normal_count,
        "high": high_count,
        "incidents_count": total_incidents,
        "avg_processing_ms": round(avg_ml, 2),
        "avg_ml_processing_ms": round(avg_ml, 2),
        "avg_result_processing_ms": round(avg_result, 2),
        "avg_database_logging_ms": round(avg_database, 2),
        "avg_notification_ms": round(avg_notification, 2),
        "avg_e2e_ms": round(avg_e2e, 2),
        "max_e2e_ms": round(max_e2e, 2),
        "processing_target_ms": 750,
        "e2e_target_ms": 1000
    })


# ---------------------------------------------------------------------------
# 8. API: Logs, Detail, Notifications, Purge, Train, Export
# ---------------------------------------------------------------------------

def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _mask_id(value):
    return f"{value[:1]}…{value[-4:]}" if len(value) > 6 else ("***" if value else "")


@app.route("/api/system/info", methods=["GET"])
@login_required
def system_info():
    """ข้อมูลจริงของระบบสำหรับแสดงบนหน้าเว็บ (ไม่มีโทเคน/รหัสผ่าน):
    วันที่ฝึกโมเดล (ตามเวลาไฟล์โมเดล), ผลบน Test set, contamination, ผล Leave-One-Attack-Out, สถานะการแจ้งเตือน"""
    import config as cfg
    info = {"db_name": os.path.basename(DB_PATH), "version": "1.0.0",
            "replay_rows": int(len(replay_X)) if replay_X is not None else 0}

    mtimes = [os.path.getmtime(os.path.join(MODEL_DIR, n)) for n in ("rf_model.pkl", "if_model.pkl")
              if os.path.exists(os.path.join(MODEL_DIR, n))]
    info["trained_at"] = datetime.fromtimestamp(max(mtimes)).isoformat(timespec="seconds") if mtimes else None

    conn = get_db_conn()
    try:
        row = conn.execute("SELECT model_name FROM models ORDER BY created_at DESC, model_id DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    info["model_tag"] = row["model_name"] if row else None

    info["metrics"] = _read_json(os.path.join(MODEL_DIR, "test_metrics.json"))
    info["extra_metrics"] = _read_json(os.path.join(MODEL_DIR, "extra_metrics.json"))   # ROC-AUC / PR-AUC จาก extra_metrics.py (ถ้ามี)
    cont = _read_json(os.path.join(MODEL_DIR, "if_contamination.json"))
    info["contamination"] = {"value": cont.get("contamination"), "fpr_budget": cont.get("fpr_budget")} if cont else None

    loao = None
    # ผลหลักของรายงาน = RF หลายคลาส (_mc) ; ถ้ายังไม่มีไฟล์ _mc ให้ใช้ไฟล์เดิม (RF สองคลาส)
    loao_path = os.path.join(MODEL_DIR, "leave_one_attack_out_results_mc.csv")
    if not os.path.exists(loao_path):
        loao_path = os.path.join(MODEL_DIR, "leave_one_attack_out_results.csv")
    if os.path.exists(loao_path):
        try:
            d = pd.read_csv(loao_path)
            loao = {"n_classes": int(len(d)),
                    "Random Forest": float(d["RF_DetectionRate"].mean()),
                    "Isolation Forest": float(d["IF_DetectionRate"].mean()),
                    "Hybrid (RF -> IF)": float(d["Hybrid_DetectionRate"].mean())}
        except Exception as e:
            print(f"[SYSTEM INFO] อ่านผล LOAO ไม่สำเร็จ: {type(e).__name__}: {e}")
    info["unknown_detection"] = loao

    info["training"] = {"top_k": cfg.TOP_K_FEATURES, "smote_target": cfg.SMOTE_TARGET_PER_CLASS,
                        "rf_trees": cfg.RF_PARAMS.get("n_estimators"), "if_fpr_budget": cfg.IF_FPR_BUDGET}
    info["notifications"] = {"line": bool(LINE_CHANNEL_ACCESS_TOKEN and LINE_USER_ID),
                             "email": EMAIL_ENABLED, "smtp_ready": SMTP_READY,
                             "line_user_masked": _mask_id(LINE_USER_ID)}
    with _line_lock:
        sent_today = _line_day["count"] if _line_day["date"] == time.strftime("%Y-%m-%d") else 0
        line_suppressed = _line_suppressed
    # โหมดสรุปยอด: ช่วงเวลาที่แสดงในหน้าตั้งค่า = ช่วงของข้อความสรุปยอด (1 ข้อความต่อช่องทางต่อช่วง)
    info["notifications"]["line_limits"] = {"cooldown_sec": ALERT_DIGEST_SEC if ALERT_DIGEST_SEC > 0 else LINE_COOLDOWN_SEC,
                                            "max_per_day": LINE_MAX_PER_DAY,
                                            "sent_today": sent_today, "suppressed": line_suppressed}
    info["notifications"]["email_limits"] = {"cooldown_sec": ALERT_DIGEST_SEC if ALERT_DIGEST_SEC > 0 else EMAIL_COOLDOWN_SEC,
                                             "suppressed": _email_suppressed}
    info["notifications"]["digest"] = {"enabled": ALERT_DIGEST_SEC > 0, "interval_sec": ALERT_DIGEST_SEC,
                                       "pending_events": digest_pending(), "digests_sent": _digest_sent,
                                       "line_repeat_sec": LINE_REPEAT_SEC}
    info["notifications"]["unknown"] = {"interval_sec": UNKNOWN_DIGEST_SEC, "pending_events": unknown_pending()}
    return jsonify(info)


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _incident_where():
    """ตัวกรองรายการเหตุการณ์ (ใช้ร่วมกันทั้งหน้าแสดงผลและการส่งออก CSV): from/to (YYYY-MM-DD), type, risk, q
    คืน (WHERE sql, params) ใช้ placeholder ทุกค่า ไม่ต่อสตริงจากข้อมูลผู้ใช้ ; ค่าไม่ถูกต้องจะ raise ValueError"""
    where, params = [], []
    d_from = (request.args.get("from") or "").strip()
    d_to = (request.args.get("to") or "").strip()
    for val in (d_from, d_to):
        if val and not _DATE_RE.match(val):
            raise ValueError("รูปแบบวันที่ต้องเป็น YYYY-MM-DD")
    if d_from:
        where.append("timestamp >= ?"); params.append(d_from + " 00:00:00")
    if d_to:
        where.append("timestamp <= ?"); params.append(d_to + " 23:59:59")
    atype = (request.args.get("type") or "").strip()
    if atype:
        where.append("attack_type = ?"); params.append(atype)
    risk = (request.args.get("risk") or "").strip()
    if risk:
        if risk not in ("High", "Medium", "Low"):
            raise ValueError("ระดับความเสี่ยงไม่ถูกต้อง")
        where.append("risk_level = ?"); params.append(risk)
    q = (request.args.get("q") or "").strip().lstrip("#")
    if q:
        like = "%" + _like_escape(q) + "%"
        where.append("(src_ip LIKE ? ESCAPE '\\' OR printf('INC-%05d', id) LIKE ? ESCAPE '\\')")
        params += [like, like]
    return (" WHERE " + " AND ".join(where)) if where else "", params


def _page_args(default_per_page):
    page = max(1, int(request.args.get("page", 1)))
    per_page = min(100, max(1, int(request.args.get("per_page", default_per_page))))
    return page, per_page


@app.route("/api/logs", methods=["GET"])
@login_required
def get_logs():
    # ไม่ระบุ page: คืน 50 รายการล่าสุดเป็น array เหมือนเดิม (ใช้กับหน้าอื่น)
    if request.args.get("page") is None:
        try:
            conn = get_db_conn()
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM incident_logs ORDER BY id DESC LIMIT 50")
            rows = cursor.fetchall()
            conn.close()
            return jsonify([dict(row) for row in rows])
        except Exception:
            return jsonify([])
    try:
        where, params = _incident_where()
        page, per_page = _page_args(20)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    conn = get_db_conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM incident_logs{where}", params).fetchone()[0]
        pages = max(1, -(-total // per_page))
        page = min(page, pages)
        rows = conn.execute(f"SELECT * FROM incident_logs{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                            params + [per_page, (page - 1) * per_page]).fetchall()
        types = [r[0] for r in conn.execute("SELECT DISTINCT attack_type FROM incident_logs ORDER BY attack_type").fetchall()]
    finally:
        conn.close()
    return jsonify({"items": [dict(r) for r in rows], "total": total, "page": page, "per_page": per_page,
                    "pages": pages, "types": types})


@app.route("/api/incidents/<int:log_id>", methods=["GET"])
@login_required
def get_incident_detail(log_id):
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM incident_logs WHERE id = ?", (log_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Incident not found"}), 404
    log_data = dict(row)
    ip = log_data["src_ip"]
    mitigations = {
        "DDoS": [
            f"คำแนะนำ: บล็อกไอพีต้นทาง {ip} บน Firewall/Router ทันที",
            "เปิดใช้งาน Rate Limiting บน WAF",
            "แจ้งประสานงาน ISP เพื่อทำ BGP Blackholing"
        ],
        "PortScan": [
            f"คำแนะนำ: ตั้งค่า Drop Traffic จาก IP {ip} ชั่วคราว 24 ชั่วโมง",
            "ซ่อนพอร์ตบริการที่ไม่จำเป็น และปิดการตอบรับ ICMP Echo Request"
        ],
        "DoS Hulk": [
            f"คำแนะนำ: จำกัดอัตราคำขอ (Rate Limiting) และบล็อกไอพีต้นทาง {ip} ชั่วคราวบน Firewall/WAF",
            "ตรวจสอบ Log เว็บเซิร์ฟเวอร์ว่ามีคำขอ HTTP GET ปริมาณมากไปยัง URL ที่ไม่ซ้ำกันผิดปกติหรือไม่",
            "เปิดใช้แคชหรือ CDN เพื่อลดภาระของเซิร์ฟเวอร์ปลายทาง"
        ],
        "DoS GoldenEye": [
            f"คำแนะนำ: จำกัดจำนวนการเชื่อมต่อพร้อมกันต่อไอพีต้นทาง {ip} และเปิด Rate Limiting บน WAF",
            "ตรวจสอบ Log ว่ามีการใช้ HTTP Keep-Alive และส่วนหัวคำขอที่ผิดปกติซ้ำๆ หรือไม่",
            "ตั้งค่า Timeout ของการเชื่อมต่อให้เหมาะสมเพื่อไม่ให้ทรัพยากรถูกกินค้าง"
        ],
        "DoS slowloris": [
            f"คำแนะนำ: ลด Timeout ของการรับส่วนหัวคำขอ HTTP และจำกัดจำนวนการเชื่อมต่อต่อไอพีต้นทาง {ip}",
            "พิจารณาวาง Reverse Proxy หรือ WAF หน้าเซิร์ฟเวอร์ที่รองรับการป้องกันการเชื่อมต่อแบบช้า",
            "ตรวจสอบจำนวนการเชื่อมต่อที่ค้างในสถานะ ESTABLISHED ว่าสูงผิดปกติหรือไม่"
        ],
        "DoS Slowhttptest": [
            f"คำแนะนำ: จำกัดจำนวนการเชื่อมต่อต่อไอพีต้นทาง {ip} และกำหนด Timeout ของการรับส่วนหัวและเนื้อหาคำขอ",
            "ตัดการเชื่อมต่อที่ส่งหรืออ่านข้อมูลช้าผิดปกติ (Slow POST / Slow Read)",
            "ตรวจสอบการใช้ทรัพยากรการเชื่อมต่อของเซิร์ฟเวอร์ปลายทาง"
        ],
        "FTP-Patator": [
            f"คำแนะนำ: บล็อกไอพีต้นทาง {ip} ชั่วคราว และตรวจสอบ Log การล็อกอินล้มเหลวของบริการ FTP",
            "เปิดใช้การล็อกบัญชีชั่วคราวเมื่อล็อกอินผิดซ้ำ (Account Lockout) หรือใช้เครื่องมืออย่าง Fail2ban",
            "ตรวจว่ามีบัญชีใดล็อกอินสำเร็จหลังพยายามหลายครั้ง หากสงสัยให้เปลี่ยนรหัสผ่านทันที",
            "พิจารณาเปลี่ยนไปใช้ SFTP/FTPS หรือปิด FTP หากไม่จำเป็น"
        ],
        "SSH-Patator": [
            f"คำแนะนำ: บล็อกไอพีต้นทาง {ip} ชั่วคราว และตรวจสอบ Log การล็อกอินล้มเหลวของบริการ SSH",
            "ปิดการล็อกอินด้วยรหัสผ่านและใช้ SSH Key แทน ปิดการล็อกอินด้วยบัญชี root โดยตรง",
            "จำกัดไอพีที่เข้าถึงพอร์ต SSH และเปิด Fail2ban หรือ Account Lockout",
            "ตรวจว่ามีบัญชีใดล็อกอินสำเร็จหลังพยายามหลายครั้ง หากสงสัยให้เปลี่ยนรหัสผ่านทันที"
        ],
        "Web Attack - Brute Force": [
            f"คำแนะนำ: จำกัดจำนวนครั้งที่ล็อกอินผิด และบล็อกไอพีต้นทาง {ip} ชั่วคราว",
            "เพิ่ม CAPTCHA หรือการยืนยันตัวตนหลายขั้นตอน (MFA) ในหน้าล็อกอิน",
            "ตรวจ Log การล็อกอินล้มเหลวและสำเร็จของบัญชีที่ถูกโจมตี"
        ],
        "Web Attack - XSS": [
            f"คำแนะนำ: เฝ้าระวังคำขอจากไอพี {ip} และตรวจสอบพารามิเตอร์ที่มีสคริปต์แฝง",
            "ตรวจสอบอินพุตฝั่งเซิร์ฟเวอร์ และเข้ารหัสผลลัพธ์ก่อนแสดงผล (Output Encoding)",
            "เปิดใช้ Content-Security-Policy (CSP) และกฎป้องกัน XSS บน WAF"
        ],
        "Web Attack - Sql Injection": [
            f"คำแนะนำ: บล็อกไอพีต้นทาง {ip} ชั่วคราว และตรวจสอบคำขอที่มีคำสั่ง SQL แฝง",
            "ใช้ Prepared Statement / Parameterized Query แทนการต่อสตริง SQL",
            "ตรวจ Log ของฐานข้อมูลว่ามีคำสั่งผิดปกติหรือข้อมูลรั่วไหลหรือไม่ และจำกัดสิทธิ์บัญชีฐานข้อมูลให้น้อยที่สุด",
            "เปิดกฎป้องกัน SQL Injection บน WAF"
        ],
        "Bot": [
            f"คำแนะนำ: แยก (Isolate) เครื่องที่เกี่ยวข้องกับไอพี {ip} ออกจากเครือข่ายเพื่อตรวจสอบมัลแวร์/Botnet",
            "ตรวจสอบการเชื่อมต่อขาออกไปยังปลายทางที่น่าสงสัย (เช่น เซิร์ฟเวอร์ควบคุม C2) ที่ Firewall/DNS",
            "สแกนมัลแวร์ที่เครื่องต้นทางและเปลี่ยนรหัสผ่านที่เกี่ยวข้อง"
        ],
        "Infiltration": [
            f"คำแนะนำ: แยกเครื่องที่เกี่ยวข้องกับไอพี {ip} ออกจากเครือข่ายเพื่อตรวจสอบเชิงลึก (Incident Response)",
            "ตรวจสอบไฟล์ที่ถูกดาวน์โหลดหรือรันบนเครื่อง และการเชื่อมต่อภายในที่ผิดปกติ (Lateral Movement)",
            "หากยืนยันว่าถูกบุกรุก ให้เปลี่ยนรหัสผ่านและกู้คืนจากข้อมูลสำรองที่ปลอดภัย"
        ],
        "Heartbleed": [
            f"คำแนะนำ: ตรวจสอบเวอร์ชัน OpenSSL ของเซิร์ฟเวอร์ปลายทางและอัปเดตให้พ้นช่องโหว่ CVE-2014-0160 ทันที (ไอพีต้นทาง {ip})",
            "ออกใบรับรอง (Certificate) และกุญแจส่วนตัวใหม่ และเพิกถอนของเดิม",
            "เปลี่ยนรหัสผ่านและยกเลิก Session ที่อาจรั่วไหลจากหน่วยความจำของเซิร์ฟเวอร์"
        ]
    }
    default_mitigation = [
        f"คำแนะนำ: เฝ้าระวังและกักกัน (Isolate) การเชื่อมต่อจาก IP {log_data['src_ip']} เพื่อตรวจสอบเพิ่มเติม",
        "ทำการวิเคราะห์ Traffic Payload ลึกขึ้นผ่าน Wireshark"
    ]
    log_data["recommendations"] = mitigations.get(log_data["attack_type"], default_mitigation)
    return jsonify(log_data)


@app.route("/api/notifications", methods=["GET"])
@login_required
def get_notifications():
    # ?channel=line|email แยกรายการตามช่องทาง (ไม่ระบุ = ทุกช่องทาง)
    # ?page=&per_page= แบ่งหน้าที่เซิร์ฟเวอร์ (คืน object พร้อมจำนวนทั้งหมด) ; ไม่ระบุ page = 40 รายการล่าสุดเป็น array เหมือนเดิม
    channel = {"line": "LINE", "email": "Email"}.get((request.args.get("channel") or "").strip().lower())
    where, params = (" WHERE channel = ?", [channel]) if channel else ("", [])
    conn = get_db_conn()
    try:
        if request.args.get("page") is None:
            rows = conn.execute(f"SELECT * FROM notifications{where} ORDER BY id DESC LIMIT 40", params).fetchall()
            return jsonify([dict(row) for row in rows])
        try:
            page, per_page = _page_args(20)
        except ValueError:
            return jsonify({"error": "page/per_page ต้องเป็นตัวเลข"}), 400
        total = conn.execute(f"SELECT COUNT(*) FROM notifications{where}", params).fetchone()[0]
        pages = max(1, -(-total // per_page))
        page = min(page, pages)
        rows = conn.execute(f"SELECT * FROM notifications{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                            params + [per_page, (page - 1) * per_page]).fetchall()
    finally:
        conn.close()
    return jsonify({"items": [dict(r) for r in rows], "total": total, "page": page, "per_page": per_page, "pages": pages})


@app.route("/api/notifications/resend/<int:noti_id>", methods=["POST"])
@login_required
def resend_notification(noti_id):
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM notifications WHERE id = ?", (noti_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return jsonify({"success": False, "error": "Noti not found"}), 404
    noti = dict(row)
    if noti.get("channel") == "Email":
        subject = f"[NIDS Alert] {noti['attack_type'] or 'Incident'}"
        success = deliver_email_alert(subject, noti["message"], incident_id=noti["incident_id"], attack_type=noti["attack_type"])
    else:
        success = send_line_alert(noti["message"], incident_id=noti["incident_id"], attack_type=noti["attack_type"], respect_limits=False)
    return jsonify({"success": success})


@app.route("/api/incidents/purge", methods=["POST"])
@login_required
def purge_old_incidents():
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM incident_logs WHERE timestamp < datetime('now', '-90 days')")
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return jsonify({"deleted": deleted})


@app.route("/api/profile/update", methods=["POST"])
@login_required
def update_profile():
    """ชื่อผู้ใช้แก้ได้ทันที ส่วนอีเมลใหม่ต้องยืนยันผ่านลิงก์ที่ส่งไปอีเมลใหม่ก่อน (อีเมลเดิมใช้งานได้จนกว่าจะยืนยัน)"""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip().lower()
    if not username or not email:
        return jsonify({"success": False, "error": "กรุณากรอกข้อมูลให้ครบถ้วน"}), 400
    if not _EMAIL_RE.match(email):
        return jsonify({"success": False, "error": "รูปแบบอีเมลไม่ถูกต้อง"}), 400

    admin_id = session["admin_id"]
    token = None
    conn = get_db_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT username, email, email_verified FROM admins WHERE admin_id = ?", (admin_id,))
        me = cursor.fetchone()
        if me is None:
            return jsonify({"success": False, "error": "ไม่พบบัญชีผู้ใช้"}), 404
        email_changed = email != me["email"]
        if email_changed:
            if not SMTP_READY:
                return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า SMTP_USER/SMTP_PASSWORD จึงส่งลิงก์ยืนยันอีเมลใหม่ไม่ได้"}), 503
            cursor.execute("SELECT 1 FROM admins WHERE email = ? AND admin_id != ?", (email, admin_id))
            if cursor.fetchone():
                return jsonify({"success": False, "error": "อีเมลนี้ถูกใช้งานโดยบัญชีอื่นแล้ว"}), 409
            with _verify_lock:
                last = _email_change_last_sent.get(admin_id)
                if last is not None and (time.monotonic() - last) < EMAIL_CHANGE_COOLDOWN_SEC:
                    return jsonify({"success": False, "error": "เพิ่งขอเปลี่ยนอีเมลไป กรุณารอ 1 นาทีแล้วลองใหม่"}), 429
            token, token_hash, expires = _new_email_change_token()
            cursor.execute(
                "UPDATE admins SET username = ?, pending_email = ?, pending_email_token_hash = ?, "
                "pending_email_expires = ? WHERE admin_id = ?",
                (username, email, token_hash, expires, admin_id),
            )
        else:
            # อีเมลเท่าเดิม: ยกเลิกคำขอเปลี่ยนอีเมลที่ค้างอยู่ (ถ้ามี) แล้วบันทึกเฉพาะชื่อผู้ใช้
            cursor.execute(
                "UPDATE admins SET username = ?, pending_email = NULL, pending_email_token_hash = NULL, "
                "pending_email_expires = NULL WHERE admin_id = ?",
                (username, admin_id),
            )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return jsonify({"success": False, "error": "ชื่อผู้ใช้นี้ถูกใช้งานโดยบัญชีอื่นแล้ว"}), 409
    except Exception as e:
        conn.rollback()
        print(f"[PROFILE ERROR] {type(e).__name__}: {e}")
        return jsonify({"success": False, "error": "บันทึกข้อมูลโปรไฟล์ไม่สำเร็จ"}), 500
    finally:
        conn.close()

    session["username"] = username
    if token is None:
        return jsonify({"success": True, "message": "บันทึกข้อมูลโปรไฟล์เรียบร้อยแล้ว"})

    if not send_email_change_email(email, username, f"{_base_url()}/verify-email-change/{token}"):
        conn = get_db_conn()
        conn.execute("UPDATE admins SET pending_email = NULL, pending_email_token_hash = NULL, "
                     "pending_email_expires = NULL WHERE admin_id = ?", (admin_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": False, "error": "บันทึกชื่อผู้ใช้แล้ว แต่ส่งลิงก์ยืนยันไปอีเมลใหม่ไม่สำเร็จ จึงยังไม่ได้เปลี่ยนอีเมล กรุณาตรวจอีเมลและการตั้งค่า SMTP แล้วลองใหม่"}), 502
    with _verify_lock:
        _email_change_last_sent[admin_id] = time.monotonic()
    if me["email_verified"] and not me["email"].lower().endswith(".local"):
        _email_executor.submit(send_email_change_notice, me["email"], username, email)
    return jsonify({
        "success": True,
        "pending_email": email,
        "message": f"ส่งลิงก์ยืนยันไปที่ {email} แล้ว อีเมลของบัญชีจะเปลี่ยนเมื่อเปิดลิงก์ (ใช้ได้ 60 นาที) ระหว่างนี้ยังเข้าสู่ระบบด้วยอีเมลเดิมได้",
    })


@app.route("/api/profile/change-password", methods=["POST"])
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    old_password = data.get("old_password") or ""
    new_password = data.get("new_password") or ""
    if not old_password or not new_password:
        return jsonify({"success": False, "error": "กรุณากรอกข้อมูลให้ครบถ้วน"}), 400
    if len(new_password) < 8:
        return jsonify({"success": False, "error": "รหัสผ่านใหม่ต้องมีอย่างน้อย 8 ตัวอักษร"}), 400
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT password_hash FROM admins WHERE admin_id = ?", (session["admin_id"],))
    admin = cursor.fetchone()
    if not admin or not check_password_hash(admin["password_hash"], old_password):
        conn.close()
        return jsonify({"success": False, "error": "รหัสผ่านปัจจุบันไม่ถูกต้อง"}), 401
    new_hash = generate_password_hash(new_password)
    # เพิ่มเวอร์ชัน session (session อื่นที่ล็อกอินค้างอยู่จะใช้ไม่ได้) และยกเลิกลิงก์รีเซ็ตที่ค้างอยู่
    cursor.execute(
        "UPDATE admins SET password_hash = ?, reset_token_hash = NULL, reset_token_expires = NULL, "
        "session_version = session_version + 1 WHERE admin_id = ?",
        (new_hash, session["admin_id"]),
    )
    cursor.execute("SELECT session_version FROM admins WHERE admin_id = ?", (session["admin_id"],))
    session["sv"] = cursor.fetchone()["session_version"]   # session ปัจจุบันยังใช้ต่อได้
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "เปลี่ยนรหัสผ่านเรียบร้อยแล้ว"})


@app.route("/api/train/start", methods=["POST"])
@login_required
def start_train():
    return jsonify({"error": "ฟังก์ชัน Retrain ในหน้าเว็บเป็นส่วน UI Prototype"}), 400


@app.route("/api/train/status", methods=["GET"])
@login_required
def train_status():
    return jsonify({"status": "idle", "log": ["พร้อมสำหรับการเชื่อมต่อ Pipeline ในอนาคต"]})


@app.route("/api/incidents/export/csv", methods=["GET"])
@login_required
def export_csv():
    # รับตัวกรองชุดเดียวกับหน้าบันทึกเหตุการณ์ (from/to/type/risk/q) ; ไม่ระบุ = ส่งออกทั้งหมด
    try:
        where, params = _incident_where()
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    conn = get_db_conn()
    df_logs = pd.read_sql_query(f"SELECT * FROM incident_logs{where} ORDER BY id DESC", conn, params=params)
    conn.close()
    response = app.make_response(df_logs.to_csv(index=False))
    response.headers["Content-Disposition"] = "attachment; filename=incident_logs.csv"
    response.headers["Content-Type"] = "text/csv"
    return response


@app.route("/api/latency/export/csv", methods=["GET"])
@login_required
def export_latency_csv():
    conn = get_db_conn()
    df_latency = pd.read_sql_query("SELECT * FROM latency_logs ORDER BY id DESC", conn)
    conn.close()
    response = app.make_response(df_latency.to_csv(index=False))
    response.headers["Content-Disposition"] = "attachment; filename=latency_logs.csv"
    response.headers["Content-Type"] = "text/csv"
    return response


@app.route("/api/latency", methods=["GET"])
@login_required
def get_latency():
    conn = get_db_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM latency_logs ORDER BY id DESC LIMIT 5000")
    rows = cursor.fetchall()
    conn.close()
    if not rows:
        return jsonify({"count": 0, "message": "ยังไม่มีข้อมูล latency"})
    ml_values = [float(row["ml_processing_ms"]) for row in rows]
    result_values = [float(row["result_processing_ms"]) for row in rows]
    database_values = [float(row["database_logging_ms"]) for row in rows]
    notification_values = [float(row["notification_ms"]) for row in rows]
    e2e_values = [float(row["server_e2e_ms"]) for row in rows]
    def avg(values):
        return sum(values) / len(values) if values else 0
    def percentile(values, p):
        if not values:
            return 0
        values = sorted(values)
        index = (len(values) - 1) * p
        lower = int(index)
        upper = min(lower + 1, len(values) - 1)
        weight = index - lower
        return values[lower] * (1 - weight) + values[upper] * weight
    return jsonify({
        "count": len(rows),
        "targets": {"processing_ms": 750, "e2e_ms": 1000},
        "ml_processing": {"average_ms": round(avg(ml_values), 2), "min_ms": round(min(ml_values), 2), "max_ms": round(max(ml_values), 2), "p95_ms": round(percentile(ml_values, 0.95), 2)},
        "result_processing": {"average_ms": round(avg(result_values), 2), "min_ms": round(min(result_values), 2), "max_ms": round(max(result_values), 2), "p95_ms": round(percentile(result_values, 0.95), 2)},
        "database_logging": {"average_ms": round(avg(database_values), 2), "min_ms": round(min(database_values), 2), "max_ms": round(max(database_values), 2), "p95_ms": round(percentile(database_values, 0.95), 2)},
        "notification": {"average_ms": round(avg(notification_values), 2), "min_ms": round(min(notification_values), 2), "max_ms": round(max(notification_values), 2), "p95_ms": round(percentile(notification_values, 0.95), 2)},
        "server_e2e": {"average_ms": round(avg(e2e_values), 2), "min_ms": round(min(e2e_values), 2), "max_ms": round(max(e2e_values), 2), "p95_ms": round(percentile(e2e_values, 0.95), 2)}
    })


if __name__ == "__main__":
    print("=" * 65)
    print("กำลังเริ่มต้น Web Dashboard Server...")
    print(f"Database: {DB_PATH}")
    print("Hybrid Engine:", "READY" if detector is not None else "NOT READY")
    print("Replay Data (test_split.pkl):", f"READY ({len(replay_X):,} flows)" if replay_X is not None else "NOT READY -> /api/simulate_traffic จะตอบ 503")
    print("LINE Alert:", "READY" if (LINE_CHANNEL_ACCESS_TOKEN and LINE_USER_ID) else "NOT CONFIGURED (ไม่พบ LINE_CHANNEL_ACCESS_TOKEN / LINE_USER_ID)")
    print("Email Notification:", f"ENABLED -> {', '.join(EMAIL_TO)}" if EMAIL_ENABLED else "DISABLED (ยังไม่ได้ตั้งค่า SMTP_*/EMAIL_TO)")
    print("Email Verification/Reset/Change:", "READY" if SMTP_READY else "NOT CONFIGURED (สมัครบัญชีใหม่ ลืมรหัสผ่าน และเปลี่ยนอีเมลจะใช้ไม่ได้ จนกว่าจะตั้งค่า SMTP_*)")
    print("APP_BASE_URL:", APP_BASE_URL or "ไม่ได้ตั้ง (ลิงก์รีเซ็ตรหัสผ่านใช้ได้เมื่อเปิดผ่าน localhost เท่านั้น)")
    print("SECRET_KEY:", "OK (จาก FLASK_SECRET_KEY)" if SECRET_KEY_FROM_ENV else "⚠️ ไม่ได้ตั้ง FLASK_SECRET_KEY (≥32 ตัวอักษร) — session จะหลุดทุกครั้งที่รีสตาร์ท")
    print("Session Cookie: HttpOnly, SameSite=Lax,", "Secure=ON" if SESSION_COOKIE_SECURE_ON else "Secure=OFF (ตั้ง SESSION_COOKIE_SECURE=1 เมื่อใช้ HTTPS)", f"| อายุ {app.config['PERMANENT_SESSION_LIFETIME']}")
    _c = get_db_conn()
    _r = _c.execute("SELECT password_hash FROM admins WHERE email = ?", ("admin@nids.local",)).fetchone()
    _c.close()
    if _r is not None and check_password_hash(_r["password_hash"], "admin1234"):
        print("⚠️ บัญชี admin@nids.local ยังใช้รหัสผ่านเริ่มต้น admin1234 — กรุณาเปลี่ยนที่หน้าโปรไฟล์")
    if ALERT_DIGEST_SEC > 0:
        print(f"Alert Mode: DIGEST — อีเมลสรุปเหตุการณ์ High ทุก {ALERT_DIGEST_SEC} วินาที (ALERT_DIGEST_SEC)")
        print(f"LINE Digest: แจ้งประเภทการโจมตีใหม่ในรอบสรุปถัดไป ประเภทเดิมสรุปซ้ำไม่ถี่กว่าทุก {LINE_REPEAT_SEC} วินาที (LINE_REPEAT_SEC)")
        print("LINE Limits: เพดาน " + (f"{LINE_MAX_PER_DAY} ข้อความ/วัน" if LINE_MAX_PER_DAY > 0 else "ไม่จำกัดต่อวัน") + " (LINE_MAX_PER_DAY)")
    else:
        print("Alert Mode: IMMEDIATE — ส่งทีละเหตุการณ์ (ALERT_DIGEST_SEC=0)")
        print(f"LINE Limits: cooldown {LINE_COOLDOWN_SEC} วินาที/ประเภทโจมตี, เพดาน " + (f"{LINE_MAX_PER_DAY} ข้อความ/วัน" if LINE_MAX_PER_DAY > 0 else "ไม่จำกัดต่อวัน") + " (LINE_COOLDOWN_SEC, LINE_MAX_PER_DAY)")
        print(f"Email Limits: cooldown {EMAIL_COOLDOWN_SEC} วินาที/ประเภทโจมตี (EMAIL_COOLDOWN_SEC)")
    if ALERT_DIGEST_SEC == 0 and EMAIL_ENABLED and EMAIL_COOLDOWN_SEC < 10:
        print("⚠️ EMAIL_COOLDOWN_SEC ต่ำมาก — จะส่งอีเมลเกือบทุกเหตุการณ์ High อาจท่วมกล่องจดหมายหรือถูก SMTP จำกัดโควตา (ค่าแนะนำ 60)")
    print("Unknown Anomaly (Medium):", f"อีเมลสรุปแยกทุก {UNKNOWN_DIGEST_SEC} วินาที ไม่ส่ง LINE (UNKNOWN_DIGEST_SEC)" if UNKNOWN_DIGEST_SEC > 0 else "ไม่แจ้งเตือน (UNKNOWN_DIGEST_SEC=0)")
    print("Latency Measurement: ENABLED")
    print("Processing Target: <= 750 ms")
    print("End-to-End Target: <= 1000 ms")
    print("=" * 65)

    _debug = os.environ.get("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes"}
    _host = os.environ.get("FLASK_HOST", "127.0.0.1")
    if _debug and _host not in {"127.0.0.1", "localhost", "::1"}:
        sys.exit("❌ ไม่อนุญาตให้เปิด FLASK_DEBUG ร่วมกับ FLASK_HOST ที่ไม่ใช่ localhost (Werkzeug debugger เปิดช่องให้รันโค้ดจากระยะไกลได้)")
    app.run(
        debug=_debug,
        host=_host,
        port=int(os.environ.get("FLASK_PORT", "5000")),
    )