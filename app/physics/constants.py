"""
Physical constants for Earth and orbital mechanics.
All values in kilometer-based units (km, seconds, kg).
"""

import numpy as np
from typing import List, Tuple

# Earth's gravitational parameter (mu = GM) [km^3/s^2]
MU_EARTH = 398600.4418

# Earth's equatorial radius [km]
R_EARTH = 6378.137

# Earth's J2 oblateness coefficient (dimensionless)
J2_EARTH = 1.08263e-3

# Standard gravitational acceleration [km/s^2]
G_STANDARD = 0.00980665

# Earth rotation rate [rad/s]
OMEGA_EARTH = 7.292115e-5

# Propulsion constants
M_DRY = 500.0  # Dry mass [kg]
M_FUEL_INIT = 50.0  # Initial fuel mass [kg]
ISP = 300.0  # Specific impulse [s]
G0 = 0.00980665  # Standard gravity for Isp [km/s^2]
MAX_DV = 0.015  # Maximum delta-V per maneuver [km/s]
COOLDOWN = 600.0  # Cooldown between burns [s]

# Command latency [s]
COMMAND_LATENCY = 10.0

# Ground station network
# Each station: (name, latitude_deg, longitude_deg, altitude_km, min_elevation_deg)
GROUND_STATIONS: List[Tuple[str, float, float, float, float]] = [
    ("IIT Delhi", 28.5449, 77.1926, 0.230, 10.0),
    ("Bangalore", 12.9716, 77.5946, 0.920, 10.0),
    ("Chennai", 13.0827, 80.2707, 0.0067, 10.0),
    ("Kolkata", 22.5726, 88.3639, 0.0097, 10.0),
    ("Mumbai", 19.0760, 72.8777, 0.008, 10.0),
    ("Hyderabad", 17.3850, 78.4867, 0.505, 10.0)
]

# Station-keeping box size [km]
STATION_KEEPING_BOX = 10.0  # 10km

# Collision detection thresholds
COLLISION_WARNING_THRESHOLD = 1.0  # km
COLLISION_CRITICAL_THRESHOLD = 0.1  # km (100m)
FORECAST_HORIZON = 86400.0  # 24 hours in seconds

# Autonomous maneuver parameters
EVASION_DV_NORMAL = 0.01  # km/s for normal direction evasion
RECOVERY_THRESHOLD_RATIO = 0.8  # Recovery when within 80% of box
EOL_FUEL_THRESHOLD = 0.05  # 5% of initial fuel
GRAVEYARD_ALTITUDE_DELTA = 300.0  # 300km above nominal orbit

# Debris catalog parameters
DEBRIS_COUNT = 10000
DEBRIS_ALTITUDE_MIN = 400.0  # 400km
DEBRIS_ALTITUDE_MAX = 1400.0  # 1400km
