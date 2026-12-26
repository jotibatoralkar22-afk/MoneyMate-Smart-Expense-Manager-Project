import os, math, secrets, sqlite3
from datetime import date
from functools import wraps
from jinja2 import DictLoader
from flask import Flask, g, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "db.sqlite")
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

EXPENSE = ["Food", "Shopping", "Education", "Travel", "Bills", "Healthcare", "Entertainment", "Others"]
INCOME = ["Salary", "Freelance", "Business", "Investment", "Gift", "Others"]

def init_db():
    if os.path.exists(DB):
        os.remove(DB)
    con = sqlite3.connect(DB)
    con.executescript("""
    CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
      phone TEXT NOT NULL, password TEXT NOT NULL);
    CREATE TABLE tx(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
      type TEXT NOT NULL, amount REAL NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL,
      date TEXT NOT NULL, note TEXT);
    CREATE TABLE budgets(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, month TEXT NOT NULL,
      category TEXT NOT NULL, amount REAL NOT NULL, UNIQUE(user_id, month, category));
    CREATE TABLE goals(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL,
      target REAL NOT NULL, saved REAL NOT NULL DEFAULT 0);
    """)
    con.close()

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()

def q(sql, *args):
    return db().execute(sql, args).fetchall()

def run(sql, *args):
    cur = db().execute(sql, args)
    db().commit()
    return cur

def csrf():
    return session.setdefault("csrf", secrets.token_hex(16))

@app.before_request
def protect():
    if request.method == "POST" and request.form.get("csrf") != session.get("csrf"):
        abort(400)

@app.context_processor
def shared():
    return dict(csrf=csrf, today=date.today().isoformat(), EXPENSE=EXPENSE, INCOME=INCOME)

@app.template_filter()
def money(v):
    return f"{'-' if v < 0 else ''}₹{abs(v):,.2f}"

def login_required(f):
    @wraps(f)
    def wrap(*a, **k):
        if "uid" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*a, **k)
    return wrap

def number(name):
    v = float(request.form[name])
    if not math.isfinite(v) or v <= 0:
        raise ValueError
    return round(v, 2)

def text(name):
    v = request.form.get(name, "").strip()
    if not v:
        raise ValueError
    return v

def totals(uid, start="0000-01-01", end="9999-12-31"):
    r = dict(q("SELECT type, SUM(amount) FROM tx WHERE user_id=? AND date BETWEEN ? AND ? GROUP BY type", uid, start, end))
    return r.get("income", 0), r.get("expense", 0)

def by_category(uid, start, end):
    return dict(q("""SELECT category, SUM(amount) FROM tx WHERE user_id=? AND type='expense'
      AND date BETWEEN ? AND ? GROUP BY category""", uid, start, end))

def budget_rows(uid, month):
    spent = by_category(uid, month + "-01", month + "-31")
    rows = []
    for b in q("SELECT * FROM budgets WHERE user_id=? AND month=? ORDER BY category!='Overall', category", uid, month):
        used = sum(spent.values()) if b["category"] == "Overall" else spent.get(b["category"], 0)
        pct = round(used / b["amount"] * 100, 1)
        state = "danger" if pct >= 100 else "warning" if pct >= 80 else "success"
        rows.append(dict(b, used=used, left=b["amount"] - used, pct=pct, state=state))
    return rows

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        name, email, phone = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("phone", "").strip()
        pw = f.get("password", "")
        if not name or "@" not in email or not (phone.isdigit() and 7 <= len(phone) <= 15) or len(pw) < 8:
            flash("Enter a name, a valid email, a 7–15 digit phone and a password of 8+ characters.", "danger")
        else:
            try:
                run("INSERT INTO users(name,email,phone,password) VALUES(?,?,?,?)", name, email, phone, generate_password_hash(pw))
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That email is already registered.", "danger")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE email=?", request.form.get("email", "").strip().lower())
        if u and check_password_hash(u[0]["password"], request.form.get("password", "")):
            session.clear()
            session["uid"] = u[0]["id"]
            return redirect(url_for("dashboard"))
        flash("Incorrect email or password.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have logged out.", "success")
    return redirect(url_for("index"))

