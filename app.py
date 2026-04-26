"""
OpenDesk — School-Family Communication Platform
Full-stack Flask application with SQLite database
"""
import sqlite3
import json
import uuid
import secrets
import hashlib
import datetime
import os
import re
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory, g, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import jwt

# ─── CONFIG ──────────────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
DB_PATH    = os.path.join(BASE_DIR, "opendesk.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
JWT_SECRET = os.environ.get("JWT_SECRET", "opendesk-super-secret-key-change-in-production-2025")
JWT_ALGO   = "HS256"
JWT_EXP    = 60 * 60 * 24 * 7   # 7 days
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "pdf", "doc", "docx"}

os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__, static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

# ─── DATABASE ─────────────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db:
        db.close()

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id          TEXT PRIMARY KEY,
        email       TEXT UNIQUE NOT NULL,
        password    TEXT NOT NULL,
        first_name  TEXT NOT NULL,
        last_name   TEXT NOT NULL,
        role        TEXT NOT NULL CHECK(role IN ('teacher','admin','family','district_admin')),
        avatar_url  TEXT,
        phone       TEXT,
        language    TEXT DEFAULT 'English',
        school_id   TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        last_seen   DATETIME DEFAULT CURRENT_TIMESTAMP,
        is_active   INTEGER DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS schools (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        address     TEXT,
        city        TEXT,
        state       TEXT,
        zip         TEXT,
        phone       TEXT,
        principal   TEXT,
        district    TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS classes (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        grade       TEXT,
        subject     TEXT,
        teacher_id  TEXT NOT NULL REFERENCES users(id),
        school_id   TEXT REFERENCES schools(id),
        room        TEXT,
        year        TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS students (
        id          TEXT PRIMARY KEY,
        first_name  TEXT NOT NULL,
        last_name   TEXT NOT NULL,
        grade       TEXT,
        student_id  TEXT,
        class_id    TEXT REFERENCES classes(id),
        school_id   TEXT REFERENCES schools(id),
        dob         TEXT,
        notes       TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS student_family (
        student_id  TEXT REFERENCES students(id),
        family_id   TEXT REFERENCES users(id),
        relation    TEXT DEFAULT 'parent',
        is_primary  INTEGER DEFAULT 1,
        PRIMARY KEY (student_id, family_id)
    );

    CREATE TABLE IF NOT EXISTS conversations (
        id          TEXT PRIMARY KEY,
        teacher_id  TEXT NOT NULL REFERENCES users(id),
        family_id   TEXT NOT NULL REFERENCES users(id),
        student_id  TEXT REFERENCES students(id),
        family_lang TEXT DEFAULT 'English',
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(teacher_id, family_id, student_id)
    );

    CREATE TABLE IF NOT EXISTS messages (
        id              TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        sender_id       TEXT NOT NULL REFERENCES users(id),
        body            TEXT NOT NULL,
        body_translated TEXT,
        original_lang   TEXT DEFAULT 'English',
        translated_lang TEXT,
        is_read         INTEGER DEFAULT 0,
        attachment_url  TEXT,
        attachment_name TEXT,
        msg_type        TEXT DEFAULT 'text',
        sent_at         DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS announcements (
        id          TEXT PRIMARY KEY,
        teacher_id  TEXT NOT NULL REFERENCES users(id),
        class_id    TEXT REFERENCES classes(id),
        school_id   TEXT REFERENCES schools(id),
        subject     TEXT NOT NULL,
        body        TEXT NOT NULL,
        send_sms    INTEGER DEFAULT 1,
        auto_trans  INTEGER DEFAULT 1,
        audience    TEXT DEFAULT 'all',
        sent_count  INTEGER DEFAULT 0,
        read_count  INTEGER DEFAULT 0,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS announcement_reads (
        announcement_id TEXT REFERENCES announcements(id),
        user_id         TEXT REFERENCES users(id),
        read_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (announcement_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS attendance (
        id          TEXT PRIMARY KEY,
        student_id  TEXT NOT NULL REFERENCES students(id),
        class_id    TEXT REFERENCES classes(id),
        date        TEXT NOT NULL,
        status      TEXT NOT NULL CHECK(status IN ('present','absent','late','excused')),
        note        TEXT,
        notified    INTEGER DEFAULT 0,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(student_id, date)
    );

    CREATE TABLE IF NOT EXISTS notifications (
        id          TEXT PRIMARY KEY,
        user_id     TEXT NOT NULL REFERENCES users(id),
        title       TEXT NOT NULL,
        body        TEXT NOT NULL,
        type        TEXT DEFAULT 'message',
        ref_id      TEXT,
        is_read     INTEGER DEFAULT 0,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_messages_convo    ON messages(conversation_id, sent_at);
    CREATE INDEX IF NOT EXISTS idx_convo_teacher     ON conversations(teacher_id);
    CREATE INDEX IF NOT EXISTS idx_convo_family      ON conversations(family_id);
    CREATE INDEX IF NOT EXISTS idx_attendance_student ON attendance(student_id, date);
    CREATE INDEX IF NOT EXISTS idx_notif_user        ON notifications(user_id, is_read);
    """)
    db.commit()

    # ── Seed demo data ────────────────────────────────────────────────────────
    existing = db.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    if existing > 0:
        db.close()
        return

    school_id = str(uuid.uuid4())
    db.execute("""INSERT INTO schools(id,name,address,city,state,zip,phone,principal,district)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
        (school_id,"Oak Valley Elementary","123 Oak Street","Springfield","CA","90210",
         "(555) 123-4567","Dr. Patricia Williams","Springfield Unified School District"))

    # Demo teacher
    teacher_id = str(uuid.uuid4())
    db.execute("""INSERT INTO users(id,email,password,first_name,last_name,role,school_id,language)
                  VALUES(?,?,?,?,?,?,?,?)""",
        (teacher_id,"teacher@opendesk.demo",
         generate_password_hash("Demo1234!"),"Sarah","Thompson","teacher",school_id,"English"))

    # Demo admin
    admin_id = str(uuid.uuid4())
    db.execute("""INSERT INTO users(id,email,password,first_name,last_name,role,school_id,language)
                  VALUES(?,?,?,?,?,?,?,?)""",
        (admin_id,"admin@opendesk.demo",
         generate_password_hash("Demo1234!"),"Patricia","Williams","admin",school_id,"English"))

    # Demo class
    class_id = str(uuid.uuid4())
    db.execute("""INSERT INTO classes(id,name,grade,subject,teacher_id,school_id,room,year)
                  VALUES(?,?,?,?,?,?,?,?)""",
        (class_id,"Grade 4 — Room 12","4","General",teacher_id,school_id,"Room 12","2024-2025"))

    # Demo families + students
    families = [
        ("Maria","Gonzalez","magonzalez@email.com","Spanish","Sofia","Gonzalez","F","4001"),
        ("James","Parker","jparker@email.com","English","Tyler","Parker","M","4002"),
        ("Halima","Abdi","habdi@email.com","Somali","Omar","Abdi","M","4003"),
        ("Linh","Nguyen","lnguyen@email.com","Vietnamese","Mai","Nguyen","F","4004"),
        ("Sunita","Rao","srao@email.com","English","Priya","Rao","F","4005"),
        ("Carlos","Martinez","cmartinez@email.com","Spanish","Diego","Martinez","M","4006"),
        ("Fatima","Hassan","fhassan@email.com","Arabic","Aisha","Hassan","F","4007"),
        ("Wei","Chen","wchen@email.com","Chinese","Lucas","Chen","M","4008"),
    ]

    for fam_first, fam_last, fam_email, fam_lang, stu_first, stu_last, stu_gender, stu_num in families:
        fam_id = str(uuid.uuid4())
        db.execute("""INSERT INTO users(id,email,password,first_name,last_name,role,school_id,language)
                      VALUES(?,?,?,?,?,?,?,?)""",
            (fam_id, fam_email,
             generate_password_hash("Demo1234!"),
             fam_first, fam_last, "family", school_id, fam_lang))

        stu_id = str(uuid.uuid4())
        db.execute("""INSERT INTO students(id,first_name,last_name,grade,student_id,class_id,school_id)
                      VALUES(?,?,?,?,?,?,?)""",
            (stu_id, stu_first, stu_last, "4", stu_num, class_id, school_id))

        db.execute("INSERT INTO student_family(student_id,family_id,relation) VALUES(?,?,?)",
            (stu_id, fam_id, "parent"))

        # Create teacher→family conversation
        convo_id = str(uuid.uuid4())
        db.execute("""INSERT INTO conversations(id,teacher_id,family_id,student_id,family_lang)
                      VALUES(?,?,?,?,?)""",
            (convo_id, teacher_id, fam_id, stu_id, fam_lang))

        # Seed some messages
        now = datetime.datetime.utcnow()
        seed_msgs = [
            (teacher_id, f"Hi {fam_first}! Welcome to OpenDesk. I'm Ms. Thompson, {stu_first}'s Grade 4 teacher. Feel free to message me anytime with questions!", now - datetime.timedelta(days=3)),
            (fam_id, f"Thank you Ms. Thompson! We're happy to stay connected. How is {stu_first} doing in class?", now - datetime.timedelta(days=2)),
            (teacher_id, f"{stu_first} is doing wonderfully! Very engaged in our science unit. Keep up the great work at home!", now - datetime.timedelta(days=1)),
        ]
        for sender, body, sent in seed_msgs:
            db.execute("""INSERT INTO messages(id,conversation_id,sender_id,body,is_read,sent_at)
                          VALUES(?,?,?,?,?,?)""",
                (str(uuid.uuid4()), convo_id, sender, body,
                 1 if sender == teacher_id else 0,
                 sent.strftime("%Y-%m-%d %H:%M:%S")))

        # Add attendance records for last 10 school days
        for i in range(10):
            d = (now - datetime.timedelta(days=i+1))
            if d.weekday() < 5:  # weekdays only
                status = "present"
                if stu_num == "4006" and i < 3:
                    status = "absent"
                elif stu_num == "4003" and i == 2:
                    status = "late"
                db.execute("""INSERT OR IGNORE INTO attendance(id,student_id,class_id,date,status)
                              VALUES(?,?,?,?,?)""",
                    (str(uuid.uuid4()), stu_id, class_id, d.strftime("%Y-%m-%d"), status))

    # Seed some announcements
    ann_seeds = [
        ("Science Fair — Friday April 25!",
         "Reminder: Our Grade 4 Science Fair is this Friday from 2:00–4:00 PM in the gymnasium. Students should arrive with projects by 1:45 PM. All families are warmly welcome to attend!"),
        ("Spring Reading Challenge — Week 3 Update",
         "We are halfway through our Spring Reading Challenge! Our class has logged 847 pages so far. Keep encouraging your children to read 20 minutes each night."),
        ("Parent-Teacher Conferences — Schedule Now",
         "Spring parent-teacher conferences are scheduled for May 8-9. Please sign up for your time slot using the link below. Slots are limited — book early!"),
    ]
    for subj, body in ann_seeds:
        db.execute("""INSERT INTO announcements(id,teacher_id,class_id,school_id,subject,body,sent_count,read_count)
                      VALUES(?,?,?,?,?,?,?,?)""",
            (str(uuid.uuid4()), teacher_id, class_id, school_id, subj, body, 8, 6))

    db.commit()
    db.close()
    print("✅ Database initialized with demo data")

# ─── AUTH HELPERS ─────────────────────────────────────────────────────────────
def make_token(user_id, role):
    payload = {
        "sub": user_id,
        "role": role,
        "iat": datetime.datetime.utcnow(),
        "exp": datetime.datetime.utcnow() + datetime.timedelta(seconds=JWT_EXP),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)

def decode_token(token):
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])

def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({"error": "Unauthorized"}), 401
        try:
            payload = decode_token(auth[7:])
            g.user_id = payload["sub"]
            g.role    = payload["role"]
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Token expired"}), 401
        except Exception:
            return jsonify({"error": "Invalid token"}), 401
        return f(*args, **kwargs)
    return wrapper

def get_user(user_id, db=None):
    if db is None:
        db = get_db()
    return db.execute(
        "SELECT id,email,first_name,last_name,role,avatar_url,phone,language,school_id,created_at FROM users WHERE id=?",
        (user_id,)
    ).fetchone()

# ─── STATIC / SPA ─────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return send_file(os.path.join(BASE_DIR, "static", "index.html"))

@app.route("/static/<path:path>")
def static_files(path):
    return send_from_directory("static", path)

# ─── AUTH ROUTES ──────────────────────────────────────────────────────────────
@app.route("/api/auth/register", methods=["POST"])
def register():
    d = request.json or {}
    email      = (d.get("email") or "").strip().lower()
    password   = (d.get("password") or "").strip()
    first_name = (d.get("first_name") or "").strip()
    last_name  = (d.get("last_name") or "").strip()
    role       = (d.get("role") or "family").strip()
    language   = (d.get("language") or "English").strip()
    phone      = (d.get("phone") or "").strip()
    school_id  = (d.get("school_id") or "").strip() or None

    if not email or not password or not first_name or not last_name:
        return jsonify({"error": "All fields are required"}), 400
    if not re.match(r"[^@]+@[^@]+\.[^@]+", email):
        return jsonify({"error": "Invalid email address"}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400
    if role not in ("teacher", "admin", "family", "district_admin"):
        role = "family"

    db = get_db()
    if db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
        return jsonify({"error": "An account with this email already exists"}), 409

    # Auto-assign to demo school if none
    if not school_id:
        row = db.execute("SELECT id FROM schools LIMIT 1").fetchone()
        if row:
            school_id = row["id"]

    user_id = str(uuid.uuid4())
    db.execute("""INSERT INTO users(id,email,password,first_name,last_name,role,school_id,language,phone)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
        (user_id, email, generate_password_hash(password),
         first_name, last_name, role, school_id, language, phone))
    db.commit()

    # If teacher — auto-create a class
    if role == "teacher":
        class_id = str(uuid.uuid4())
        db.execute("""INSERT INTO classes(id,name,grade,subject,teacher_id,school_id,year)
                      VALUES(?,?,?,?,?,?,?)""",
            (class_id, f"{first_name}'s Class", "4", "General", user_id, school_id, "2024-2025"))
        db.commit()

    user = get_user(user_id)
    token = make_token(user_id, role)
    return jsonify({"token": token, "user": dict(user)}), 201

@app.route("/api/auth/login", methods=["POST"])
def login():
    d = request.json or {}
    email    = (d.get("email") or "").strip().lower()
    password = (d.get("password") or "").strip()

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    db = get_db()
    row = db.execute("SELECT * FROM users WHERE email=? AND is_active=1", (email,)).fetchone()
    if not row or not check_password_hash(row["password"], password):
        return jsonify({"error": "Invalid email or password"}), 401

    db.execute("UPDATE users SET last_seen=CURRENT_TIMESTAMP WHERE id=?", (row["id"],))
    db.commit()

    user = get_user(row["id"])
    token = make_token(row["id"], row["role"])
    return jsonify({"token": token, "user": dict(user)})

@app.route("/api/auth/me", methods=["GET"])
@require_auth
def me():
    user = get_user(g.user_id)
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"user": dict(user)})

@app.route("/api/auth/update-profile", methods=["PUT"])
@require_auth
def update_profile():
    d   = request.json or {}
    db  = get_db()
    fields = []
    vals   = []
    allowed = ["first_name","last_name","phone","language"]
    for f in allowed:
        if f in d:
            fields.append(f"{f}=?")
            vals.append(d[f])
    if not fields:
        return jsonify({"error": "Nothing to update"}), 400
    vals.append(g.user_id)
    db.execute(f"UPDATE users SET {','.join(fields)} WHERE id=?", vals)
    db.commit()
    return jsonify({"user": dict(get_user(g.user_id))})

@app.route("/api/auth/change-password", methods=["PUT"])
@require_auth
def change_password():
    d = request.json or {}
    old_pw = d.get("old_password","")
    new_pw = d.get("new_password","")
    if not old_pw or not new_pw:
        return jsonify({"error": "Both old and new passwords required"}), 400
    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters"}), 400
    db = get_db()
    row = db.execute("SELECT password FROM users WHERE id=?", (g.user_id,)).fetchone()
    if not row or not check_password_hash(row["password"], old_pw):
        return jsonify({"error": "Current password is incorrect"}), 401
    db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(new_pw), g.user_id))
    db.commit()
    return jsonify({"message": "Password changed successfully"})

# ─── SCHOOL ROUTES ────────────────────────────────────────────────────────────
@app.route("/api/schools", methods=["GET"])
def list_schools():
    db = get_db()
    rows = db.execute("SELECT * FROM schools ORDER BY name").fetchall()
    return jsonify({"schools": [dict(r) for r in rows]})

# ─── CLASS ROUTES ────────────────────────────────────────────────────────────
@app.route("/api/classes", methods=["GET"])
@require_auth
def list_classes():
    db = get_db()
    if g.role == "teacher":
        rows = db.execute("""
            SELECT c.*, u.first_name||' '||u.last_name AS teacher_name,
                   (SELECT COUNT(*) FROM students WHERE class_id=c.id) AS student_count
            FROM classes c JOIN users u ON c.teacher_id=u.id
            WHERE c.teacher_id=?""", (g.user_id,)).fetchall()
    else:
        school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
        rows = db.execute("""
            SELECT c.*, u.first_name||' '||u.last_name AS teacher_name,
                   (SELECT COUNT(*) FROM students WHERE class_id=c.id) AS student_count
            FROM classes c JOIN users u ON c.teacher_id=u.id
            WHERE c.school_id=?""", (school_id,)).fetchall()
    return jsonify({"classes": [dict(r) for r in rows]})

@app.route("/api/classes", methods=["POST"])
@require_auth
def create_class():
    if g.role not in ("teacher","admin","district_admin"):
        return jsonify({"error": "Forbidden"}), 403
    d = request.json or {}
    db = get_db()
    school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
    class_id = str(uuid.uuid4())
    db.execute("""INSERT INTO classes(id,name,grade,subject,teacher_id,school_id,room,year)
                  VALUES(?,?,?,?,?,?,?,?)""",
        (class_id, d.get("name","My Class"), d.get("grade",""), d.get("subject",""),
         g.user_id, school_id, d.get("room",""), d.get("year","2024-2025")))
    db.commit()
    return jsonify({"class_id": class_id}), 201

# ─── STUDENT ROUTES ───────────────────────────────────────────────────────────
@app.route("/api/students", methods=["GET"])
@require_auth
def list_students():
    db = get_db()
    if g.role == "teacher":
        rows = db.execute("""
            SELECT s.*,
                   u.first_name||' '||u.last_name AS family_name,
                   u.email AS family_email, u.language AS family_lang,
                   u.phone AS family_phone,
                   sf.relation,
                   (SELECT COUNT(*) FROM attendance WHERE student_id=s.id AND status='absent'
                    AND date >= date('now','-30 days')) AS absences_30d,
                   (SELECT COUNT(*) FROM messages m
                    JOIN conversations c ON m.conversation_id=c.id
                    WHERE c.student_id=s.id AND m.is_read=0 AND m.sender_id != ?) AS unread_msgs
            FROM students s
            JOIN classes c ON s.class_id=c.id
            LEFT JOIN student_family sf ON sf.student_id=s.id AND sf.is_primary=1
            LEFT JOIN users u ON u.id=sf.family_id
            WHERE c.teacher_id=?
            ORDER BY s.last_name, s.first_name""", (g.user_id, g.user_id)).fetchall()
    elif g.role == "family":
        rows = db.execute("""
            SELECT s.*,
                   u.first_name||' '||u.last_name AS teacher_name,
                   u.email AS teacher_email
            FROM students s
            JOIN student_family sf ON sf.student_id=s.id
            JOIN classes c ON s.class_id=c.id
            JOIN users u ON c.teacher_id=u.id
            WHERE sf.family_id=?""", (g.user_id,)).fetchall()
    else:
        school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
        rows = db.execute("""
            SELECT s.*, u.first_name||' '||u.last_name AS family_name
            FROM students s
            LEFT JOIN student_family sf ON sf.student_id=s.id AND sf.is_primary=1
            LEFT JOIN users u ON u.id=sf.family_id
            WHERE s.school_id=?
            ORDER BY s.last_name, s.first_name""", (school_id,)).fetchall()
    return jsonify({"students": [dict(r) for r in rows]})

@app.route("/api/students", methods=["POST"])
@require_auth
def add_student():
    if g.role not in ("teacher","admin","district_admin"):
        return jsonify({"error": "Forbidden"}), 403
    d  = request.json or {}
    db = get_db()
    school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]

    # Get teacher's first class
    cls = db.execute("SELECT id FROM classes WHERE teacher_id=? LIMIT 1", (g.user_id,)).fetchone()
    class_id = d.get("class_id") or (cls["id"] if cls else None)

    stu_id = str(uuid.uuid4())
    db.execute("""INSERT INTO students(id,first_name,last_name,grade,student_id,class_id,school_id,notes)
                  VALUES(?,?,?,?,?,?,?,?)""",
        (stu_id, d.get("first_name",""), d.get("last_name",""),
         d.get("grade",""), d.get("student_id",""),
         class_id, school_id, d.get("notes","")))
    db.commit()
    return jsonify({"student_id": stu_id}), 201

# ─── CONVERSATION ROUTES ──────────────────────────────────────────────────────
@app.route("/api/conversations", methods=["GET"])
@require_auth
def list_conversations():
    db = get_db()
    if g.role in ("teacher","admin"):
        rows = db.execute("""
            SELECT c.*,
                   fu.first_name||' '||fu.last_name AS family_name,
                   fu.email AS family_email, fu.language AS family_lang,
                   s.first_name||' '||s.last_name AS student_name,
                   s.grade AS student_grade,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id
                    AND m.is_read=0 AND m.sender_id!=?) AS unread_count,
                   (SELECT m.body FROM messages m WHERE m.conversation_id=c.id
                    ORDER BY m.sent_at DESC LIMIT 1) AS last_message,
                   (SELECT m.sent_at FROM messages m WHERE m.conversation_id=c.id
                    ORDER BY m.sent_at DESC LIMIT 1) AS last_message_at
            FROM conversations c
            JOIN users fu ON c.family_id=fu.id
            LEFT JOIN students s ON c.student_id=s.id
            WHERE c.teacher_id=?
            ORDER BY last_message_at DESC""", (g.user_id, g.user_id)).fetchall()
    else:
        rows = db.execute("""
            SELECT c.*,
                   tu.first_name||' '||tu.last_name AS teacher_name,
                   tu.email AS teacher_email,
                   s.first_name||' '||s.last_name AS student_name,
                   s.grade AS student_grade,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id
                    AND m.is_read=0 AND m.sender_id!=?) AS unread_count,
                   (SELECT m.body FROM messages m WHERE m.conversation_id=c.id
                    ORDER BY m.sent_at DESC LIMIT 1) AS last_message,
                   (SELECT m.sent_at FROM messages m WHERE m.conversation_id=c.id
                    ORDER BY m.sent_at DESC LIMIT 1) AS last_message_at
            FROM conversations c
            JOIN users tu ON c.teacher_id=tu.id
            LEFT JOIN students s ON c.student_id=s.id
            WHERE c.family_id=?
            ORDER BY last_message_at DESC""", (g.user_id, g.user_id)).fetchall()
    return jsonify({"conversations": [dict(r) for r in rows]})

@app.route("/api/conversations", methods=["POST"])
@require_auth
def create_conversation():
    d  = request.json or {}
    db = get_db()
    teacher_id = d.get("teacher_id") or (g.user_id if g.role == "teacher" else None)
    family_id  = d.get("family_id")  or (g.user_id if g.role == "family" else None)
    student_id = d.get("student_id")

    if not teacher_id or not family_id:
        return jsonify({"error": "teacher_id and family_id required"}), 400

    existing = db.execute("""SELECT id FROM conversations
                             WHERE teacher_id=? AND family_id=? AND student_id IS ?""",
                          (teacher_id, family_id, student_id)).fetchone()
    if existing:
        return jsonify({"conversation_id": existing["id"]}), 200

    fam = db.execute("SELECT language FROM users WHERE id=?", (family_id,)).fetchone()
    convo_id = str(uuid.uuid4())
    db.execute("""INSERT INTO conversations(id,teacher_id,family_id,student_id,family_lang)
                  VALUES(?,?,?,?,?)""",
        (convo_id, teacher_id, family_id, student_id, fam["language"] if fam else "English"))
    db.commit()
    return jsonify({"conversation_id": convo_id}), 201

# ─── MESSAGE ROUTES ───────────────────────────────────────────────────────────
@app.route("/api/conversations/<convo_id>/messages", methods=["GET"])
@require_auth
def get_messages(convo_id):
    db  = get_db()
    page = int(request.args.get("page", 1))
    per  = int(request.args.get("per_page", 50))
    offset = (page - 1) * per

    convo = db.execute("SELECT * FROM conversations WHERE id=?", (convo_id,)).fetchone()
    if not convo:
        return jsonify({"error": "Conversation not found"}), 404
    if g.user_id not in (convo["teacher_id"], convo["family_id"]):
        return jsonify({"error": "Forbidden"}), 403

    msgs = db.execute("""
        SELECT m.*, u.first_name||' '||u.last_name AS sender_name, u.role AS sender_role
        FROM messages m JOIN users u ON m.sender_id=u.id
        WHERE m.conversation_id=?
        ORDER BY m.sent_at DESC LIMIT ? OFFSET ?""",
        (convo_id, per, offset)).fetchall()

    # Mark as read
    db.execute("""UPDATE messages SET is_read=1
                  WHERE conversation_id=? AND sender_id!=? AND is_read=0""",
               (convo_id, g.user_id))
    db.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (convo_id,))
    db.commit()

    total = db.execute("SELECT COUNT(*) FROM messages WHERE conversation_id=?", (convo_id,)).fetchone()[0]
    return jsonify({
        "messages": [dict(m) for m in reversed(msgs)],
        "total": total, "page": page, "per_page": per
    })

FAKE_TRANSLATIONS = {
    "Spanish":    "🌐 [En Español]: {}",
    "Somali":     "🌐 [Soomaali]: {}",
    "Vietnamese": "🌐 [Tiếng Việt]: {}",
    "Arabic":     "🌐 [العربية]: {}",
    "Chinese":    "🌐 [中文]: {}",
    "French":     "🌐 [En Français]: {}",
    "Portuguese": "🌐 [Em Português]: {}",
    "Korean":     "🌐 [한국어]: {}",
    "Haitian Creole": "🌐 [Kreyòl]: {}",
    "Russian":    "🌐 [По-русски]: {}",
}

@app.route("/api/conversations/<convo_id>/messages", methods=["POST"])
@require_auth
def send_message(convo_id):
    db = get_db()
    convo = db.execute("SELECT * FROM conversations WHERE id=?", (convo_id,)).fetchone()
    if not convo:
        return jsonify({"error": "Conversation not found"}), 404
    if g.user_id not in (convo["teacher_id"], convo["family_id"]):
        return jsonify({"error": "Forbidden"}), 403

    body = (request.form.get("body") or (request.json or {}).get("body","")).strip()
    if not body:
        return jsonify({"error": "Message body is required"}), 400

    # Simulate translation
    family_lang = convo["family_lang"] or "English"
    translated_body = None
    translated_lang = None
    if family_lang != "English":
        tpl = FAKE_TRANSLATIONS.get(family_lang)
        if tpl and g.role in ("teacher","admin"):
            translated_body = tpl.format(body)
            translated_lang = family_lang
        elif g.role == "family" and family_lang != "English":
            translated_body = f"[Auto-translated to English]: {body}"
            translated_lang = "English"

    # Handle attachment
    attachment_url  = None
    attachment_name = None
    if "file" in request.files:
        f = request.files["file"]
        ext = f.filename.rsplit(".",1)[-1].lower() if "." in f.filename else ""
        if ext in ALLOWED_EXT:
            fname = f"{uuid.uuid4().hex}.{ext}"
            f.save(os.path.join(UPLOAD_DIR, fname))
            attachment_url  = f"/static/uploads/{fname}"
            attachment_name = secure_filename(f.filename)

    msg_id = str(uuid.uuid4())
    db.execute("""INSERT INTO messages(id,conversation_id,sender_id,body,body_translated,
                  original_lang,translated_lang,attachment_url,attachment_name)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
        (msg_id, convo_id, g.user_id, body, translated_body,
         "English" if g.role in ("teacher","admin") else family_lang,
         translated_lang, attachment_url, attachment_name))
    db.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (convo_id,))

    # Notify the other party
    other_id = convo["family_id"] if g.user_id == convo["teacher_id"] else convo["teacher_id"]
    sender   = db.execute("SELECT first_name,last_name FROM users WHERE id=?", (g.user_id,)).fetchone()
    db.execute("""INSERT INTO notifications(id,user_id,title,body,type,ref_id)
                  VALUES(?,?,?,?,?,?)""",
        (str(uuid.uuid4()), other_id,
         f"New message from {sender['first_name']} {sender['last_name']}",
         body[:80] + ("..." if len(body) > 80 else ""),
         "message", convo_id))
    db.commit()

    msg = db.execute("""SELECT m.*, u.first_name||' '||u.last_name AS sender_name, u.role AS sender_role
                        FROM messages m JOIN users u ON m.sender_id=u.id WHERE m.id=?""", (msg_id,)).fetchone()
    return jsonify({"message": dict(msg)}), 201

# ─── ANNOUNCEMENT ROUTES ─────────────────────────────────────────────────────
@app.route("/api/announcements", methods=["GET"])
@require_auth
def list_announcements():
    db = get_db()
    if g.role in ("teacher","admin","district_admin"):
        school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
        if g.role == "teacher":
            rows = db.execute("""
                SELECT a.*, u.first_name||' '||u.last_name AS teacher_name
                FROM announcements a JOIN users u ON a.teacher_id=u.id
                WHERE a.teacher_id=? ORDER BY a.created_at DESC""", (g.user_id,)).fetchall()
        else:
            rows = db.execute("""
                SELECT a.*, u.first_name||' '||u.last_name AS teacher_name
                FROM announcements a JOIN users u ON a.teacher_id=u.id
                WHERE a.school_id=? ORDER BY a.created_at DESC""", (school_id,)).fetchall()
    else:
        # Family: see announcements for their children's classes
        rows = db.execute("""
            SELECT DISTINCT a.*, u.first_name||' '||u.last_name AS teacher_name,
                   (SELECT 1 FROM announcement_reads ar WHERE ar.announcement_id=a.id AND ar.user_id=?) AS is_read
            FROM announcements a
            JOIN users u ON a.teacher_id=u.id
            JOIN student_family sf ON sf.family_id=?
            JOIN students s ON s.id=sf.student_id
            WHERE a.class_id=s.class_id OR a.school_id=s.school_id
            ORDER BY a.created_at DESC""", (g.user_id, g.user_id)).fetchall()
    return jsonify({"announcements": [dict(r) for r in rows]})

@app.route("/api/announcements", methods=["POST"])
@require_auth
def create_announcement():
    if g.role not in ("teacher","admin","district_admin"):
        return jsonify({"error": "Forbidden"}), 403
    d  = request.json or {}
    db = get_db()
    school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
    cls = db.execute("SELECT id FROM classes WHERE teacher_id=? LIMIT 1", (g.user_id,)).fetchone()
    class_id = d.get("class_id") or (cls["id"] if cls else None)

    # Count recipients
    sent = db.execute("""SELECT COUNT(DISTINCT sf.family_id)
                         FROM student_family sf JOIN students s ON sf.student_id=s.id
                         WHERE s.class_id=?""", (class_id,)).fetchone()[0] if class_id else 0

    ann_id = str(uuid.uuid4())
    db.execute("""INSERT INTO announcements(id,teacher_id,class_id,school_id,subject,body,
                  send_sms,auto_trans,audience,sent_count)
                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (ann_id, g.user_id, class_id, school_id,
         d.get("subject",""), d.get("body",""),
         int(d.get("send_sms",True)), int(d.get("auto_trans",True)),
         d.get("audience","all"), sent))

    # Create notifications for all families
    if class_id:
        families = db.execute("""SELECT DISTINCT sf.family_id FROM student_family sf
                                 JOIN students s ON sf.student_id=s.id WHERE s.class_id=?""",
                              (class_id,)).fetchall()
        for fam in families:
            db.execute("""INSERT INTO notifications(id,user_id,title,body,type,ref_id)
                          VALUES(?,?,?,?,?,?)""",
                (str(uuid.uuid4()), fam["family_id"],
                 d.get("subject",""), d.get("body","")[:80],
                 "announcement", ann_id))
    db.commit()
    return jsonify({"announcement_id": ann_id, "sent_count": sent}), 201

@app.route("/api/announcements/<ann_id>/read", methods=["POST"])
@require_auth
def mark_announcement_read(ann_id):
    db = get_db()
    db.execute("""INSERT OR IGNORE INTO announcement_reads(announcement_id,user_id) VALUES(?,?)""",
               (ann_id, g.user_id))
    db.execute("UPDATE announcements SET read_count=read_count+1 WHERE id=?", (ann_id,))
    db.commit()
    return jsonify({"ok": True})

# ─── ATTENDANCE ROUTES ────────────────────────────────────────────────────────
@app.route("/api/attendance", methods=["GET"])
@require_auth
def get_attendance():
    db = get_db()
    date = request.args.get("date", datetime.date.today().isoformat())
    class_id = request.args.get("class_id")

    if g.role == "teacher":
        if not class_id:
            cls = db.execute("SELECT id FROM classes WHERE teacher_id=? LIMIT 1", (g.user_id,)).fetchone()
            class_id = cls["id"] if cls else None
        rows = db.execute("""
            SELECT s.id AS student_id, s.first_name, s.last_name, s.grade,
                   a.status, a.note, a.date, a.notified,
                   u.first_name||' '||u.last_name AS family_name,
                   u.language AS family_lang
            FROM students s
            LEFT JOIN attendance a ON a.student_id=s.id AND a.date=?
            LEFT JOIN student_family sf ON sf.student_id=s.id AND sf.is_primary=1
            LEFT JOIN users u ON u.id=sf.family_id
            WHERE s.class_id=?
            ORDER BY s.last_name, s.first_name""", (date, class_id)).fetchall()
    else:
        rows = db.execute("""
            SELECT a.*, s.first_name, s.last_name
            FROM attendance a JOIN students s ON a.student_id=s.id
            JOIN student_family sf ON sf.student_id=s.id
            WHERE sf.family_id=? AND a.date BETWEEN date(?,'-30 days') AND ?
            ORDER BY a.date DESC""", (g.user_id, date, date)).fetchall()
    return jsonify({"attendance": [dict(r) for r in rows], "date": date})

@app.route("/api/attendance", methods=["POST"])
@require_auth
def record_attendance():
    if g.role not in ("teacher","admin"):
        return jsonify({"error": "Forbidden"}), 403
    d  = request.json or {}
    db = get_db()
    records = d.get("records", [])  # [{student_id, status, note}]
    date    = d.get("date", datetime.date.today().isoformat())

    saved = 0
    for rec in records:
        sid    = rec.get("student_id")
        status = rec.get("status","present")
        note   = rec.get("note","")
        if not sid:
            continue
        db.execute("""INSERT INTO attendance(id,student_id,class_id,date,status,note)
                      VALUES(?,?,?,?,?,?)
                      ON CONFLICT(student_id,date) DO UPDATE SET status=excluded.status, note=excluded.note""",
            (str(uuid.uuid4()), sid, d.get("class_id"), date, status, note))
        saved += 1

        # Auto-notify family if absent
        if status == "absent":
            sf = db.execute("""SELECT sf.family_id FROM student_family sf WHERE sf.student_id=? AND sf.is_primary=1""", (sid,)).fetchone()
            stu = db.execute("SELECT first_name, last_name FROM students WHERE id=?", (sid,)).fetchone()
            if sf and stu:
                db.execute("""INSERT OR IGNORE INTO notifications(id,user_id,title,body,type,ref_id)
                              VALUES(?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), sf["family_id"],
                     f"Attendance Alert: {stu['first_name']} {stu['last_name']}",
                     f"{stu['first_name']} was marked absent on {date}. Please contact the school if this is an error.",
                     "attendance", sid))
    db.commit()
    return jsonify({"saved": saved})

@app.route("/api/attendance/stats", methods=["GET"])
@require_auth
def attendance_stats():
    db = get_db()
    if g.role == "teacher":
        cls = db.execute("SELECT id FROM classes WHERE teacher_id=? LIMIT 1", (g.user_id,)).fetchone()
        if not cls:
            return jsonify({"stats": []})
        rows = db.execute("""
            SELECT s.id, s.first_name, s.last_name,
                   COUNT(CASE WHEN a.status='present' THEN 1 END) AS present_days,
                   COUNT(CASE WHEN a.status='absent'  THEN 1 END) AS absent_days,
                   COUNT(CASE WHEN a.status='late'    THEN 1 END) AS late_days,
                   COUNT(a.id) AS total_days,
                   ROUND(100.0*COUNT(CASE WHEN a.status='present' THEN 1 END)/MAX(COUNT(a.id),1),1) AS pct
            FROM students s
            LEFT JOIN attendance a ON a.student_id=s.id AND a.date >= date('now','-30 days')
            WHERE s.class_id=?
            GROUP BY s.id ORDER BY s.last_name""", (cls["id"],)).fetchall()
    else:
        rows = db.execute("""
            SELECT s.id, s.first_name, s.last_name,
                   COUNT(CASE WHEN a.status='present' THEN 1 END) AS present_days,
                   COUNT(CASE WHEN a.status='absent'  THEN 1 END) AS absent_days,
                   COUNT(a.id) AS total_days,
                   ROUND(100.0*COUNT(CASE WHEN a.status='present' THEN 1 END)/MAX(COUNT(a.id),1),1) AS pct
            FROM students s
            JOIN student_family sf ON sf.student_id=s.id
            LEFT JOIN attendance a ON a.student_id=s.id AND a.date >= date('now','-30 days')
            WHERE sf.family_id=?
            GROUP BY s.id""", (g.user_id,)).fetchall()
    return jsonify({"stats": [dict(r) for r in rows]})

# ─── NOTIFICATIONS ────────────────────────────────────────────────────────────
@app.route("/api/notifications", methods=["GET"])
@require_auth
def list_notifications():
    db = get_db()
    rows = db.execute("""SELECT * FROM notifications WHERE user_id=?
                         ORDER BY created_at DESC LIMIT 50""", (g.user_id,)).fetchall()
    unread = db.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0",
                        (g.user_id,)).fetchone()[0]
    return jsonify({"notifications": [dict(r) for r in rows], "unread": unread})

@app.route("/api/notifications/read-all", methods=["POST"])
@require_auth
def read_all_notifications():
    db = get_db()
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (g.user_id,))
    db.commit()
    return jsonify({"ok": True})

