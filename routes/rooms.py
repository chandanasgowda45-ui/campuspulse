from flask import Blueprint, render_template, jsonify
from database.db import get_db
from flask_login import login_required

rooms_bp = Blueprint("rooms", __name__)


@rooms_bp.route("/rooms")
@login_required
def rooms():
    db = get_db()
    records = db.execute("SELECT * FROM rooms ORDER BY room_code").fetchall()
    return render_template("rooms.html", rooms=records)


@rooms_bp.route("/rooms-3d")
@login_required
def rooms_3d():
    db = get_db()
    records = db.execute("SELECT * FROM rooms ORDER BY room_code").fetchall()
    return render_template("rooms_3d.html", rooms=records)

