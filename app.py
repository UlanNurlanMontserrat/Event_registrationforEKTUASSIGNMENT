import csv, io, os, secrets, sqlite3
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, Response, abort, flash, g, redirect, render_template_string, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
CATEGORIES = ["Conference", "Workshop", "Sports", "Music", "Study", "Other"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT,
 name TEXT, phone TEXT, role TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, organizer_id INTEGER REFERENCES users,
 title TEXT, description TEXT, category TEXT, date TEXT, time TEXT, venue TEXT,
 capacity INTEGER, price REAL, published INTEGER);
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users,
 event_id INTEGER REFERENCES events, status TEXT, booked_at TEXT, code TEXT UNIQUE,
 checked_in INTEGER DEFAULT 0, UNIQUE(user_id, event_id));
"""
TAKEN = "(SELECT COUNT(*) FROM bookings b WHERE b.event_id=e.id AND b.status!='Cancelled')"

def db():
    if "db" not in g:
        g.db = sqlite3.connect(os.path.join(app.root_path, "eventhub.db"))
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()

def q(sql, *args):
    return db().execute(sql, args).fetchall()

def run(sql, *args):
    with db():
        return db().execute(sql, args)

@app.before_request
def load_user():
    rows = q("SELECT * FROM users WHERE id=?", session.get("uid"))
    g.user = rows[0] if rows else None
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400)

def login_required(role=None):
    def deco(f):
        @wraps(f)
        def inner(*a, **kw):
            if not g.user:
                flash("Log in to continue.")
                return redirect(url_for("login"))
            if role and g.user["role"] != role:
                abort(403)
            return f(*a, **kw)
        return inner
    return deco

LAYOUT = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>EventHub</title><style>
body{font-family:system-ui,sans-serif;margin:0;background:#f8fafc;color:#0f172a}
nav{background:#0f172a;padding:16px;display:flex;gap:18px;flex-wrap:wrap;align-items:center}
nav a{color:#fff;text-decoration:none}main{max-width:800px;margin:auto;padding:20px}
a{color:#0369a1}article{background:#fff;border-left:4px solid #0284c7;padding:4px 18px 14px;margin:14px 0}
input,select,textarea,button{font:inherit;padding:8px;margin:4px 0;box-sizing:border-box}
label{display:block;margin-top:8px}label>*{display:block;width:100%}
button{background:#0369a1;color:#fff;border:0;border-radius:5px;cursor:pointer}
form.inline{display:inline}.msg{background:#e0f2fe;padding:10px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #cbd5e1;padding:8px;text-align:left}
</style><nav><a href="/"><b>EventHub</b></a>
{% if g.user %}{% if g.user.role=='organizer' %}<a href="/studio">Organizer studio</a>{% else %}<a href="/bookings">My bookings</a>{% endif %}
<form class=inline method=post action="/logout"><input type=hidden name=csrf value="{{session.csrf}}"><button>Log out {{g.user.name}}</button></form>
{% else %}<a href="/login">Log in</a><a href="/register">Sign up</a>{% endif %}</nav><main>
{% for m in get_flashed_messages() %}<p class=msg>{{m}}</p>{% endfor %}"""

