from flask import Blueprint, render_template
from database.db import get_db
from flask_login import login_required

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@login_required
def dashboard():
    db = get_db()
    rooms = db.execute("SELECT * FROM rooms ORDER BY room_code").fetchall()
    return render_template("dashboard.html", rooms=rooms)