@app.route("/dashboard")
@login_required
def dashboard():
    uid, now = session["uid"], date.today()
    income, expense = totals(uid)
    goals = [dict(r) for r in q("SELECT * FROM goals WHERE user_id=?", uid)]
    saved = sum(x["saved"] for x in goals)
    months = []
    for i in range(5, -1, -1):
        y, m = divmod(now.year * 12 + now.month - 1 - i, 12)
        months.append(f"{y}-{m+1:02d}")
    mt = [totals(uid, m + "-01", m + "-31") for m in months]
    cats = by_category(uid, "0000-01-01", "9999-12-31")
    recent = q("SELECT * FROM tx WHERE user_id=? ORDER BY date DESC, id DESC LIMIT 5", uid)
    return render_template("dashboard.html", income=income, expense=expense, saved=saved,
        balance=income - expense - saved, budgets=budget_rows(uid, now.strftime("%Y-%m")),
        recent=recent, goals=goals, months=months, mi=[a for a, _ in mt], me=[b for _, b in mt], cats=cats)

def save_tx(kind, tid=None):
    uid = session["uid"]
    row = None
    if tid:
        found = q("SELECT * FROM tx WHERE id=? AND user_id=? AND type=?", tid, uid, kind)
        if not found:
            abort(404)
        row = found[0]
    if request.method == "POST":
        try:
            cat = text("category")
            if cat not in (INCOME if kind == "income" else EXPENSE):
                raise ValueError
            vals = (number("amount"), cat, text("title"),
                    date.fromisoformat(request.form["date"]).isoformat(), request.form.get("note", "").strip())
            if tid:
                run("UPDATE tx SET amount=?,category=?,title=?,date=?,note=? WHERE id=? AND user_id=?", *vals, tid, uid)
            else:
                run("INSERT INTO tx(amount,category,title,date,note,user_id,type) VALUES(?,?,?,?,?,?,?)", *vals, uid, kind)
            flash(f"{kind.title()} saved.", "success")
            return redirect(url_for("transactions" if tid else "dashboard"))
        except (ValueError, KeyError):
            flash("Fill in every required field with a valid value.", "danger")
    return render_template(f"add_{kind}.html", t=row)

@app.route("/income/add", methods=["GET", "POST"])
@app.route("/income/<int:tid>/edit", methods=["GET", "POST"])
@login_required
def add_income(tid=None):
    return save_tx("income", tid)

@app.route("/expense/add", methods=["GET", "POST"])
@app.route("/expense/<int:tid>/edit", methods=["GET", "POST"])
@login_required
def add_expense(tid=None):
    return save_tx("expense", tid)

@app.route("/transactions")
@login_required
def transactions():
    a = request.args
    where, params = ["user_id=?"], [session["uid"]]
    if a.get("q"):
        where.append("(title LIKE ? OR note LIKE ?)")
        params += [f"%{a['q']}%"] * 2
    for key, cond in [("type", "type=?"), ("category", "category=?"), ("start", "date>=?"), ("end", "date<=?")]:
        if a.get(key):
            where.append(cond)
            params.append(a[key])
    w = " AND ".join(where)
    count = q(f"SELECT COUNT(*) FROM tx WHERE {w}", *params)[0][0]
    pages = max(1, math.ceil(count / 8))
    page = min(max(a.get("page", 1, type=int), 1), pages)
    rows = q(f"SELECT * FROM tx WHERE {w} ORDER BY date DESC, id DESC LIMIT 8 OFFSET ?", *params, (page - 1) * 8)
    args = {k: v for k, v in a.items() if k != "page"}
    return render_template("transactions.html", rows=rows, page=page, pages=pages, args=args,
                           cats=sorted(set(EXPENSE + INCOME)))

@app.post("/delete/<kind>/<int:item>")
@login_required
def delete(kind, item):
    tables = {"tx": "transactions", "budgets": "budget", "goals": "savings"}
    if kind not in tables:
        abort(404)
    run(f"DELETE FROM {kind} WHERE id=? AND user_id=?", item, session["uid"])
    flash("Deleted.", "success")
    return redirect(url_for(tables[kind]))

