import csv
import io
import os
import secrets
from datetime import datetime
from functools import wraps

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__, template_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))
app.secret_key = os.getenv("MOCK_PORTAL_SECRET", secrets.token_hex(24))

# Two users so concurrency tests can prove zero cookie/session leakage
USERS = {
    "demo": {"password": "demo123", "display_name": "Demo Ops User", "role": "Operations Lead"},
    "alice": {"password": "alice123", "display_name": "Alice Analyst", "role": "Procurement Analyst"},
}

# Global break mode for deterministic fault-injection demos
BREAK_STATE = {"mode": "normal", "updated_at": None}
VALID_BREAK_MODES = {"normal", "rename", "move", "modal", "remove"}

# 25 sample rows for 5-page paginated table
VENDORS_DATA = [
    {
        "id": f"VND-{1001 + i}",
        "name": f"Apex Partner {i + 1:02d}",
        "category": ["Cloud", "Logistics", "SaaS", "Security", "Consulting"][i % 5],
        "city": ["Ahmedabad", "Vadodara", "Mumbai", "Pune", "Bengaluru"][i % 5],
        "status": "Active" if i % 4 != 3 else "Pending",
        "score": 82 + (i * 3) % 18,
    }
    for i in range(25)
]

SUBMITTED_VENDORS = []
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


@app.context_processor
def inject_globals():
    return {
        "break_mode": BREAK_STATE["mode"],
        "current_user": session.get("user"),
        "current_user_info": USERS.get(session.get("user", ""), {}),
    }


@app.route("/health")
def health():
    return jsonify({"status": "ok", "break_mode": BREAK_STATE["mode"]})


@app.route("/")
def index():
    if "user" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = USERS.get(username)
        if user and user["password"] == password:
            session["user"] = username
            next_url = request.args.get("next") or url_for("dashboard")
            return redirect(next_url)
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    page = max(1, min(5, int(request.args.get("page", 1))))
    per_page = 5
    start = (page - 1) * per_page
    rows = VENDORS_DATA[start : start + per_page]
    total_pages = (len(VENDORS_DATA) + per_page - 1) // per_page
    return render_template(
        "dashboard.html",
        rows=rows,
        page=page,
        total_pages=total_pages,
        total_rows=len(VENDORS_DATA),
    )


@app.route("/vendor/step1", methods=["GET", "POST"])
@login_required
def vendor_step1():
    if request.method == "POST":
        draft = session.get("vendor_draft", {})
        draft.update(
            {
                "company_name": request.form.get("company_name", "").strip(),
                "contact_name": request.form.get("contact_name", "").strip(),
                "email": request.form.get("email", "").strip(),
                "phone": request.form.get("phone", "").strip(),
                "category": request.form.get("category", "").strip(),
                "inc_date": request.form.get("inc_date", "").strip(),
                "agreed": bool(request.form.get("agreed")),
            }
        )
        session["vendor_draft"] = draft
        return redirect(url_for("vendor_step2"))
    return render_template("vendor_step1.html", draft=session.get("vendor_draft", {}))


@app.route("/vendor/step2", methods=["GET", "POST"])
@login_required
def vendor_step2():
    if request.method == "POST":
        draft = session.get("vendor_draft", {})
        draft.update(
            {
                "address": request.form.get("address", "").strip(),
                "city": request.form.get("city", "").strip(),
                "state": request.form.get("state", "").strip(),
                "postal_code": request.form.get("postal_code", "").strip(),
                "tax_id": request.form.get("tax_id", "").strip(),
            }
        )
        file = request.files.get("document")
        if file and file.filename:
            safe_name = os.path.basename(file.filename)
            dest = os.path.join(UPLOAD_DIR, f"{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{safe_name}")
            file.save(dest)
            draft["uploaded_file"] = safe_name
        session["vendor_draft"] = draft
        return redirect(url_for("vendor_step3"))
    return render_template("vendor_step2.html", draft=session.get("vendor_draft", {}))


@app.route("/vendor/step3", methods=["GET", "POST"])
@login_required
def vendor_step3():
    draft = session.get("vendor_draft", {})
    if request.method == "POST":
        record = {
            **draft,
            "submitted_by": session.get("user"),
            "submitted_at": datetime.utcnow().isoformat(),
            "break_mode": BREAK_STATE["mode"],
        }
        SUBMITTED_VENDORS.append(record)
        session["last_submission"] = record
        session.pop("vendor_draft", None)
        return redirect(url_for("vendor_success"))
    return render_template("vendor_step3.html", draft=draft)


@app.route("/vendor/success")
@login_required
def vendor_success():
    return render_template("vendor_success.html", record=session.get("last_submission", {}))


@app.route("/iframe-page")
@login_required
def iframe_page():
    return render_template("iframe_page.html")


@app.route("/iframe-content", methods=["GET", "POST"])
@login_required
def iframe_content():
    ack = None
    if request.method == "POST":
        code = request.form.get("partner_code", "").strip()
        ack = f"Partner code '{code}' verified inside iframe."
    return render_template("iframe_content.html", ack=ack)


@app.route("/downloads")
@login_required
def downloads():
    return render_template("downloads.html", submissions=SUBMITTED_VENDORS[-10:])


@app.route("/downloads/vendors.csv")
@login_required
def download_vendors_csv():
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["id", "name", "category", "city", "status", "score"])
    writer.writeheader()
    writer.writerows(VENDORS_DATA)
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=vendors.csv"},
    )


@app.route("/react-form")
def react_form():
    # Intentionally accessible without login so the Chrome Extension can be demoed effortlessly
    return render_template("react_form.html")


@app.route("/api/whoami")
def whoami():
    return jsonify({"user": session.get("user"), "authenticated": "user" in session})


@app.route("/admin/status")
def admin_status():
    return jsonify(BREAK_STATE)


@app.route("/admin/break", methods=["POST", "GET"])
def admin_break():
    mode = request.args.get("mode", "rename").strip().lower()
    if mode not in VALID_BREAK_MODES:
        return jsonify({"error": f"Invalid mode. Use one of {sorted(VALID_BREAK_MODES)}"}), 400
    BREAK_STATE["mode"] = mode
    BREAK_STATE["updated_at"] = datetime.utcnow().isoformat()
    return jsonify({"status": "updated", **BREAK_STATE})


@app.route("/admin/reset", methods=["POST", "GET"])
def admin_reset():
    BREAK_STATE["mode"] = "normal"
    BREAK_STATE["updated_at"] = datetime.utcnow().isoformat()
    return jsonify({"status": "reset", **BREAK_STATE})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("MOCK_PORTAL_PORT", "5001")), debug=False)
