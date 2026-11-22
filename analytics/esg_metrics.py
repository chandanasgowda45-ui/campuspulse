def calculate_esg(estimated_saved_kwh, tariff=8.0, emission_factor=0.71):
    estimated_saved_kwh = max(float(estimated_saved_kwh), 0)
    return {
        "estimated_saved_kwh": round(estimated_saved_kwh, 2),
        "estimated_cost_saved_inr": round(estimated_saved_kwh * float(tariff), 2),
        "estimated_carbon_kg_saved": round(estimated_saved_kwh * float(emission_factor), 2),
        "estimated": True,
    }
