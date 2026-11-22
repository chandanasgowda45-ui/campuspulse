from flask import Blueprint, render_template, send_file, current_app
from database.db import get_db
from database.settings import load_settings
from analytics.report_generator import generate_summary_pdf
from analytics.esg_metrics import calculate_esg
from pathlib import Path
from datetime import datetime, timedelta
from flask_login import login_required

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/analytics")
@login_required
def analytics():
    return render_template("analytics.html")


@reports_bp.route("/esg")
@login_required
def esg():
    return render_template("esg_reports.html")


@reports_bp.route("/esg/report.pdf")
@login_required
def esg_report():
    db = get_db()
    settings = load_settings(db)
    period_sections = {}
    room_savings = []
    for period, days in (("Daily", 1), ("Weekly", 7), ("Monthly", 30)):
        rows = db.execute("""
            SELECT r.room_code,
                   COALESCE(SUM(e.estimated_kwh), 0) AS total_kwh,
                   COALESCE(SUM(e.lights_saved_kwh + e.fans_saved_kwh + e.projector_saved_kwh), 0)
                       AS saved_kwh
            FROM rooms r
            LEFT JOIN energy_readings e ON e.room_id=r.id
              AND e.timestamp >= :cutoff
            GROUP BY r.id, r.room_code
            ORDER BY r.room_code
        """, {"cutoff": datetime.now() - timedelta(days=days)}).fetchall()
        total = sum(float(row["total_kwh"]) for row in rows)
        saved = sum(float(row["saved_kwh"]) for row in rows)
        period_sections[period] = {
            "total_kwh": round(total, 3),
            "saved_kwh": round(saved, 3),
            "cost_saved": round(saved * settings["tariff_per_kwh"], 2),
            "co2_avoided": round(saved * settings["co2_kg_per_kwh"], 2),
        }
        if period == "Monthly":
            room_savings = [
                {
                    "room": row["room_code"],
                    "saved_kwh": round(float(row["saved_kwh"]), 3),
                }
                for row in rows
            ]
    total = db.execute("SELECT COALESCE(SUM(estimated_kwh), 0) FROM energy_readings").fetchone()[0]
    saved = db.execute("""SELECT COALESCE(SUM(CASE WHEN e.power_kw - 0.12 > 0
                          THEN (e.power_kw - 0.12) / 60.0 ELSE 0 END), 0)
                          FROM energy_readings e
                          WHERE (SELECT d.relay_state FROM decision_events d
                                 WHERE d.room_id=e.room_id
                                   AND d.created_at <= e.timestamp
                                 ORDER BY d.id DESC LIMIT 1) = 'OFF'""").fetchone()[0]
    appliance = {}
    for name in ("lights", "fans", "projector"):
        wasted = db.execute(f"SELECT COALESCE(SUM({name}_wasted_kwh),0) FROM energy_readings").fetchone()[0]
        appliance_saved = db.execute(f"SELECT COALESCE(SUM({name}_saved_kwh),0) FROM energy_readings").fetchone()[0]
        appliance[name] = {
            "estimated_wasted_kwh": round(float(wasted), 3),
            "estimated_saved_kwh": round(float(appliance_saved), 3),
        }
    summary = {
        "Reporting period": "All stored simulation readings",
        "Total estimated energy (kWh)": round(float(total), 3),
        "Estimated energy saved (kWh)": round(float(saved), 3),
        "Estimated monetary savings (INR)": calculate_esg(
            saved, tariff=settings["tariff_per_kwh"],
            emission_factor=settings["co2_kg_per_kwh"],
        )["estimated_cost_saved_inr"],
        "Estimated CO2e avoided (kg)": calculate_esg(
            saved, tariff=settings["tariff_per_kwh"],
            emission_factor=settings["co2_kg_per_kwh"],
        )["estimated_carbon_kg_saved"],
        "Estimated lights wasted/saved kWh": f"{appliance['lights']['estimated_wasted_kwh']} / {appliance['lights']['estimated_saved_kwh']}",
        "Estimated fans wasted/saved kWh": f"{appliance['fans']['estimated_wasted_kwh']} / {appliance['fans']['estimated_saved_kwh']}",
        "Estimated projector wasted/saved kWh": f"{appliance['projector']['estimated_wasted_kwh']} / {appliance['projector']['estimated_saved_kwh']}",
        "Data source": "SIMULATED / VIRTUAL DEMO",
        "Methodology": "Counterfactual load less standby baseline after virtual cut-off",
        "Daily summary": f"{period_sections['Daily']['total_kwh']} kWh | "
                         f"{period_sections['Daily']['saved_kwh']} saved kWh | "
                         f"{period_sections['Daily']['cost_saved']} INR | "
                         f"{period_sections['Daily']['co2_avoided']} kg CO2e",
        "Weekly summary": f"{period_sections['Weekly']['total_kwh']} kWh | "
                          f"{period_sections['Weekly']['saved_kwh']} saved kWh | "
                          f"{period_sections['Weekly']['cost_saved']} INR | "
                          f"{period_sections['Weekly']['co2_avoided']} kg CO2e",
        "Monthly summary": f"{period_sections['Monthly']['total_kwh']} kWh | "
                           f"{period_sections['Monthly']['saved_kwh']} saved kWh | "
                           f"{period_sections['Monthly']['cost_saved']} INR | "
                           f"{period_sections['Monthly']['co2_avoided']} kg CO2e",
        "Room-wise savings table": room_savings,
    }
    output = Path(current_app.root_path) / "data" / "reports" / "campuspulse_esg.pdf"
    generate_summary_pdf(output, summary)
    return send_file(output, as_attachment=True, download_name="campuspulse_esg.pdf")
