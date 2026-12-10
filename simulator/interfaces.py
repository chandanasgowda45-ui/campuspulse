"""Sensor/simulator protocol interfaces for pluggable occupancy and energy sources."""
from typing import Any, Dict, Protocol


class OccupancySource(Protocol):
    def get_occupancy(self, room: Dict[str, Any]) -> Dict[str, Any]:
        """Return {'occupied': bool, 'occupant_count': int, 'confidence': float}."""
        ...


class EnergySource(Protocol):
    def get_power_kw(self, room: Dict[str, Any], devices: Dict[str, str]) -> float:
        """Return instantaneous power draw in kW."""
        ...