@app.route("/budget", methods=["GET", "POST"])
@login_required
def budget():
    uid = session["uid"]
    month = request.values.get("month") or date.today().strftime("%Y-%m")
    if request.method == "POST":
        try:
            date.fromisoformat(month + "-01")
            cat = text("category")
            if cat not in ["Overall"] + EXPENSE:
                raise ValueError
            run("""INSERT INTO budgets(user_id,month,category,amount) VALUES(?,?,?,?)
              ON CONFLICT(user_id,month,category) DO UPDATE SET amount=excluded.amount""", uid, month, cat, number("amount"))
            flash("Budget saved.", "success")
            return redirect(url_for("budget", month=month))
        except (ValueError, KeyError):
            flash("Enter a valid month, category and amount.", "danger")
    return render_template("budget.html", month=month, rows=budget_rows(uid, month))

@app.route("/savings", methods=["GET", "POST"])
@login_required
def savings():
    uid = session["uid"]
    if request.method == "POST":
        try:
            gid = request.form.get("id")
            action = request.form.get("action")
            if action == "contribute":
                amt = float(request.form["amount"])
                if not math.isfinite(amt):
                    raise ValueError
                run("UPDATE goals SET saved=MAX(0, saved+?) WHERE id=? AND user_id=?", round(amt, 2), gid, uid)
            elif action == "edit":
                run("UPDATE goals SET name=?, target=? WHERE id=? AND user_id=?", text("name"), number("target"), gid, uid)
            else:
                run("INSERT INTO goals(user_id,name,target) VALUES(?,?,?)", uid, text("name"), number("target"))
            flash("Savings updated.", "success")
            return redirect(url_for("savings"))
        except (ValueError, KeyError):
            flash("Enter a valid name and amount.", "danger")
    return render_template("savings.html", goals=q("SELECT * FROM goals WHERE user_id=?", uid))

@app.route("/reports")
@login_required
def reports():
    uid, now = session["uid"], date.today()
    start = request.args.get("start") or f"{now.year}-01-01"
    end = request.args.get("end") or now.isoformat()
    period = request.args.get("period", "monthly")
    fmt = {"daily": "%Y-%m-%d", "weekly": "%Y week %W", "monthly": "%Y-%m"}.get(period, "%Y-%m")
    rows = q("""SELECT strftime(?, date) AS label,
      SUM(CASE WHEN type='income' THEN amount ELSE 0 END) AS inc,
      SUM(CASE WHEN type='expense' THEN amount ELSE 0 END) AS exp
      FROM tx WHERE user_id=? AND date BETWEEN ? AND ? GROUP BY label ORDER BY label""", fmt, uid, start, end)
    income, expense = totals(uid, start, end)
    return render_template("reports.html", rows=[dict(r) for r in rows], cats=by_category(uid, start, end),
                           income=income, expense=expense, start=start, end=end, period=period)

@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    uid = session["uid"]
    user = q("SELECT * FROM users WHERE id=?", uid)[0]
    if request.method == "POST":
        f = request.form
        if f.get("action") == "password":
            if not check_password_hash(user["password"], f.get("current", "")):
                flash("Current password is incorrect.", "danger")
            elif len(f.get("new", "")) < 8 or f.get("new") != f.get("confirm"):
                flash("New passwords must match and have 8+ characters.", "danger")
            else:
                run("UPDATE users SET password=? WHERE id=?", generate_password_hash(f["new"]), uid)
                flash("Password changed.", "success")
        else:
            name, email, phone = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("phone", "").strip()
            if not name or "@" not in email or not (phone.isdigit() and 7 <= len(phone) <= 15):
                flash("Enter a name, a valid email and a 7–15 digit phone.", "danger")
            else:
                try:
                    run("UPDATE users SET name=?,email=?,phone=? WHERE id=?", name, email, phone, uid)
                    flash("Profile updated.", "success")
                except sqlite3.IntegrityError:
                    flash("That email is already in use.", "danger")
        return redirect(url_for("profile"))
    return render_template("profile.html", u=user)