def page(body, **ctx):
    token = '<input type=hidden name=csrf value="{{session.csrf}}">'
    return render_template_string(LAYOUT + body.replace("[csrf]", token) + "</main>", **ctx)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        email, name = f["email"].strip().lower(), f["name"].strip()
        if not email or not name or len(f["password"]) < 8 or f["role"] not in ("attendee", "organizer"):
            flash("Fill in all fields. The password needs at least 8 characters.")
        else:
            try:
                cur = run("INSERT INTO users(email,password_hash,name,phone,role) VALUES(?,?,?,?,?)",
                          email, generate_password_hash(f["password"]), name, f["phone"], f["role"])
                session.clear()
                session["uid"] = cur.lastrowid
                return redirect("/")
            except sqlite3.IntegrityError:
                flash("That email already has an account.")
    return page("""<h1>Sign up</h1><form method=post>[csrf]
<label>Full name<input name=name required></label><label>Email<input type=email name=email required></label>
<label>Phone<input name=phone></label><label>Password<input type=password name=password minlength=8 required></label>
<label>I am an<select name=role><option value=attendee>Attendee</option><option value=organizer>Organizer</option></select></label>
<button>Create account</button></form>""")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        rows = q("SELECT * FROM users WHERE email=?", request.form["email"].strip().lower())
        if rows and check_password_hash(rows[0]["password_hash"], request.form["password"]):
            session.clear()
            session["uid"] = rows[0]["id"]
            return redirect("/")
        flash("Wrong email or password.")
    return page("""<h1>Log in</h1><form method=post>[csrf]<label>Email<input type=email name=email required></label>
<label>Password<input type=password name=password required></label><button>Log in</button></form>""")

@app.post("/logout")
def logout():
    session.clear()
    return redirect("/")

@app.route("/")
def index():
    term, cat = request.args.get("q", ""), request.args.get("category", "")
    events = q(f"""SELECT e.*, capacity-{TAKEN} AS left FROM events e WHERE published=1 AND date>=?
        AND (title LIKE ? OR description LIKE ? OR venue LIKE ?) AND (?='' OR category=?) ORDER BY date,time""",
        datetime.now().strftime("%Y-%m-%d"), *[f"%{term}%"] * 3, cat, cat)
    return page("""<h1>Upcoming events</h1><form><input name=q value="{{term}}" placeholder="Search events">
<select name=category><option value="">All categories</option>{% for c in cats %}<option {{'selected' if c==cat}}>{{c}}</option>{% endfor %}</select>
<button>Search</button></form>
{% for e in events %}<article><h2>{{e.title}}</h2><p>{{e.category}}, {{e.date}} at {{e.time}}, {{e.venue}}</p>
<p>{{e.description}}</p><p>Price: {{'%.2f'|format(e.price) if e.price else 'Free'}}. Seats left: {{e.left}}</p>
{% if not g.user %}<a href="/login">Log in to register</a>{% elif g.user.role=='attendee' %}
{% if e.left>0 %}<form method=post action="/book/{{e.id}}">[csrf]<button>Register</button></form>{% else %}<b>Sold out</b>{% endif %}{% endif %}
</article>{% else %}<p>No events found.</p>{% endfor %}""", events=events, term=term, cat=cat, cats=CATEGORIES)

@app.post("/book/<int:eid>")
@login_required("attendee")
def book(eid):
    with db():
        db().execute("BEGIN IMMEDIATE")  # prevents two people taking the last seat
        rows = q(f"SELECT e.*, {TAKEN} AS taken FROM events e WHERE id=? AND published=1 AND date>=?",
                 eid, datetime.now().strftime("%Y-%m-%d"))
        old = q("SELECT status FROM bookings WHERE user_id=? AND event_id=?", g.user["id"], eid)
        if not rows:
            abort(404)
        if old and old[0]["status"] != "Cancelled":
            flash("You are already registered.")
        elif rows[0]["taken"] >= rows[0]["capacity"]:
            flash("This event is sold out.")
        else:
            status = "Pending" if rows[0]["price"] > 0 else "Confirmed"
            db().execute("""INSERT INTO bookings(user_id,event_id,status,booked_at,code) VALUES(?,?,?,?,?)
              ON CONFLICT(user_id,event_id) DO UPDATE SET status=excluded.status,
              booked_at=excluded.booked_at, checked_in=0""",
              (g.user["id"], eid, status, datetime.now().isoformat(" ", "seconds"), secrets.token_hex(4).upper()))
            flash(f"Registration saved. Status: {status}.")
    return redirect("/bookings")

