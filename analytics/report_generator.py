from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def generate_summary_pdf(output_path, summary):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_path), pagesize=A4)
    pdf.drawString(72, 790, "CampusPulse - Estimated Energy Summary")
    y = 750
    for key, value in summary.items():
        if isinstance(value, list):
            pdf.drawString(72, y, f"{key}:")
            y -= 18
            pdf.drawString(72, y, "Room")
            pdf.drawString(180, y, "Estimated saved kWh")
            y -= 16
            for row in value:
                pdf.drawString(72, y, str(row.get("room", "")))
                pdf.drawString(180, y, str(row.get("saved_kwh", 0)))
                y -= 14
            continue
        pdf.drawString(72, y, f"{key}: {value}")
        y -= 24
        if y < 170:
            pdf.showPage()
            y = 750
    chart_rows = summary.get("Room-wise savings table", [])
    if chart_rows:
        if y > 500:
            y = 260
        pdf.drawString(72, y, "Room-wise savings chart")
        y -= 20
        maximum = max([float(row["saved_kwh"]) for row in chart_rows] or [1])
        for row in chart_rows:
            label = str(row["room"])
            saved = float(row["saved_kwh"])
            width = 320 * saved / maximum if maximum else 0
            pdf.setFillColorRGB(0.12, 0.54, 0.44)
            pdf.drawString(72, y, label)
            pdf.rect(130, y - 2, width, 8, fill=1, stroke=0)
            pdf.setFillColorRGB(0, 0, 0)
            y -= 18
    pdf.drawString(72, y - 20, "Data and savings are simulated estimates.")
    pdf.save()
    return str(output_path)