TEMPLATES = {}

TEMPLATES['add_expense.html'] = r'''{% extends "index.html" %}
{% block content %}
<form method="post" class="card p-4 mx-auto" style="max-width:560px">
<h2>{{ 'Edit' if t else 'Add' }} expense</h2>
<label class="form-label">Amount (₹)<input class="form-control" type="number" name="amount" min="0.01" step="0.01" value="{{ t.amount if t }}" required></label>
<label class="form-label">Category<select class="form-select" name="category" required>
{% for c in EXPENSE %}<option {{ 'selected' if t and t.category==c }}>{{ c }}</option>{% endfor %}
</select></label>
<label class="form-label">Expense title<input class="form-control" name="title" maxlength="80" value="{{ t.title if t }}" required></label>
<label class="form-label">Date<input class="form-control" type="date" name="date" value="{{ t.date if t else today }}" required></label>
<label class="form-label">Notes<textarea class="form-control" name="note">{{ t.note if t }}</textarea></label>
<button class="btn btn-primary mt-2">Save expense</button>
</form>
{% endblock %}
'''

TEMPLATES['add_income.html'] = r'''{% extends "index.html" %}
{% block content %}
<form method="post" class="card p-4 mx-auto" style="max-width:560px">
<h2>{{ 'Edit' if t else 'Add' }} income</h2>
<label class="form-label">Amount (₹)<input class="form-control" type="number" name="amount" min="0.01" step="0.01" value="{{ t.amount if t }}" required></label>
<label class="form-label">Category<select class="form-select" name="category" required>
{% for c in INCOME %}<option {{ 'selected' if t and t.category==c }}>{{ c }}</option>{% endfor %}
</select></label>
<label class="form-label">Income source<input class="form-control" name="title" maxlength="80" value="{{ t.title if t }}" required></label>
<label class="form-label">Date<input class="form-control" type="date" name="date" value="{{ t.date if t else today }}" required></label>
<label class="form-label">Description<textarea class="form-control" name="note">{{ t.note if t }}</textarea></label>
<button class="btn btn-primary mt-2">Save income</button>
</form>
{% endblock %}
'''