@app.route("/bookings")
@login_required("attendee")
def bookings():
    rows = q("""SELECT b.*, e.title, e.date, e.time, e.venue FROM bookings b JOIN events e ON e.id=b.event_id
        WHERE user_id=? ORDER BY date""", g.user["id"])
    return page("""<h1>My bookings</h1>{% for b in rows %}<article><h2>{{b.title}}</h2>
<p>{{b.date}} at {{b.time}}, {{b.venue}}</p><p>Status: {{b.status}}. Ticket code: <b>{{b.code}}</b>. Booked {{b.booked_at}}</p>
{% if b.status!='Cancelled' %}<a href="/calendar/{{b.id}}">Add to calendar</a>
<form method=post action="/cancel/{{b.id}}">[csrf]<button>Cancel booking</button></form>{% endif %}</article>
{% else %}<p>No bookings yet. <a href="/">Find an event</a></p>{% endfor %}""", rows=rows)

@app.post("/cancel/<int:bid>")
@login_required("attendee")
def cancel(bid):
    run("UPDATE bookings SET status='Cancelled', checked_in=0 WHERE id=? AND user_id=?", bid, g.user["id"])
    return redirect("/bookings")

@app.route("/calendar/<int:bid>")
@login_required("attendee")
def calendar(bid):
    rows = q("""SELECT e.*, b.code FROM bookings b JOIN events e ON e.id=b.event_id
        WHERE b.id=? AND user_id=? AND status!='Cancelled'""", bid, g.user["id"])
    if not rows:
        abort(404)
    e = rows[0]
    start = datetime.strptime(f"{e['date']} {e['time']}", "%Y-%m-%d %H:%M")
    esc = lambda s: s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//EventHub//EN", "BEGIN:VEVENT",
             f"UID:{e['code']}@eventhub", f"DTSTAMP:{datetime.utcnow():%Y%m%dT%H%M%SZ}",
             f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + timedelta(hours=2):%Y%m%dT%H%M%S}",
             f"SUMMARY:{esc(e['title'])}", f"LOCATION:{esc(e['venue'])}", "END:VEVENT", "END:VCALENDAR", ""]
    return Response("\r\n".join(lines), mimetype="text/calendar",
                    headers={"Content-Disposition": "attachment; filename=event.ics"})

def own_event(eid):
    rows = q("SELECT * FROM events WHERE id=? AND organizer_id=?", eid, g.user["id"])
    if not rows:
        abort(404)
    return rows[0]

@app.route("/studio")
@login_required("organizer")
def studio():
    events = q(f"SELECT e.*, {TAKEN} AS taken FROM events e WHERE organizer_id=? ORDER BY date", g.user["id"])
    return page("""<h1>Organizer studio</h1><a href="/studio/new">Create event</a>
{% for e in events %}<article><h2>{{e.title}}</h2><p>{{e.date}}. {{e.taken}} of {{e.capacity}} seats taken. {{'Published' if e.published else 'Draft'}}</p>
<a href="/studio/{{e.id}}">Edit</a> | <a href="/studio/{{e.id}}/attendees">Attendees</a></article>
{% else %}<p>Create your first event.</p>{% endfor %}""", events=events)

