import os, re, secrets
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text, UniqueConstraint
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("PORTAL_SECRET") or secrets.token_hex(32)
url = os.environ.get("DATABASE_URL", "sqlite:///aga_demo.db")
if url.startswith("postgres://"): url = "postgresql://" + url[len("postgres://"):]
if url.startswith("postgresql://"): url = "postgresql+psycopg://" + url[len("postgresql://"):]
app.config.update(SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_TRACK_MODIFICATIONS=False, SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")), MAX_CONTENT_LENGTH=100000)
db = SQLAlchemy(app)
DEPARTMENTS = {
 "Computer Department":["First Stage","Second Stage","Third Stage"],
 "Network Department":["Fourth Stage","Fifth Stage"],
 "Programming Department":["Fourth Stage","Fifth Stage"],
 "Artificial Intelligence Department":["First Stage","Second Stage"],
 "Accounting and Management Department":["First Stage","Second Stage"]}
YEARS=["2026-2027","2025-2026","2024-2025","2023-2024"]
DAYS=["Sunday","Monday","Tuesday","Wednesday","Thursday"]
def valid_dept(d,s): return d in DEPARTMENTS and s in DEPARTMENTS.get(d,[])
def grade_word(n):
 return "Excellent" if n>=90 else "Very Good" if n>=80 else "Good" if n>=70 else "Medium" if n>=50 else "Fail"

class User(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 name=db.Column(db.String(100),nullable=False)
 username=db.Column(db.String(32),unique=True,nullable=False,index=True)
 password_hash=db.Column(db.String(300),nullable=False)
 role=db.Column(db.String(12),nullable=False,default="student")
 department=db.Column(db.String(90),default="")
 stage=db.Column(db.String(30),default="")
 active=db.Column(db.Boolean,default=False,nullable=False)
 payment_hold=db.Column(db.Boolean,default=False,nullable=False)
 email=db.Column(db.String(150),default="")
 phone=db.Column(db.String(40),default="")
 address=db.Column(db.String(250),default="")
 emergency_name=db.Column(db.String(90),default="")
 emergency_phone=db.Column(db.String(40),default="")
 created=db.Column(db.DateTime,server_default=db.func.now())

class Course(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 code=db.Column(db.String(20),unique=True,index=True)
 title=db.Column(db.String(140),nullable=False)
 teacher_id=db.Column(db.Integer,db.ForeignKey("user.id"))
 department=db.Column(db.String(90),nullable=False)
 stage=db.Column(db.String(30),nullable=False)
 semester=db.Column(db.String(24),default="Fall Semester")
 teacher=db.relationship("User",foreign_keys=[teacher_id])

class Enrollment(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 student_id=db.Column(db.Integer,db.ForeignKey("user.id"),nullable=False)
 course_id=db.Column(db.Integer,db.ForeignKey("course.id"),nullable=False)
 __table_args__=(UniqueConstraint("student_id","course_id"),)
 student=db.relationship("User",foreign_keys=[student_id])
 course=db.relationship("Course")

class Mark(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 enrollment_id=db.Column(db.Integer,db.ForeignKey("enrollment.id"),unique=True,nullable=False)
 final=db.Column(db.Integer,default=0)
 midterm=db.Column(db.Integer,default=0)
 attendance=db.Column(db.Integer,default=0)
 assignment=db.Column(db.Integer,default=0)
 activity=db.Column(db.Integer,default=0)
 status=db.Column(db.String(12),default="pending")
 updated=db.Column(db.DateTime,onupdate=db.func.now(),server_default=db.func.now())
 enrollment=db.relationship("Enrollment")
 @property
 def total(self): return sum([self.final or 0,self.midterm or 0,self.attendance or 0,self.assignment or 0,self.activity or 0])
 @property
 def label(self): return grade_word(self.total)

class Roll(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 enrollment_id=db.Column(db.Integer,db.ForeignKey("enrollment.id"),nullable=False)
 day=db.Column(db.String(15),nullable=False)
 state=db.Column(db.String(12),nullable=False)
 status=db.Column(db.String(12),default="pending")
 __table_args__=(UniqueConstraint("enrollment_id","day"),)
 enrollment=db.relationship("Enrollment")

class Post(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 kind=db.Column(db.String(16),nullable=False)
 title=db.Column(db.String(120),nullable=False)
 body=db.Column(db.String(3000),nullable=False)
 course_id=db.Column(db.Integer,db.ForeignKey("course.id"))
 created_by=db.Column(db.Integer,db.ForeignKey("user.id"))
 due=db.Column(db.String(15),default="")
 status=db.Column(db.String(12),default="pending")
 course=db.relationship("Course")
 author=db.relationship("User")

class Payment(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 student_id=db.Column(db.Integer,db.ForeignKey("user.id"))
 year=db.Column(db.String(12))
 semester=db.Column(db.String(24))
 due=db.Column(db.Integer,default=0)
 paid=db.Column(db.Integer,default=0)
 note=db.Column(db.String(250),default="")
 student=db.relationship("User")

class Schedule(db.Model):
 id=db.Column(db.Integer,primary_key=True)
 course_id=db.Column(db.Integer,db.ForeignKey("course.id"))
 weekday=db.Column(db.String(12))
 start=db.Column(db.String(6))
 end=db.Column(db.String(6))
 room=db.Column(db.String(60))
 semester=db.Column(db.String(24),default="Fall Semester")
 course=db.relationship("Course")

def initial_setup():
 with app.app_context():
  db.create_all()
  if not User.query.filter_by(role="admin").first():
   pwd=os.environ.get("PORTAL_ADMIN_PASSWORD")
   if not pwd and os.environ.get("RENDER"): raise RuntimeError("Set PORTAL_ADMIN_PASSWORD for public hosting.")
   db.session.add(User(name="Portal Administrator",username="admin",password_hash=generate_password_hash(pwd or "12345"),role="admin",active=True))
   db.session.commit()
initial_setup()

@app.before_request
def security():
 if "csrf" not in session: session["csrf"]=secrets.token_hex(24)
 if request.method=="POST" and not secrets.compare_digest(request.form.get("csrf",""),session["csrf"]): abort(403)

def user():
 uid=session.get("uid")
 u=db.session.get(User,uid) if uid else None
 if not u or not u.active:
  session.pop("uid",None); return None
 return u

def logged(fn):
 @wraps(fn)
 def wrap(*a,**kw):
  u=user()
  if not u:return redirect("/login")
  if u.role=="student" and u.payment_hold and request.path not in ("/hold","/logout"):
   return redirect("/hold")
  return fn(*a,**kw)
 return wrap

def fail(s): flash(s,"error")
def ok(s): flash(s,"success")
def owncourse(u,c): return u.role=="admin" or (u.role=="teacher" and c.teacher_id==u.id)
def enroll_matching(student):
 courses=Course.query.filter_by(department=student.department,stage=student.stage).all()
 for course in courses:
  if not Enrollment.query.filter_by(student_id=student.id,course_id=course.id).first():
   db.session.add(Enrollment(student_id=student.id,course_id=course.id))
def assign_matching(course):
 students=User.query.filter_by(role="student",department=course.department,stage=course.stage,active=True).all()
 for s in students:
  if not Enrollment.query.filter_by(student_id=s.id,course_id=course.id).first():
   db.session.add(Enrollment(student_id=s.id,course_id=course.id))

@app.get("/")
def root(): return redirect("/dashboard" if user() else "/login")

@app.route("/login",methods=["GET","POST"])
def login():
 if user():return redirect("/dashboard")
 if request.method=="POST":
  uname=request.form.get("username","").strip().lower()
  found=User.query.filter_by(username=uname).first()
  if found and check_password_hash(found.password_hash,request.form.get("password","")):
   if not found.active:fail("Account awaiting approval or disabled.")
   else:
    session.clear();session["uid"]=found.id;session["csrf"]=secrets.token_hex(24)
    return redirect("/hold" if found.role=="student" and found.payment_hold else "/dashboard")
  else:fail("Incorrect username or password.")
 return render_template("portal.html",mode="login",me=None,departments=DEPARTMENTS)

@app.route("/signup",methods=["GET","POST"])
def signup():
 if request.method=="POST":
  name=request.form.get("name","").strip()
  uname=request.form.get("username","").strip().lower()
  pwd=request.form.get("password","")
  dept=request.form.get("department","");stage=request.form.get("stage","")
  if not 2<=len(name)<=90 or not re.fullmatch(r"[a-z0-9_]{3,24}",uname) or not 8<=len(pwd)<=128 or not valid_dept(dept,stage):
   fail("Check your full name, username, password, department and stage.")
  elif User.query.filter_by(username=uname).first():fail("Username already registered.")
  else:
   db.session.add(User(name=name,username=uname,password_hash=generate_password_hash(pwd),role="student",department=dept,stage=stage,active=False))
   db.session.commit()
   ok("Registration saved. An administrator must approve the account.")
   return redirect("/login")
 return render_template("portal.html",mode="signup",me=None,departments=DEPARTMENTS)

@app.post("/logout")
def logout():
 session.clear();return redirect("/login")

@app.get("/hold")
@logged
def hold():
 me=user()
 if not me.payment_hold or me.role!="student":return redirect("/dashboard")
 return render_template("portal.html",mode="hold",me=me)

@app.get("/dashboard")
@app.get("/dashboard/<section>")
@logged
def dashboard(section="overview"):
 me=user()
 if section not in ["overview","users","lectures","grades","attendance","assignments","announcements","approvals","schedule","profile","payments","modules","results","years","account","student-info"]:abort(404)
 if me.role=="student" and section in ("users","approvals"):abort(403)
 if me.role=="teacher" and section in ("users","approvals","payments"):abort(403)
 if me.role=="admin": courses=Course.query.order_by(Course.id.desc()).all()
 elif me.role=="teacher": courses=Course.query.filter_by(teacher_id=me.id).order_by(Course.id.desc()).all()
 else: courses=[e.course for e in Enrollment.query.filter_by(student_id=me.id).all()]
 courseids=[c.id for c in courses]
 if me.role=="admin": ens=Enrollment.query.order_by(Enrollment.id.desc()).all()
 elif me.role=="teacher": ens=Enrollment.query.filter(Enrollment.course_id.in_(courseids)).order_by(Enrollment.id.desc()).all() if courseids else []
 else: ens=Enrollment.query.filter_by(student_id=me.id).all()
 ensids=[e.id for e in ens]
 if me.role=="student":
  marks=Mark.query.filter(Mark.enrollment_id.in_(ensids),Mark.status=="approved").all() if ensids else []
  rolls=Roll.query.filter(Roll.enrollment_id.in_(ensids),Roll.status=="approved").all() if ensids else []
 else:
  marks=Mark.query.filter(Mark.enrollment_id.in_(ensids)).all() if ensids else []
  rolls=Roll.query.filter(Roll.enrollment_id.in_(ensids)).all() if ensids else []
 if me.role=="admin":posts=Post.query.order_by(Post.id.desc()).all()
 else:
  posts=Post.query.filter((Post.course_id.is_(None))|(Post.course_id.in_(courseids)),Post.status=="approved").order_by(Post.id.desc()).all() if courseids else Post.query.filter_by(course_id=None,status="approved").order_by(Post.id.desc()).all()
 schedules=Schedule.query.filter(Schedule.course_id.in_(courseids)).all() if courseids else []
 users=User.query.order_by(User.id.desc()).all() if me.role=="admin" else []
 students=User.query.filter_by(role="student",active=True).order_by(User.name).all() if me.role=="admin" else []
 teachers=User.query.filter_by(role="teacher",active=True).order_by(User.name).all() if me.role=="admin" else []
 payments=Payment.query.order_by(Payment.id.desc()).all() if me.role=="admin" else Payment.query.filter_by(student_id=me.id).order_by(Payment.id.desc()).all() if me.role=="student" else []
 return render_template("portal.html",mode="dashboard",me=me,section=section,users=users,courses=courses,ens=ens,marks=marks,rolls=rolls,posts=posts,schedules=schedules,students=students,teachers=teachers,payments=payments,departments=DEPARTMENTS,days=DAYS,years=YEARS,pending=sum(not u.active for u in users),pending_posts=Post.query.filter_by(status="pending").count() if me.role=="admin" else 0)

@app.post("/action")
@logged
def action():
 me=user(); op=request.form.get("op","")
 try:
  if op=="account-status" and me.role=="admin":
   target=db.session.get(User,int(request.form["id"]))
   if not target or target.id==me.id:abort(403)
   target.active=request.form.get("status")=="approve"
   if target.active and target.role=="student":enroll_matching(target)
  elif op=="payment-hold" and me.role=="admin":
   target=db.session.get(User,int(request.form["id"]))
   if not target or target.role!="student":abort(403)
   target.payment_hold=request.form.get("hold")=="1"
  elif op=="create-teacher" and me.role=="admin":
   name=request.form["name"].strip();username=request.form["username"].strip().lower();pwd=request.form["password"];title=request.form["title"].strip()
   dept=request.form["department"];stage=request.form["stage"]
   if not 2<=len(name)<=90 or not re.fullmatch(r"[a-z0-9_]{3,24}",username) or len(pwd)<10 or not title or not valid_dept(dept,stage) or User.query.filter_by(username=username).first():raise ValueError()
   teacher=User(name=name,username=username,password_hash=generate_password_hash(pwd),role="teacher",department=dept,stage=stage,active=True)
   db.session.add(teacher);db.session.flush()
   c=Course(title=title[:140],teacher_id=teacher.id,department=dept,stage=stage)
   db.session.add(c);db.session.flush();c.code="AGA-"+str(c.id).zfill(5)
   assign_matching(c)
  elif op=="create-course" and me.role=="admin":
   title=request.form["title"].strip();dept=request.form["department"];stage=request.form["stage"];tid=int(request.form["teacher_id"])
   teacher=db.session.get(User,tid)
   if not title or not valid_dept(dept,stage) or not teacher or teacher.role!="teacher":raise ValueError()
   c=Course(title=title[:140],department=dept,stage=stage,teacher_id=tid)
   db.session.add(c);db.session.flush();c.code="AGA-"+str(c.id).zfill(5)
   assign_matching(c)
  elif op=="save-marks" and me.role in ("admin","teacher"):
   enrollment=db.session.get(Enrollment,int(request.form["enrollment_id"]))
   if not enrollment or not owncourse(me,enrollment.course):abort(403)
   values={}
   for key,maximum in [("final",60),("midterm",25),("attendance",5),("assignment",5),("activity",5)]:
    n=int(request.form.get(key,"0"))
    if not 0<=n<=maximum:raise ValueError()
    values[key]=n
   m=Mark.query.filter_by(enrollment_id=enrollment.id).first()
   if not m:m=Mark(enrollment_id=enrollment.id);db.session.add(m)
   for k,v in values.items():setattr(m,k,v)
   m.status="approved" if me.role=="admin" else "pending"
  elif op=="roll" and me.role in ("admin","teacher"):
   enrollment=db.session.get(Enrollment,int(request.form["enrollment_id"]))
   if not enrollment or not owncourse(me,enrollment.course):abort(403)
   day=request.form.get("date","");state=request.form.get("state","")
   if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day) or state not in ("present","absent","late"):raise ValueError()
   row=Roll.query.filter_by(enrollment_id=enrollment.id,day=day).first()
   if not row:row=Roll(enrollment_id=enrollment.id,day=day);db.session.add(row)
   row.state=state;row.status="approved" if me.role=="admin" else "pending"
  elif op=="publish" and me.role in ("admin","teacher"):
   title=request.form.get("title","").strip();body=request.form.get("body","").strip()
   kind=request.form.get("kind","");cid=int(request.form.get("course_id") or "0")
   course=db.session.get(Course,cid) if cid else None
   if not title or not body or kind not in ("assignment","announcement") or len(body)>3000:raise ValueError()
   if me.role=="teacher" and (not course or not owncourse(me,course)):abort(403)
   db.session.add(Post(title=title[:120],body=body,kind=kind,course_id=cid or None,created_by=me.id,due=request.form.get("due","")[:15],status="approved" if me.role=="admin" else "pending"))
  elif op=="review" and me.role=="admin":
   kind=request.form.get("kind","");rid=int(request.form["id"]);approved=request.form.get("decision")=="approved"
   model={"mark":Mark,"roll":Roll,"post":Post}.get(kind)
   if not model:raise ValueError()
   item=db.session.get(model,rid)
   if not item:raise ValueError()
   item.status="approved" if approved else "rejected"
  elif op=="payment" and me.role=="admin":
   sid=int(request.form["student_id"]);year=request.form.get("year","2026-2027")
   due=int(request.form["due"]);paid=int(request.form["paid"])
   if due<0 or paid<0 or not User.query.filter_by(id=sid,role="student").first() or year not in YEARS:raise ValueError()
   db.session.add(Payment(student_id=sid,year=year,semester=request.form.get("semester","Fall Semester"),due=due,paid=paid,note=request.form.get("note","")[:250]))
  elif op=="schedule" and me.role=="admin":
   cid=int(request.form["course_id"]);day=request.form["weekday"]
   if not db.session.get(Course,cid) or day not in DAYS:raise ValueError()
   db.session.add(Schedule(course_id=cid,weekday=day,start=request.form.get("start","")[:6],end=request.form.get("end","")[:6],room=request.form.get("room","")[:60]))
  elif op=="profile":
   me.name=request.form.get("name",me.name).strip()[:100]
   me.email=request.form.get("email","")[:150];me.phone=request.form.get("phone","")[:40]
   me.address=request.form.get("address","")[:250]
   me.emergency_name=request.form.get("emergency_name","")[:90]
   me.emergency_phone=request.form.get("emergency_phone","")[:40]
  elif op=="password":
   if not check_password_hash(me.password_hash,request.form.get("old_password","")) or len(request.form.get("new_password",""))<10:raise ValueError()
   me.password_hash=generate_password_hash(request.form["new_password"])
  else:abort(403)
  db.session.commit();ok("Saved successfully.")
 except (ValueError,KeyError,TypeError):
  db.session.rollback();fail("Please check the form and try again.")
 except Exception:
  db.session.rollback();raise
 return redirect("/dashboard/"+request.form.get("back","overview"))

@app.get("/healthz")
def healthz():
 db.session.execute(text("SELECT 1"))
 return {"status":"ok","database":"connected"}

if __name__=="__main__":
 app.run(host="127.0.0.1",port=int(os.environ.get("PORT",8000)),debug=False)