# ─── DASHBOARD STATS ─────────────────────────────────────────────────────────
@app.route("/api/dashboard", methods=["GET"])
@require_auth
def dashboard():
    db = get_db()
    if g.role in ("teacher","admin"):
        cls = db.execute("SELECT id FROM classes WHERE teacher_id=? LIMIT 1", (g.user_id,)).fetchone()
        class_id = cls["id"] if cls else None

        total_students = db.execute("SELECT COUNT(*) FROM students WHERE class_id=?",
                                    (class_id,)).fetchone()[0] if class_id else 0
        families_connected = db.execute("""SELECT COUNT(DISTINCT sf.family_id)
                                           FROM student_family sf JOIN students s ON sf.student_id=s.id
                                           WHERE s.class_id=?""", (class_id,)).fetchone()[0] if class_id else 0
        unread_msgs = db.execute("""SELECT COUNT(*) FROM messages m
                                    JOIN conversations c ON m.conversation_id=c.id
                                    WHERE c.teacher_id=? AND m.sender_id!=? AND m.is_read=0""",
                                 (g.user_id, g.user_id)).fetchone()[0]
        today = datetime.date.today().isoformat()
        today_present = db.execute("""SELECT COUNT(*) FROM attendance WHERE class_id=? AND date=? AND status='present'""",
                                   (class_id, today)).fetchone()[0] if class_id else 0
        today_absent  = db.execute("""SELECT COUNT(*) FROM attendance WHERE class_id=? AND date=? AND status='absent'""",
                                   (class_id, today)).fetchone()[0] if class_id else 0
        attendance_pct = round(100 * today_present / max(total_students, 1), 1)

        langs = db.execute("""SELECT u.language, COUNT(*) AS cnt
                               FROM users u JOIN student_family sf ON u.id=sf.family_id
                               JOIN students s ON sf.student_id=s.id
                               WHERE s.class_id=?
                               GROUP BY u.language ORDER BY cnt DESC""",
                           (class_id,)).fetchall() if class_id else []

        recent_msgs = db.execute("""
            SELECT m.body, m.sent_at, u.first_name||' '||u.last_name AS sender_name,
                   fu.first_name||' '||fu.last_name AS family_name, fu.language, m.is_read,
                   c.id AS conversation_id
            FROM messages m
            JOIN conversations c ON m.conversation_id=c.id
            JOIN users u ON m.sender_id=u.id
            JOIN users fu ON c.family_id=fu.id
            WHERE c.teacher_id=? AND m.sender_id!=?
            ORDER BY m.sent_at DESC LIMIT 8""", (g.user_id, g.user_id)).fetchall()

        return jsonify({
            "role": g.role,
            "total_students": total_students,
            "families_connected": families_connected,
            "unread_messages": unread_msgs,
            "attendance_today": {"present": today_present, "absent": today_absent, "pct": attendance_pct},
            "active_languages": [dict(l) for l in langs],
            "recent_messages": [dict(m) for m in recent_msgs],
        })
    else:
        # Family dashboard
        students = db.execute("""SELECT s.* FROM students s
                                 JOIN student_family sf ON sf.student_id=s.id
                                 WHERE sf.family_id=?""", (g.user_id,)).fetchall()
        unread = db.execute("""SELECT COUNT(*) FROM messages m
                                JOIN conversations c ON m.conversation_id=c.id
                                WHERE c.family_id=? AND m.sender_id!=? AND m.is_read=0""",
                            (g.user_id, g.user_id)).fetchone()[0]
        recent_att = db.execute("""SELECT a.*, s.first_name, s.last_name
                                   FROM attendance a JOIN students s ON a.student_id=s.id
                                   JOIN student_family sf ON sf.student_id=s.id
                                   WHERE sf.family_id=? ORDER BY a.date DESC LIMIT 10""",
                                (g.user_id,)).fetchall()
        return jsonify({
            "role": "family",
            "students": [dict(s) for s in students],
            "unread_messages": unread,
            "recent_attendance": [dict(a) for a in recent_att],
        })