@app.route("/studio/new", methods=["GET", "POST"])
@app.route("/studio/<int:eid>", methods=["GET", "POST"])
@login_required("organizer")
def edit(eid=None):
    e = dict(own_event(eid)) if eid else {}
    if request.method == "POST":
        f = request.form
        e = {k: f[k].strip() for k in ("title", "description", "category", "date", "time", "venue", "capacity", "price")}
        e["published"] = int("published" in f)
        try:
            datetime.strptime(f"{e['date']} {e['time']}", "%Y-%m-%d %H:%M")
            cap, price = int(e["capacity"]), float(e["price"])
            taken = q("SELECT COUNT(*) FROM bookings WHERE event_id=? AND status!='Cancelled'", eid)[0][0]
            if not e["title"] or not e["venue"] or cap < max(1, taken) or not 0 <= price < 1e9 or e["category"] not in CATEGORIES:
                raise ValueError
        except ValueError:
            flash("Check the fields. Capacity cannot be below the seats already taken.")
        else:
            vals = (e["title"], e["description"], e["category"], e["date"], e["time"], e["venue"], cap, price, e["published"])
            if eid:
                run("""UPDATE events SET title=?,description=?,category=?,date=?,time=?,venue=?,
                    capacity=?,price=?,published=? WHERE id=?""", *vals, eid)
            else:
                run("""INSERT INTO events(title,description,category,date,time,venue,capacity,price,published,organizer_id)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""", *vals, g.user["id"])
            flash("Event saved.")
            return redirect("/studio")
    return page("""<h1>Event details</h1><form method=post>[csrf]
<label>Title<input name=title value="{{e.title}}" required></label>
<label>Description<textarea name=description>{{e.description}}</textarea></label>
<label>Category<select name=category>{% for c in cats %}<option {{'selected' if c==e.category}}>{{c}}</option>{% endfor %}</select></label>
<label>Date<input type=date name=date value="{{e.date}}" required></label>
<label>Time<input type=time name=time value="{{e.time}}" required></label>
<label>Venue<input name=venue value="{{e.venue}}" required></label>
<label>Seat capacity<input type=number name=capacity min=1 value="{{e.capacity}}" required></label>
<label>Ticket price (0 if free)<input type=number name=price min=0 step=0.01 value="{{e.price or 0}}" required></label>
<p><input type=checkbox name=published {{'checked' if e.published}}> Publish</p><button>Save event</button></form>""", e=e, cats=CATEGORIES)

def attendee_rows(eid):
    return q("""SELECT b.*, u.name, u.email, u.phone FROM bookings b JOIN users u ON u.id=b.user_id
        WHERE event_id=? ORDER BY name""", eid)

@app.route("/studio/<int:eid>/attendees")
@login_required("organizer")
def attendees(eid):
    return page("""<h1>{{e.title}}: attendees</h1><a href="/studio/{{e.id}}/export">Export CSV</a>
<div class=scroll><table><tr><th>Name<th>Contact<th>Code<th>Status<th>Actions</tr>
{% for b in rows %}<tr><td>{{b.name}}<td>{{b.email}}<br>{{b.phone}}<td>{{b.code}}<td>{{b.status}}{{', checked in' if b.checked_in}}<td>
{% for action in (['confirm','cancel'] if b.status=='Pending' else ['checkin','cancel'] if b.status=='Confirmed' and not b.checked_in else []) %}
<form class=inline method=post action="/manage/{{b.id}}/{{action}}">[csrf]<button>{{'Check in' if action=='checkin' else action|title}}</button></form>
{% endfor %}</tr>{% endfor %}</table></div>""", e=own_event(eid), rows=attendee_rows(eid))

@app.post("/manage/<int:bid>/<action>")
@login_required("organizer")
def manage(bid, action):
    changes = {"confirm": ("status='Confirmed'", "status='Pending'"),
               "checkin": ("checked_in=1", "status='Confirmed'"),
               "cancel": ("status='Cancelled', checked_in=0", "status!='Cancelled'")}
    rows = q("SELECT event_id FROM bookings WHERE id=?", bid)
    if not rows or action not in changes:
        abort(404)
    own_event(rows[0][0])
    change, condition = changes[action]
    run(f"UPDATE bookings SET {change} WHERE id=? AND {condition}", bid)
    return redirect(url_for("attendees", eid=rows[0][0]))

@app.route("/studio/<int:eid>/export")
@login_required("organizer")
def export(eid):
    own_event(eid)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Name", "Email", "Phone", "Code", "Status", "Checked in"])
    safe = lambda v: "'" + v if v.startswith(("=", "+", "-", "@")) else v  # blocks spreadsheet formulas
    for b in attendee_rows(eid):
        w.writerow([safe(b["name"]), safe(b["email"]), safe(b["phone"]), b["code"], b["status"], bool(b["checked_in"])])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=attendees.csv"})

if __name__ == "__main__":
    app.run()
