import os, re, secrets, sqlite3
from pathlib import Path
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.getenv("PORTAL_SECRET") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
    MAX_CONTENT_LENGTH=1024 * 1024
)
DATABASE = os.getenv("PORTAL_DB_PATH") or ("/tmp/aga_portal.sqlite3" if os.getenv("RENDER") else str(Path(__file__).with_name("aga_portal.sqlite3")))
ready = False

def connect():
    c = sqlite3.connect(DATABASE, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def setup():
    global ready
    if ready: return
    Path(DATABASE).parent.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student' CHECK(role IN ('student','teacher','admin')),
            active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL,
            teacher_id INTEGER REFERENCES users(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS enrolments (
            student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
            grade INTEGER CHECK(grade BETWEEN 0 AND 100),
            attendance INTEGER CHECK(attendance BETWEEN 0 AND 100),
            PRIMARY KEY(student_id, course_id)
        );
        CREATE TABLE IF NOT EXISTS notices (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('announcement','assignment')),
            course_id INTEGER REFERENCES courses(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            password = os.getenv("PORTAL_ADMIN_PASSWORD")
            if not password and os.getenv("RENDER"):
                raise RuntimeError("PORTAL_ADMIN_PASSWORD environment variable is required for public deployment")
            c.execute("INSERT INTO users(name,username,password_hash,role,active) VALUES(?,?,?,?,1)",
                      ("Portal Administrator","admin",generate_password_hash(password or "12345"),"admin"))
        if not c.execute("SELECT 1 FROM courses").fetchone():
            c.executemany("INSERT INTO courses(title) VALUES(?)", [("Web Programming",),("Data Science",),("Database Systems",)])
        if not c.execute("SELECT 1 FROM notices").fetchone():
            c.execute("INSERT INTO notices(title,body,kind) VALUES(?,?,?)", ("Welcome to Aga Portal","Academic announcements and assignments will appear here.", "announcement"))
    ready = True

@app.before_request
def guard():
    setup()
    session.setdefault("csrf", secrets.token_hex(24))
    if request.method == "POST" and not secrets.compare_digest(
        request.form.get("csrf", ""), session.get("csrf", "")):
        abort(403)

def current_user():
    uid = session.get("uid")
    if not uid: return None
    with connect() as c:
        u = c.execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone()
    if not u: session.pop("uid", None)
    return u

def require_login(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user(): return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapper

@app.get("/")
def index():
    return redirect(url_for("dashboard" if current_user() else "login"))

@app.route("/login", methods=["GET","POST"])
def login():
    if current_user(): return redirect(url_for("dashboard"))
    if request.method == "POST":
        username = request.form.get("username","").strip().lower()[:40]
        password = request.form.get("password","")
        with connect() as c:
            u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u and check_password_hash(u["password_hash"], password):
            if not u["active"]:
                flash("Your account is waiting for administrator approval.", "warning")
            else:
                session.clear()
                session["uid"] = u["id"]
                session["csrf"] = secrets.token_hex(24)
                return redirect(url_for("dashboard"))
        else:
            flash("Incorrect username or password.", "error")
    return render_template("index.html", page="login", user=None)

@app.route("/signup", methods=["GET","POST"])
def signup():
    if request.method == "POST":
        name = request.form.get("name","").strip()
        username = request.form.get("username","").strip().lower()
        password = request.form.get("password","")
        if not 2 <= len(name) <= 80 or not re.fullmatch(r"[a-z0-9_]{3,24}", username) or len(password)<8 or len(password)>128:
            flash("Enter a full name, a valid username and a password of at least 8 characters.", "error")
        else:
            try:
                with connect() as c:
                    c.execute("INSERT INTO users(name,username,password_hash,role,active) VALUES(?,?,?,'student',0)",
                              (name, username, generate_password_hash(password)))
                flash("Registration received. Your account appears in the admin dashboard for approval.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("This username is already registered.", "error")
    return render_template("index.html", page="signup", user=None)

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/dashboard")
@require_login
def dashboard():
    user = current_user()
    with connect() as c:
        users = c.execute("SELECT id,name,username,role,active,created_at FROM users ORDER BY id DESC").fetchall() if user["role"] == "admin" else []
        students = c.execute("SELECT id,name FROM users WHERE role='student' AND active=1 ORDER BY name").fetchall() if user["role"] != "student" else []
        teachers = c.execute("SELECT id,name FROM users WHERE role='teacher' AND active=1 ORDER BY name").fetchall() if user["role"] == "admin" else []
        if user["role"] == "admin":
            courses = c.execute("SELECT courses.*,users.name AS teacher FROM courses LEFT JOIN users ON users.id=courses.teacher_id ORDER BY courses.id DESC").fetchall()
        elif user["role"] == "teacher":
            courses = c.execute("SELECT courses.*, users.name AS teacher FROM courses LEFT JOIN users ON users.id=courses.teacher_id WHERE courses.teacher_id=? ORDER BY courses.id DESC", (user["id"],)).fetchall()
        else:
            courses = c.execute("SELECT courses.*,users.name AS teacher FROM courses JOIN enrolments ON enrolments.course_id=courses.id LEFT JOIN users ON users.id=courses.teacher_id WHERE enrolments.student_id=? ORDER BY courses.id DESC", (user["id"],)).fetchall()
        ids = [x["id"] for x in courses]
        if user["role"] == "admin":
            records = c.execute("""SELECT e.*, u.name AS student_name, courses.title AS course_title FROM enrolments e JOIN users u ON u.id=e.student_id JOIN courses ON courses.id=e.course_id ORDER BY courses.id DESC""").fetchall()
            notices = c.execute("SELECT * FROM notices ORDER BY id DESC").fetchall()
        elif user["role"] == "teacher":
            records = c.execute("""SELECT e.*,u.name AS student_name,courses.title AS course_title FROM enrolments e JOIN users u ON u.id=e.student_id JOIN courses ON courses.id=e.course_id WHERE courses.teacher_id=? ORDER BY courses.id DESC""",(user["id"],)).fetchall()
            notices = c.execute("SELECT notices.* FROM notices LEFT JOIN courses ON courses.id=notices.course_id WHERE notices.course_id IS NULL OR courses.teacher_id=? ORDER BY notices.id DESC",(user["id"],)).fetchall()
        else:
            records = c.execute("""SELECT e.*,u.name AS student_name,courses.title AS course_title FROM enrolments e JOIN users u ON u.id=e.student_id JOIN courses ON courses.id=e.course_id WHERE e.student_id=? ORDER BY courses.id DESC""",(user["id"],)).fetchall()
            notices = c.execute("""SELECT DISTINCT notices.* FROM notices LEFT JOIN enrolments e ON e.course_id=notices.course_id AND e.student_id=? WHERE notices.course_id IS NULL OR e.student_id IS NOT NULL ORDER BY notices.id DESC""",(user["id"],)).fetchall()
    return render_template("index.html", page="dashboard", user=user, users=users, students=students, teachers=teachers, courses=courses, records=records, notices=notices,
                           pending=sum(not u["active"] for u in users))

@app.post("/action")
@require_login
def action():
    u = current_user()
    role = u["role"]
    op = request.form.get("operation","")
    try:
        with connect() as c:
            if op == "status" and role == "admin":
                uid = int(request.form["user_id"])
                if uid == u["id"]: abort(403)
                c.execute("UPDATE users SET active=? WHERE id=?", (int(request.form["active"]=="1"), uid))
            elif op == "role" and role == "admin":
                uid = int(request.form["user_id"])
                newrole = request.form["role"]
                if uid == u["id"] or newrole not in ("admin","teacher","student"): abort(403)
                c.execute("UPDATE users SET role=? WHERE id=?", (newrole, uid))
            elif op == "course" and role == "admin":
                title = request.form.get("title","").strip()[:100]
                teacher = request.form.get("teacher_id") or None
                if not title: raise ValueError()
                if teacher and not c.execute("SELECT 1 FROM users WHERE id=? AND role='teacher' AND active=1",(teacher,)).fetchone(): raise ValueError()
                c.execute("INSERT INTO courses(title,teacher_id) VALUES(?,?)",(title,teacher))
            elif op == "enrol" and role == "admin":
                sid,cid=int(request.form["student_id"]),int(request.form["course_id"])
                if not c.execute("SELECT 1 FROM users WHERE id=? AND role='student' AND active=1",(sid,)).fetchone(): raise ValueError()
                c.execute("INSERT OR IGNORE INTO enrolments(student_id,course_id) VALUES(?,?)",(sid,cid))
            elif op == "mark" and role in ("admin","teacher"):
                sid,cid=int(request.form["student_id"]),int(request.form["course_id"])
                grade,attendance = int(request.form["grade"]),int(request.form["attendance"])
                if grade not in range(101) or attendance not in range(101): raise ValueError()
                if role == "teacher" and not c.execute("SELECT 1 FROM courses WHERE id=? AND teacher_id=?",(cid,u["id"])).fetchone(): abort(403)
                if not c.execute("SELECT 1 FROM enrolments WHERE student_id=? AND course_id=?",(sid,cid)).fetchone(): raise ValueError()
                c.execute("UPDATE enrolments SET grade=?,attendance=? WHERE student_id=? AND course_id=?",(grade,attendance,sid,cid))
            elif op == "notice" and role in ("admin","teacher"):
                title = request.form.get("title","").strip()[:120]
                body = request.form.get("body","").strip()[:2000]
                kind = request.form.get("kind","")
                cid = request.form.get("course_id") or None
                if not title or not body or kind not in ("announcement","assignment"): raise ValueError()
                if role == "teacher" and (not cid or not c.execute("SELECT 1 FROM courses WHERE id=? AND teacher_id=?",(cid,u["id"])).fetchone()): abort(403)
                c.execute("INSERT INTO notices(title,body,kind,course_id) VALUES(?,?,?,?)",(title,body,kind,cid))
            elif op == "password":
                old, new = request.form.get("old",""),request.form.get("new","")
                if len(new)<10 or not check_password_hash(u["password_hash"],old): raise ValueError()
                c.execute("UPDATE users SET password_hash=? WHERE id=?",(generate_password_hash(new),u["id"]))
            else: abort(403)
        flash("Changes saved successfully.", "success")
    except (ValueError,KeyError,sqlite3.IntegrityError):
        flash("Could not save. Please check the form values.", "error")
    return redirect(url_for("dashboard"))

@app.get("/healthz")
def health():
    with connect() as c: c.execute("SELECT 1")
    return jsonify(status="ok")

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT","8000")))