TEMPLATES['budget.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Monthly budget</h2>
<form class="d-flex gap-2 mb-3"><input class="form-control w-auto" type="month" name="month" value="{{ month }}" aria-label="Month"><button class="btn btn-outline-secondary">View month</button></form>
<form method="post" class="card p-3 mb-3"><div class="row g-2">
<input type="hidden" name="month" value="{{ month }}">
<div class="col-md-5"><select class="form-select" name="category" aria-label="Category">{% for c in ['Overall']+EXPENSE %}<option>{{ c }}</option>{% endfor %}</select></div>
<div class="col-md-5"><input class="form-control" type="number" name="amount" min="0.01" step="0.01" placeholder="Spending limit (₹)" required></div>
<div class="col-md-2"><button class="btn btn-primary w-100">Save budget</button></div>
</div><small class="mt-2">Saving a category again replaces its limit.</small></form>
{% for b in rows %}<div class="card p-3 mb-2">
<div class="d-flex justify-content-between"><h5>{{ b.category }}</h5>
<form method="post" action="{{ url_for('delete',kind='budgets',item=b.id) }}"><button class="btn btn-sm btn-outline-danger">Delete</button></form></div>
<div class="progress"><div class="progress-bar bg-{{ b.state }}" style="width:{{ [b.pct,100]|min }}%"></div></div>
<p class="mb-0 mt-2">Spent {{ b.used|money }} of {{ b.amount|money }} ({{ b.pct }}%). Remaining: {{ b.left|money }}</p>
{% if b.state!='success' %}<div class="alert alert-{{ b.state }} mt-2 mb-0">{{ 'Budget limit reached or exceeded.' if b.state=='danger' else 'You are close to this limit.' }}</div>{% endif %}
</div>{% else %}<p>No budget for this month yet. Add one above.</p>{% endfor %}
{% endblock %}
'''

TEMPLATES['dashboard.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Dashboard</h2>
<div class="row g-3 mb-3">
{% for label,value in [('Total income',income),('Total expenses',expense),('Available balance',balance),('Total savings',saved)] %}
<div class="col-sm-6 col-lg-3"><div class="card stat p-3"><span>{{ label }}</span><h3 class="mb-0">{{ value|money }}</h3></div></div>
{% endfor %}
</div>
<div class="row g-3">
<div class="col-lg-8"><div class="card p-3 h-100"><h5>Monthly income vs expense</h5><canvas id="bar"></canvas></div></div>
<div class="col-lg-4"><div class="card p-3 h-100"><h5>Expenses by category</h5>{% if cats %}<canvas id="pie"></canvas>{% else %}<p>Add an expense to see this chart.</p>{% endif %}</div></div>
<div class="col-lg-6"><div class="card p-3 h-100"><h5>Savings progress</h5>{% if goals %}<canvas id="save"></canvas>{% else %}<p><a href="{{ url_for('savings') }}">Create a savings goal</a> to track it here.</p>{% endif %}</div></div>
<div class="col-lg-6"><div class="card p-3 h-100"><h5>This month’s budget</h5>
{% for b in budgets %}<div class="d-flex justify-content-between"><span>{{ b.category }}</span><span>{{ b.pct }}%</span></div>
<div class="progress mb-2"><div class="progress-bar bg-{{ b.state }}" style="width:{{ [b.pct,100]|min }}%"></div></div>
{% else %}<p><a href="{{ url_for('budget') }}">Set a budget</a> to see its status.</p>{% endfor %}
</div></div>
<div class="col-12"><div class="card p-3"><h5>Recent transactions</h5><div class="table-responsive"><table class="table mb-0">
{% for t in recent %}<tr><td>{{ t.date }}</td><td>{{ t.title }}</td><td>{{ t.category }}</td>
<td class="text-end text-{{ 'success' if t.type=='income' else 'danger' }}">{{ '+' if t.type=='income' else '−' }}{{ t.amount|money }}</td></tr>
{% else %}<tr><td>No transactions yet.</td></tr>{% endfor %}
</table></div></div></div>
</div>
{% endblock %}
{% block scripts %}
<script>
chart('bar','bar',{{ months|tojson }},[['Income',{{ mi|tojson }}],['Expense',{{ me|tojson }}]]);
{% if cats %}chart('pie','pie',{{ cats.keys()|list|tojson }},[['Spent',{{ cats.values()|list|tojson }}]]);{% endif %}
{% if goals %}chart('save','bar',{{ goals|map(attribute='name')|list|tojson }},[['Saved',{{ goals|map(attribute='saved')|list|tojson }}],['Target',{{ goals|map(attribute='target')|list|tojson }}]]);{% endif %}
</script>
{% endblock %}
'''

TEMPLATES['index.html'] = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MoneyMate – Smart Expense Manager</title>
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css" rel="stylesheet">
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;800&display=swap" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
:root{--navy:#0b1f3a;--green:#10b981}
body{font-family:Manrope,sans-serif;background:#f4f7fb;color:var(--navy)}
h1,h2,h3,h4,h5{font-weight:800}
.navbar,.hero{background:var(--navy)}
.hero{color:#fff;border-radius:1.5rem;padding:clamp(2rem,6vw,5rem)}
.hero h1{font-size:clamp(2.4rem,6vw,4.5rem)}
.card{border:0;border-radius:1rem;box-shadow:0 4px 18px #0b1f3a12}
.stat{border-left:5px solid var(--green)}
.btn-primary{--bs-btn-bg:var(--green);--bs-btn-border-color:var(--green);--bs-btn-hover-bg:#059669;--bs-btn-hover-border-color:#059669;--bs-btn-active-bg:#047857;--bs-btn-disabled-bg:var(--green)}
.icon{font-size:2rem;color:var(--green)}
.progress{height:.8rem}
</style>
</head>
<body>
<nav class="navbar navbar-expand-xl navbar-dark mb-4"><div class="container">
<a class="navbar-brand fw-bold" href="{{ url_for('index') }}"><i class="bi bi-wallet2 text-success"></i> MoneyMate</a>
<button class="navbar-toggler" data-bs-toggle="collapse" data-bs-target="#nav" aria-label="Menu"><span class="navbar-toggler-icon"></span></button>
<div class="collapse navbar-collapse" id="nav"><ul class="navbar-nav ms-auto">
{% set links = [('index','Home')] + ([('dashboard','Dashboard'),('add_income','Add Income'),('add_expense','Add Expense'),('transactions','Transactions'),('budget','Budget'),('savings','Savings'),('reports','Reports'),('profile','Profile'),('logout','Logout')] if session.uid else [('login','Login'),('register','Register')]) %}
{% for ep,label in links %}<li class="nav-item"><a class="nav-link {{ 'active' if request.endpoint==ep }}" href="{{ url_for(ep) }}">{{ label }}</a></li>{% endfor %}
</ul></div></div></nav>
<main class="container pb-5">
{% for cat,msg in get_flashed_messages(with_categories=true) %}<div class="alert alert-{{ cat }} alert-dismissible">{{ msg }}<button class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button></div>{% endfor %}
{% block content %}
<section class="hero mb-4">
<h1>Smart Money.<br>Better Future.</h1>
<p class="lead col-lg-7">MoneyMate brings your income, expenses, budgets and savings goals into one clear view, so you know what you can spend today.</p>
<a class="btn btn-primary btn-lg me-2" href="{{ url_for('register') }}">Register</a>
<a class="btn btn-outline-light btn-lg" href="{{ url_for('login') }}">Login</a>
</section>
<div class="row g-3">
{% for icon,title,body in [('graph-up','Live analytics','See income, spending and savings in charts.'),('bell','Budget alerts','Get a warning at 80% of a limit and again when you pass it.'),('piggy-bank','Savings goals','Set a target and watch each contribution move you closer.'),('shield-lock','Private accounts','Passwords are hashed and each user sees only their own data.')] %}
<div class="col-sm-6 col-lg-3"><div class="card p-4 h-100"><i class="bi bi-{{ icon }} icon"></i><h5>{{ title }}</h5><p class="mb-0">{{ body }}</p></div></div>
{% endfor %}
</div>
{% endblock %}
</main>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script>
document.querySelectorAll('form[method=post]').forEach(f=>{
  f.insertAdjacentHTML('beforeend','<input type="hidden" name="csrf" value="{{ csrf() }}">');
});
const COLORS=['#10b981','#0b1f3a','#3b82f6','#f59e0b','#ef4444','#8b5cf6','#14b8a6','#94a3b8'];
function chart(id,type,labels,sets){
  new Chart(document.getElementById(id),{type,data:{labels,datasets:sets.map((s,i)=>({label:s[0],data:s[1],
    backgroundColor:type==='pie'?COLORS:COLORS[i]}))},options:{responsive:true}});
}
</script>
{% block scripts %}{% endblock %}
</body>
</html>
'''

TEMPLATES['login.html'] = r'''{% extends "index.html" %}
{% block content %}
<form method="post" class="card p-4 mx-auto" style="max-width:420px">
<h2>Log in</h2>
<input class="form-control mb-3" type="email" name="email" placeholder="Email" required>
<input class="form-control mb-3" type="password" name="password" placeholder="Password" required>
<button class="btn btn-primary">Log in</button>
<p class="mt-3 mb-0">New here? <a href="{{ url_for('register') }}">Create an account</a></p>
</form>
{% endblock %}
'''

TEMPLATES['profile.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Profile</h2>
<div class="row g-3">
<div class="col-md-6"><form method="post" class="card p-4"><h5>Your details</h5>
<input class="form-control mb-3" name="name" value="{{ u.name }}" aria-label="Name" required>
<input class="form-control mb-3" type="email" name="email" value="{{ u.email }}" aria-label="Email" required>
<input class="form-control mb-3" type="tel" name="phone" value="{{ u.phone }}" pattern="[0-9]{7,15}" aria-label="Phone" required>
<button class="btn btn-primary">Save details</button></form></div>
<div class="col-md-6"><form method="post" class="card p-4"><h5>Change password</h5>
<input type="hidden" name="action" value="password">
<input class="form-control mb-3" type="password" name="current" placeholder="Current password" required>
<input class="form-control mb-3" type="password" name="new" placeholder="New password" minlength="8" required>
<input class="form-control mb-3" type="password" name="confirm" placeholder="Confirm new password" minlength="8" required>
<button class="btn btn-primary">Change password</button></form></div>
</div>
{% endblock %}
'''

TEMPLATES['register.html'] = r'''{% extends "index.html" %}
{% block content %}
<form method="post" class="card p-4 mx-auto" style="max-width:460px">
<h2>Create your account</h2>
<input class="form-control mb-3" name="name" placeholder="Full name" value="{{ request.form.name }}" required>
<input class="form-control mb-3" type="email" name="email" placeholder="Email" value="{{ request.form.email }}" required>
<input class="form-control mb-3" type="tel" name="phone" placeholder="Phone (digits only)" pattern="[0-9]{7,15}" value="{{ request.form.phone }}" required>
<input class="form-control mb-3" type="password" name="password" placeholder="Password (8+ characters)" minlength="8" required>
<button class="btn btn-primary">Register</button>
<p class="mt-3 mb-0">Have an account? <a href="{{ url_for('login') }}">Log in</a></p>
</form>
{% endblock %}
'''

TEMPLATES['reports.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Reports</h2>
<form class="card p-3 mb-3"><div class="row g-2">
<div class="col-md-3"><select class="form-select" name="period" aria-label="Period">{% for p in ['daily','weekly','monthly'] %}<option {{ 'selected' if p==period }}>{{ p }}</option>{% endfor %}</select></div>
<div class="col-md-3"><input class="form-control" type="date" name="start" value="{{ start }}" aria-label="From"></div>
<div class="col-md-3"><input class="form-control" type="date" name="end" value="{{ end }}" aria-label="To"></div>
<div class="col-md-3"><button class="btn btn-primary w-100">Show report</button></div>
</div></form>
<div class="row g-3">
{% for label,value in [('Income',income),('Expenses',expense),('Net',income-expense)] %}
<div class="col-md-4"><div class="card stat p-3">{{ label }}<h3 class="mb-0">{{ value|money }}</h3></div></div>{% endfor %}
<div class="col-lg-8"><div class="card p-3"><h5>Income vs expense</h5><canvas id="cmp"></canvas></div></div>
<div class="col-lg-4"><div class="card p-3"><h5>Expense categories</h5><canvas id="cat"></canvas>
<table class="table">{% for c,v in cats.items() %}<tr><td>{{ c }}</td><td class="text-end">{{ v|money }}</td></tr>{% else %}<tr><td>No expenses in this range.</td></tr>{% endfor %}</table></div></div>
<div class="col-12"><div class="card p-3 table-responsive"><table class="table mb-0"><tr><th>Period</th><th>Income</th><th>Expense</th><th>Net</th></tr>
{% for r in rows %}<tr><td>{{ r.label }}</td><td>{{ r.inc|money }}</td><td>{{ r.exp|money }}</td><td>{{ (r.inc-r.exp)|money }}</td></tr>{% endfor %}</table></div></div>
</div>
{% endblock %}
{% block scripts %}
<script>
chart('cmp','bar',{{ rows|map(attribute='label')|list|tojson }},[['Income',{{ rows|map(attribute='inc')|list|tojson }}],['Expense',{{ rows|map(attribute='exp')|list|tojson }}]]);
chart('cat','pie',{{ cats.keys()|list|tojson }},[['Spent',{{ cats.values()|list|tojson }}]]);
</script>
{% endblock %}
'''

TEMPLATES['savings.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Savings goals</h2>
<form method="post" class="card p-3 mb-3"><div class="row g-2">
<div class="col-md-5"><input class="form-control" name="name" placeholder="Goal name" required></div>
<div class="col-md-5"><input class="form-control" type="number" name="target" min="0.01" step="0.01" placeholder="Target amount (₹)" required></div>
<div class="col-md-2"><button class="btn btn-primary w-100">Add goal</button></div>
</div></form>
<div class="row g-3">{% for x in goals %}{% set pct = (x.saved/x.target*100)|round(1) %}
<div class="col-md-6"><div class="card p-3">
<h5>{{ x.name }}</h5>
<div class="progress"><div class="progress-bar bg-success" style="width:{{ [pct,100]|min }}%"></div></div>
<p>{{ x.saved|money }} saved of {{ x.target|money }} ({{ pct }}%). Remaining: {{ [x.target-x.saved,0]|max|money }}</p>
<form method="post" class="input-group mb-2"><input type="hidden" name="id" value="{{ x.id }}">
<input class="form-control" type="number" name="amount" step="0.01" placeholder="Amount (negative withdraws)" required>
<button class="btn btn-primary" name="action" value="contribute">Update savings</button></form>
<form method="post" class="input-group mb-2"><input type="hidden" name="id" value="{{ x.id }}">
<input class="form-control" name="name" value="{{ x.name }}" aria-label="Goal name" required>
<input class="form-control" type="number" name="target" step="0.01" value="{{ x.target }}" aria-label="Target" required>
<button class="btn btn-outline-secondary" name="action" value="edit">Edit goal</button></form>
<form method="post" action="{{ url_for('delete',kind='goals',item=x.id) }}" onsubmit="return confirm('Delete this goal?')"><button class="btn btn-sm btn-outline-danger">Delete goal</button></form>
</div></div>{% else %}<p>No goals yet. Add your first one above.</p>{% endfor %}</div>
{% endblock %}
'''

TEMPLATES['transactions.html'] = r'''{% extends "index.html" %}
{% block content %}
<h2>Transactions</h2>
<form class="card p-3 mb-3"><div class="row g-2">
<div class="col-md-3"><input class="form-control" name="q" placeholder="Search title or notes" value="{{ args.q }}"></div>
<div class="col-md-2"><select class="form-select" name="type" aria-label="Type"><option value="">All types</option>{% for v in ['income','expense'] %}<option {{ 'selected' if args.type==v }}>{{ v }}</option>{% endfor %}</select></div>
<div class="col-md-2"><select class="form-select" name="category" aria-label="Category"><option value="">All categories</option>{% for c in cats %}<option {{ 'selected' if args.category==c }}>{{ c }}</option>{% endfor %}</select></div>
<div class="col-md-2"><input class="form-control" type="date" name="start" aria-label="From" value="{{ args.start }}"></div>
<div class="col-md-2"><input class="form-control" type="date" name="end" aria-label="To" value="{{ args.end }}"></div>
<div class="col-md-1"><button class="btn btn-primary w-100">Filter</button></div>
</div></form>
<div class="card p-3 table-responsive"><table class="table align-middle">
<tr><th>Date</th><th>Title</th><th>Category</th><th>Type</th><th>Amount</th><th>Actions</th></tr>
{% for t in rows %}<tr><td>{{ t.date }}</td><td>{{ t.title }}<div class="small text-muted">{{ t.note }}</div></td><td>{{ t.category }}</td>
<td><span class="badge bg-{{ 'success' if t.type=='income' else 'danger' }}">{{ t.type }}</span></td><td>{{ t.amount|money }}</td>
<td class="text-nowrap"><a class="btn btn-sm btn-outline-secondary" href="{{ url_for('add_'+t.type, tid=t.id) }}">Edit</a>
<form method="post" action="{{ url_for('delete',kind='tx',item=t.id) }}" class="d-inline" onsubmit="return confirm('Delete this transaction?')"><button class="btn btn-sm btn-outline-danger">Delete</button></form></td></tr>
{% else %}<tr><td colspan="6">No matching transactions.</td></tr>{% endfor %}
</table>
<ul class="pagination mb-0 flex-wrap">{% for p in range(1,pages+1) %}<li class="page-item {{ 'active' if p==page }}"><a class="page-link" href="{{ url_for('transactions', page=p, **args) }}">{{ p }}</a></li>{% endfor %}</ul>
</div>
{% endblock %}
'''

app.jinja_loader = DictLoader(TEMPLATES)
init_db()

if __name__ == "__main__":
    app.run(debug=False)