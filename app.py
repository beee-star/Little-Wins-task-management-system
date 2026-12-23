"""Little Wins: personal chores and shared household planner."""
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from functools import wraps

from flask import (  # pyright: ignore[reportMissingImports]
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import (  # pyright: ignore[reportMissingImports]
    check_password_hash,
    generate_password_hash,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "chores.db")
PRIORITIES = {"low", "medium", "high"}
CATEGORIES = {"cleaning", "cooking", "shopping", "maintenance", "laundry", "other"}
RECURRENCES = {"none", "daily", "weekly", "monthly"}

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-this-before-deploying"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)

@contextmanager
def db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database():
    with db_connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS households (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            invite_code TEXT NOT NULL UNIQUE,
            created_by INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS household_members (
            household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('owner', 'member')),
            joined_at TEXT NOT NULL,
            PRIMARY KEY (household_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS chores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            due_date TEXT,
            priority TEXT NOT NULL DEFAULT 'medium',
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            household_id INTEGER REFERENCES households(id) ON DELETE CASCADE,
            assigned_to INTEGER REFERENCES users(id) ON DELETE SET NULL
        );
        """)
        # Upgrade databases created by the original single-user version.
        columns = {row[1] for row in db.execute("PRAGMA table_info(chores)")}
        for column, definition in (
            ("user_id", "INTEGER REFERENCES users(id) ON DELETE CASCADE"),
            ("household_id", "INTEGER REFERENCES households(id) ON DELETE CASCADE"),
            ("assigned_to", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ):
            if column not in columns:
                db.execute(f"ALTER TABLE chores ADD COLUMN {column} {definition}")
        # Additive migrations: keep all existing users, chores and household records.
        columns = {row[1] for row in db.execute("PRAGMA table_info(chores)")}
        for column, definition in (("category", "TEXT NOT NULL DEFAULT 'other'"), ("recurrence", "TEXT NOT NULL DEFAULT 'none'")):
            if column not in columns:
                db.execute(f"ALTER TABLE chores ADD COLUMN {column} {definition}")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS shopping_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
            added_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL,
            quantity TEXT NOT NULL DEFAULT '1', purchased INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS household_expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
            added_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, title TEXT NOT NULL,
            amount REAL NOT NULL CHECK(amount >= 0), category TEXT NOT NULL DEFAULT 'Other', spent_on TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chore_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT, household_id INTEGER, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            chore_id INTEGER, action TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            theme TEXT NOT NULL DEFAULT 'light'
        );
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_chores_user ON chores(user_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_chores_household ON chores(household_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_shopping_household ON shopping_items(household_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_expenses_household ON household_expenses(household_id)")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    with db_connection() as db:
        row = db.execute("SELECT id, name, email, is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def login_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not current_user():
            if request.path.startswith("/api/"):
                return error("Please sign in to continue.", 401)
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapped


def error(message, status=400):
    return jsonify({"error": message}), status


def valid_date(value):
    if not value:
        return True
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def selected_household_id():
    value = session.get("household_id")
    return int(value) if value else None


def user_is_member(db, household_id, user_id):
    return db.execute(
        "SELECT 1 FROM household_members WHERE household_id = ? AND user_id = ?",
        (household_id, user_id),
    ).fetchone() is not None


def chore_scope(db, user_id):
    household_id = selected_household_id()
    if household_id:
        if not user_is_member(db, household_id, user_id):
            session.pop("household_id", None)
            household_id = None
        else:
            return "household_id = ?", (household_id,)
    return "user_id = ? AND household_id IS NULL", (user_id,)


def chore_json(row):
    item = dict(row)
    item["completed"] = bool(item["completed"])
    return item


@app.get("/")
@login_required
def home():
    return render_template("index.html", user=current_user())


@app.get("/login")
def login():
    if current_user():
        return redirect(url_for("home"))
    return render_template("auth.html", mode="login")


@app.post("/login")
def login_submit():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    with db_connection() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return render_template("auth.html", mode="login", error="Email or password is incorrect."), 401
    session.clear()
    session["user_id"] = user["id"]
    return redirect(url_for("home"))


@app.get("/register")
def register():
    if current_user():
        return redirect(url_for("home"))
    return render_template("auth.html", mode="register")


@app.post("/register")
def register_submit():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if len(name) < 2 or len(name) > 80:
        return render_template("auth.html", mode="register", error="Enter a name between 2 and 80 characters."), 400
    if "@" not in email or len(email) > 254:
        return render_template("auth.html", mode="register", error="Enter a valid email address."), 400
    if len(password) < 8:
        return render_template("auth.html", mode="register", error="Use a password with at least 8 characters."), 400
    try:
        with db_connection() as db:
            cursor = db.execute(
                "INSERT INTO users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (name, email, generate_password_hash(password), now_iso()),
            )
            user_id = cursor.lastrowid
            # Claim unassigned chores from the legacy single-user database for the first account.
            if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1:
                db.execute("UPDATE chores SET user_id = ? WHERE user_id IS NULL AND household_id IS NULL", (user_id,))
    except sqlite3.IntegrityError:
        return render_template("auth.html", mode="register", error="An account with that email already exists."), 409
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("home"))


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "app": "Little Wins"})


@app.get("/api/me")
@login_required
def me():
    user = current_user()
    with db_connection() as db:
        households = db.execute("""
            SELECT h.id, h.name, h.invite_code, hm.role
            FROM households h JOIN household_members hm ON hm.household_id = h.id
            WHERE hm.user_id = ? ORDER BY h.name COLLATE NOCASE
        """, (user["id"],)).fetchall()
    return jsonify({"user": user, "households": [dict(h) for h in households], "active_household_id": selected_household_id()})


@app.post("/api/households")
@login_required
def create_household():
    data = request.get_json(silent=True) or {}
    name = data.get("name", "")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
        return error("Enter a household name (up to 80 characters).")
    user = current_user()
    with db_connection() as db:
        code = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8].upper()
        cursor = db.execute("INSERT INTO households (name, invite_code, created_by, created_at) VALUES (?, ?, ?, ?)", (name.strip(), code, user["id"], now_iso()))
        household_id = cursor.lastrowid
        db.execute("INSERT INTO household_members (household_id, user_id, role, joined_at) VALUES (?, ?, 'owner', ?)", (household_id, user["id"], now_iso()))
    session["household_id"] = household_id
    return jsonify({"id": household_id, "name": name.strip(), "invite_code": code, "role": "owner"}), 201


@app.post("/api/households/join")
@login_required
def join_household():
    data = request.get_json(silent=True) or {}
    code = data.get("invite_code", "")
    if not isinstance(code, str) or not code.strip():
        return error("Enter a household invite code.")
    user = current_user()
    with db_connection() as db:
        household = db.execute("SELECT * FROM households WHERE invite_code = ?", (code.strip().upper(),)).fetchone()
        if not household:
            return error("That invite code was not found.", 404)
        db.execute("INSERT OR IGNORE INTO household_members (household_id, user_id, role, joined_at) VALUES (?, ?, 'member', ?)", (household["id"], user["id"], now_iso()))
    session["household_id"] = household["id"]
    return jsonify({"id": household["id"], "name": household["name"], "invite_code": household["invite_code"], "role": "member"})


@app.post("/api/households/select")
@login_required
def select_household():
    data = request.get_json(silent=True) or {}
    household_id = data.get("household_id")
    user = current_user()
    if household_id in (None, "", "personal"):
        session.pop("household_id", None)
        return jsonify({"active_household_id": None})
    try:
        household_id = int(household_id)
    except (TypeError, ValueError):
        return error("Choose a valid household.")
    with db_connection() as db:
        if not user_is_member(db, household_id, user["id"]):
            return error("You are not a member of that household.", 403)
        household = db.execute("SELECT id, name FROM households WHERE id = ?", (household_id,)).fetchone()
    session["household_id"] = household_id
    return jsonify({"active_household_id": household_id, "name": household["name"]})


@app.get("/api/chores")
@login_required
def list_chores():
    user = current_user()
    with db_connection() as db:
        where, params = chore_scope(db, user["id"])
        rows = db.execute(f"""SELECT c.*, u.name AS assigned_name FROM chores c
            LEFT JOIN users u ON u.id = c.assigned_to WHERE {where}
            ORDER BY c.completed ASC, c.due_date IS NULL, c.due_date ASC, c.id DESC""", params).fetchall()
    return jsonify([chore_json(row) for row in rows])


@app.post("/api/chores")
@login_required
def create_chore():
    data = request.get_json(silent=True) or {}
    title = data.get("title", "")
    if not isinstance(title, str) or not title.strip():
        return error("Please enter a chore name.")
    if len(title.strip()) > 120:
        return error("Chore names must be 120 characters or fewer.")
    description = data.get("description", "")
    if not isinstance(description, str) or len(description) > 500:
        return error("Description must be text with 500 characters or fewer.")
    priority = data.get("priority", "medium")
    if not isinstance(priority, str) or priority not in PRIORITIES:
        return error("Choose a valid priority.")
    category = data.get("category", "other")
    recurrence = data.get("recurrence", "none")
    if not isinstance(category, str) or not isinstance(recurrence, str) or category not in CATEGORIES or recurrence not in RECURRENCES:
        return error("Choose a valid category and recurrence.")
    due_date = data.get("due_date") or None
    if due_date is not None and not valid_date(due_date):
        return error("Enter a valid due date.")
    user = current_user()
    household_id = selected_household_id()
    assigned_to = data.get("assigned_to")
    with db_connection() as db:
        if household_id and not user_is_member(db, household_id, user["id"]):
            return error("You are not a member of this household.", 403)
        if assigned_to:
            try:
                assigned_to = int(assigned_to)
            except (TypeError, ValueError):
                return error("Choose a valid household member.")
            if not household_id or not user_is_member(db, household_id, assigned_to):
                return error("The assignee must belong to this household.")
        cursor = db.execute("""INSERT INTO chores (title, description, due_date, priority, created_at, user_id, household_id, assigned_to, category, recurrence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (title.strip(), description.strip(), due_date, priority, now_iso(), user["id"] if not household_id else None, household_id, assigned_to, category, recurrence))
        db.execute("INSERT INTO chore_activity (household_id, user_id, chore_id, action, details, created_at) VALUES (?, ?, ?, 'created', ?, ?)", (household_id, user["id"], cursor.lastrowid, title.strip(), now_iso()))
        row = db.execute("SELECT c.*, u.name AS assigned_name FROM chores c LEFT JOIN users u ON u.id = c.assigned_to WHERE c.id = ?", (cursor.lastrowid,)).fetchone()
    return jsonify(chore_json(row)), 201


def get_scoped_chore(db, chore_id, user_id):
    where, params = chore_scope(db, user_id)
    return db.execute(f"SELECT * FROM chores WHERE id = ? AND {where}", (chore_id, *params)).fetchone()


@app.patch("/api/chores/<int:chore_id>")
@login_required
def update_chore(chore_id):
    data = request.get_json(silent=True)
    allowed = {"title", "description", "due_date", "priority", "completed", "assigned_to", "category", "recurrence"}
    if not isinstance(data, dict) or not data or set(data) - allowed:
        return error("No valid chore changes were provided.")
    updates = {}
    if "title" in data:
        if not isinstance(data["title"], str) or not data["title"].strip() or len(data["title"].strip()) > 120:
            return error("Enter a chore name up to 120 characters.")
        updates["title"] = data["title"].strip()
    if "description" in data:
        if not isinstance(data["description"], str) or len(data["description"]) > 500:
            return error("Description must be text with 500 characters or fewer.")
        updates["description"] = data["description"].strip()
    if "priority" in data:
        if not isinstance(data["priority"], str) or data["priority"] not in PRIORITIES:
            return error("Choose a valid priority.")
        updates["priority"] = data["priority"]
    if "due_date" in data:
        if data["due_date"] and not valid_date(data["due_date"]):
            return error("Enter a valid due date.")
        updates["due_date"] = data["due_date"] or None
    if "category" in data:
        if not isinstance(data["category"], str) or data["category"] not in CATEGORIES: return error("Choose a valid category.")
        updates["category"] = data["category"]
    if "recurrence" in data:
        if not isinstance(data["recurrence"], str) or data["recurrence"] not in RECURRENCES: return error("Choose a valid recurrence.")
        updates["recurrence"] = data["recurrence"]
    if "completed" in data:
        if not isinstance(data["completed"], bool):
            return error("Completed must be true or false.")
        updates["completed"] = int(data["completed"])
    user = current_user()
    with db_connection() as db:
        existing = get_scoped_chore(db, chore_id, user["id"])
        if not existing:
            return error("Chore not found in this list.", 404)
        if "assigned_to" in data:
            assignee = data["assigned_to"]
            if assignee in (None, ""):
                updates["assigned_to"] = None
            else:
                try:
                    assignee = int(assignee)
                except (TypeError, ValueError):
                    return error("Choose a valid household member.")
                if not existing["household_id"] or not user_is_member(db, existing["household_id"], assignee):
                    return error("The assignee must belong to this household.")
                updates["assigned_to"] = assignee
        if updates:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            db.execute(f"UPDATE chores SET {assignments} WHERE id = ?", (*updates.values(), chore_id))
            if "completed" in updates:
                db.execute("INSERT INTO chore_activity (household_id, user_id, chore_id, action, details, created_at) VALUES (?, ?, ?, ?, ?, ?)", (existing["household_id"], user["id"], chore_id, "completed" if updates["completed"] else "reopened", existing["title"], now_iso()))
                # Create the next occurrence only when a recurring chore is newly completed.
                if updates["completed"] == 1 and not existing["completed"] and existing["recurrence"] != "none" and existing["due_date"]:
                    from datetime import timedelta
                    old_date = date.fromisoformat(existing["due_date"])
                    if existing["recurrence"] == "daily": next_date = old_date + timedelta(days=1)
                    elif existing["recurrence"] == "weekly": next_date = old_date + timedelta(days=7)
                    else:
                        month = old_date.month % 12 + 1
                        year = old_date.year + (1 if old_date.month == 12 else 0)
                        import calendar
                        next_date = date(year, month, min(old_date.day, calendar.monthrange(year, month)[1]))
                    already = db.execute("SELECT 1 FROM chores WHERE title=? AND due_date=? AND COALESCE(user_id,0)=COALESCE(?,0) AND COALESCE(household_id,0)=COALESCE(?,0)", (existing["title"], next_date.isoformat(), existing["user_id"], existing["household_id"])).fetchone()
                    if not already:
                        db.execute("""INSERT INTO chores (title, description, due_date, priority, completed, created_at, user_id, household_id, assigned_to, category, recurrence)
                            VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)""", (existing["title"], existing["description"], next_date.isoformat(), existing["priority"], now_iso(), existing["user_id"], existing["household_id"], existing["assigned_to"], existing["category"], existing["recurrence"]))
        row = db.execute("SELECT c.*, u.name AS assigned_name FROM chores c LEFT JOIN users u ON u.id = c.assigned_to WHERE c.id = ?", (chore_id,)).fetchone()
    return jsonify(chore_json(row))


@app.delete("/api/chores/<int:chore_id>")
@login_required
def delete_chore(chore_id):
    user = current_user()
    with db_connection() as db:
        existing = get_scoped_chore(db, chore_id, user["id"])
        if not existing:
            return error("Chore not found in this list.", 404)
        db.execute("DELETE FROM chores WHERE id = ?", (chore_id,))
    return jsonify({"deleted": True})


@app.get("/api/dashboard")
@login_required
def dashboard_stats():
    user = current_user()
    with db_connection() as db:
        where, params = chore_scope(db, user["id"])
        stats = db.execute(f"SELECT COUNT(*) total, SUM(CASE WHEN completed=1 THEN 1 ELSE 0 END) done, SUM(CASE WHEN completed=0 AND due_date < ? THEN 1 ELSE 0 END) overdue, SUM(CASE WHEN completed=0 AND due_date >= ? AND due_date <= ? THEN 1 ELSE 0 END) upcoming FROM chores WHERE {where}", (date.today().isoformat(), date.today().isoformat(), date.today().isoformat(), *params)).fetchone()
        rows = db.execute(f"SELECT category, COUNT(*) count FROM chores WHERE {where} GROUP BY category", params).fetchall()
    result = dict(stats)
    result["done"] = result["done"] or 0
    result["overdue"] = result["overdue"] or 0
    result["upcoming"] = result["upcoming"] or 0
    result["completion_rate"] = round(result["done"] * 100 / result["total"]) if result["total"] else 0
    result["categories"] = [dict(r) for r in rows]
    return jsonify(result)


@app.get("/api/members")
@login_required
def household_members():
    user = current_user(); household_id = selected_household_id()
    if not household_id: return error("Choose a household to view its members.", 400)
    with db_connection() as db:
        if not user_is_member(db, household_id, user["id"]): return error("You are not a member of this household.", 403)
        rows = db.execute("""SELECT u.id, u.name, u.email, hm.role, hm.joined_at,
            (SELECT COUNT(*) FROM chores c WHERE c.household_id=hm.household_id AND c.assigned_to=u.id AND c.completed=1) completed_count,
            (SELECT COUNT(*) FROM chores c WHERE c.household_id=hm.household_id AND c.assigned_to=u.id AND c.completed=0) pending_count
            FROM household_members hm JOIN users u ON u.id=hm.user_id WHERE hm.household_id=? ORDER BY CASE hm.role WHEN 'owner' THEN 0 ELSE 1 END, u.name""", (household_id,)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.delete("/api/members/<int:member_id>")
@login_required
def remove_household_member(member_id):
    user=current_user(); household_id=selected_household_id()
    if not household_id: return error("Choose a household first.")
    with db_connection() as db:
        me=db.execute("SELECT role FROM household_members WHERE household_id=? AND user_id=?", (household_id,user["id"])).fetchone()
        target=db.execute("SELECT role FROM household_members WHERE household_id=? AND user_id=?", (household_id,member_id)).fetchone()
        if not me or me["role"] != "owner": return error("Only the household owner can manage members.",403)
        if not target: return error("Member not found.",404)
        if member_id == user["id"]: return error("Transfer ownership before leaving as the owner.")
        db.execute("DELETE FROM household_members WHERE household_id=? AND user_id=?", (household_id,member_id))
        db.execute("UPDATE chores SET assigned_to=NULL WHERE household_id=? AND assigned_to=?", (household_id,member_id))
    return jsonify({"removed":True})


@app.route("/api/shopping", methods=["GET","POST"])
@login_required
def shopping_list():
    user=current_user(); household_id=selected_household_id()
    if not household_id: return error("Shopping lists are available inside a shared household.")
    with db_connection() as db:
        if not user_is_member(db,household_id,user["id"]): return error("You are not a member of this household.",403)
        if request.method == "GET":
            rows=db.execute("SELECT s.*,u.name AS added_by_name FROM shopping_items s JOIN users u ON u.id=s.added_by WHERE household_id=? ORDER BY purchased ASC, id DESC",(household_id,)).fetchall()
            return jsonify([{**dict(r),"purchased":bool(r["purchased"])} for r in rows])
        data=request.get_json(silent=True) or {}; name=data.get("name",""); quantity=data.get("quantity","1")
        if not isinstance(name,str) or not name.strip() or len(name)>120: return error("Enter an item name up to 120 characters.")
        cur=db.execute("INSERT INTO shopping_items (household_id,added_by,name,quantity,created_at) VALUES (?,?,?,?,?)",(household_id,user["id"],name.strip(),str(quantity)[:30],now_iso()))
        return jsonify({"id":cur.lastrowid,"name":name.strip(),"quantity":str(quantity),"purchased":False}),201


@app.patch("/api/shopping/<int:item_id>")
@login_required
def update_shopping_item(item_id):
    user=current_user(); household_id=selected_household_id(); data=request.get_json(silent=True) or {}
    if not household_id: return error("Choose a household first.")
    if set(data) != {"purchased"} or not isinstance(data["purchased"],bool): return error("Invalid shopping-list update.")
    with db_connection() as db:
        if not user_is_member(db,household_id,user["id"]): return error("Not a household member.",403)
        cur=db.execute("UPDATE shopping_items SET purchased=? WHERE id=? AND household_id=?",(int(data["purchased"]),item_id,household_id))
        if not cur.rowcount: return error("Item not found.",404)
    return jsonify({"updated":True})


@app.delete("/api/shopping/<int:item_id>")
@login_required
def delete_shopping_item(item_id):
    user=current_user(); household_id=selected_household_id()
    if not household_id: return error("Choose a household first.")
    with db_connection() as db:
        if not user_is_member(db,household_id,user["id"]): return error("Not a household member.",403)
        cur=db.execute("DELETE FROM shopping_items WHERE id=? AND household_id=?",(item_id,household_id))
        if not cur.rowcount: return error("Item not found.",404)
    return jsonify({"deleted":True})


@app.route("/api/expenses", methods=["GET","POST"])
@login_required
def household_expenses():
    user=current_user(); household_id=selected_household_id()
    if not household_id: return error("Expenses are available inside a shared household.")
    with db_connection() as db:
        if not user_is_member(db,household_id,user["id"]): return error("Not a household member.",403)
        if request.method == "GET":
            rows=db.execute("SELECT e.*,u.name AS added_by_name FROM household_expenses e JOIN users u ON u.id=e.added_by WHERE household_id=? ORDER BY spent_on DESC,id DESC",(household_id,)).fetchall()
            return jsonify([dict(r) for r in rows])
        data=request.get_json(silent=True) or {}; title=data.get("title",""); amount=data.get("amount"); spent_on=data.get("spent_on") or date.today().isoformat(); category=data.get("category","Other")
        try: amount=float(amount)
        except (TypeError,ValueError): return error("Enter a valid expense amount.")
        if amount < 0 or amount > 100000000: return error("Enter a valid non-negative amount.")
        if not isinstance(title,str) or not title.strip() or len(title)>120 or not valid_date(spent_on): return error("Enter a valid title and date.")
        cur=db.execute("INSERT INTO household_expenses (household_id,added_by,title,amount,category,spent_on,created_at) VALUES (?,?,?,?,?,?,?)",(household_id,user["id"],title.strip(),amount,str(category)[:40],spent_on,now_iso()))
        return jsonify({"id":cur.lastrowid,"title":title.strip(),"amount":amount,"category":category,"spent_on":spent_on}),201


@app.delete("/api/expenses/<int:expense_id>")
@login_required
def delete_expense(expense_id):
    user=current_user(); household_id=selected_household_id()
    if not household_id: return error("Choose a household first.")
    with db_connection() as db:
        if not user_is_member(db,household_id,user["id"]): return error("Not a household member.",403)
        cur=db.execute("DELETE FROM household_expenses WHERE id=? AND household_id=? AND (added_by=? OR EXISTS (SELECT 1 FROM household_members WHERE household_id=? AND user_id=? AND role='owner'))",(expense_id,household_id,user["id"],household_id,user["id"]))
        if not cur.rowcount: return error("Expense not found or you do not have permission to delete it.",404)
    return jsonify({"deleted":True})


@app.get("/api/activity")
@login_required
def activity_feed():
    user=current_user(); household_id=selected_household_id()
    with db_connection() as db:
        if household_id and user_is_member(db,household_id,user["id"]):
            rows=db.execute("SELECT a.*,u.name FROM chore_activity a JOIN users u ON u.id=a.user_id WHERE a.household_id=? ORDER BY a.id DESC LIMIT 30",(household_id,)).fetchall()
        else:
            rows=db.execute("SELECT a.*,u.name FROM chore_activity a JOIN users u ON u.id=a.user_id WHERE a.user_id=? AND a.household_id IS NULL ORDER BY a.id DESC LIMIT 30",(user["id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.patch("/api/profile")
@login_required
def update_profile():
    user=current_user(); data=request.get_json(silent=True) or {}; name=data.get("name")
    if not isinstance(name,str) or len(name.strip())<2 or len(name.strip())>80: return error("Enter a name between 2 and 80 characters.")
    with db_connection() as db: db.execute("UPDATE users SET name=? WHERE id=?",(name.strip(),user["id"]))
    return jsonify({"name":name.strip()})


@app.get("/api/preferences")
@login_required
def get_preferences():
    user=current_user()
    with db_connection() as db:
        row=db.execute("SELECT theme FROM user_preferences WHERE user_id=?",(user["id"],)).fetchone()
    return jsonify({"theme": row["theme"] if row else "light"})


@app.patch("/api/preferences")
@login_required
def update_preferences():
    user=current_user(); data=request.get_json(silent=True) or {}; theme=data.get("theme")
    if theme not in {"light","dark"}: return error("Choose light or dark theme.")
    with db_connection() as db: db.execute("INSERT INTO user_preferences(user_id,theme) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET theme=excluded.theme",(user["id"],theme))
    return jsonify({"theme":theme})



initialize_database()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=os.environ.get("FLASK_DEBUG") == "1")