# ─── USERS (admin only) ───────────────────────────────────────────────────────
@app.route("/api/users", methods=["GET"])
@require_auth
def list_users():
    if g.role not in ("admin","district_admin"):
        return jsonify({"error":"Forbidden"}), 403
    db = get_db()
    school_id = db.execute("SELECT school_id FROM users WHERE id=?", (g.user_id,)).fetchone()["school_id"]
    rows = db.execute("""SELECT id,email,first_name,last_name,role,language,phone,created_at,last_seen,is_active
                         FROM users WHERE school_id=? ORDER BY last_name,first_name""", (school_id,)).fetchall()
    return jsonify({"users": [dict(r) for r in rows]})

# ─── HEALTH ───────────────────────────────────────────────────────────────────
@app.route("/api/health")
def health():
    return jsonify({"status":"ok","version":"1.0.0","timestamp": datetime.datetime.utcnow().isoformat()})

# ─── RUN ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    print("\n" + "="*60)
    print("  OpenDesk Server Starting")
    print("="*60)
    print("  URL:      http://localhost:5000")
    print("  Demo teacher: teacher@opendesk.demo / Demo1234!")
    print("  Demo admin:   admin@opendesk.demo   / Demo1234!")
    print("  Demo family:  magonzalez@email.com  / Demo1234!")
    print("="*60 + "\n")
    app.run(debug=False, host="0.0.0.0", port=5000, threaded=True)
