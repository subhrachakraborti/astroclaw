# AstroClaw: The future!

**A J2-perturbed orbital propagation service for the IIT Tryst'26 National Space Hackathon**

Built with Python 3.12, featuring 4th-order Runge-Kutta integration, impulsive burn scheduling, fuel mass tracking, and Line-of-Sight validation.

## Overview

**AstroClaw: The future!** is a high-performance FastAPI-based web service for simulating orbital trajectories with Earth's oblateness (J2) perturbation. It provides real-time spacecraft state management, maneuver planning with fuel constraints, and collision detection capabilities.

## Features

- **J2 Perturbation Model**: Accounts for Earth's equatorial bulge in ECI J2000 coordinates
- **RK4 Integration**: 4th-order Runge-Kutta for accurate orbital propagation
- **Impulsive Burn Logic**: Delta-V maneuver execution with Tsiolkovsky rocket equation
- **Fuel Mass Tracking**: 50kg initial fuel with consumption calculation
- **LoS Validation**: Line-of-Sight checks to ground stations (IIT Delhi)
- **CDM Warnings**: Conjunction Data Messages for collision detection
- **FastAPI Backend**: High-performance async API with auto-generated docs
- **Docker Support**: Ubuntu 22.04 + Python 3.12

## Quick Start

### Using Docker Compose

```bash
# Build and start the service
docker-compose up --build

# Access the API
# - Interactive docs: http://localhost:8000/docs
# - Health check: http://localhost:8000/health
```

### Local Development

```bash
# Create virtual environment with Python 3.12
python3.12 -m venv venv
source venv/bin/activate

# Install dependencies
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt

# Run the application
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

## Environment

- **Base Image**: `ubuntu:22.04`
- **Python**: 3.12 (from `ppa:deadsnakes/ppa`)
- **Port**: 8000 (bound to `0.0.0.0`)

The Dockerfile ensures `pip`, `setuptools`, and `wheel` are upgraded before installing requirements.

## API Usage

### 1. Telemetry Update

Update the internal physics state with high-frequency state vectors.

```bash
curl -X POST "http://localhost:8000/api/telemetry" \
  -H "Content-Type: application/json" \
  -d '{
    "state_vectors": [
      {
        "position": {"x": 6778000.0, "y": 0.0, "z": 0.0},
        "velocity": {"x": 0.0, "y": 7660.0, "z": 0.0},
        "time_offset": 0.0
      }
    ],
    "timestamp": "2024-01-15T12:00:00Z"
  }'
```

**Response:**
```json
{
  "status": "ACK",
  "processed_count": 1,
  "active_cdm_warnings": [],
  "timestamp": "2024-01-15T12:00:01Z"
}
```

### 2. Schedule Maneuvers

Schedule a sequence of impulsive burns with LoS and fuel validation.

```bash
curl -X POST "http://localhost:8000/api/maneuver/schedule" \
  -H "Content-Type: application/json" \
  -d '{
    "burns": [
      {
        "delta_v": {"x": 10.0, "y": 5.0, "z": 0.0},
        "execution_time": 3600.0,
        "burn_name": "Orbit raising burn #1"
      },
      {
        "delta_v": {"x": 0.0, "y": 15.0, "z": 0.0},
        "execution_time": 7200.0,
        "burn_name": "Circularization burn"
      }
    ],
    "validate_los": true,
    "ground_station": "IIT Delhi Ground Station"
  }'
```

**Response:**
```json
{
  "status": "SCHEDULED",
  "total_burns": 2,
  "scheduled_burns": 2,
  "validation_details": [
    {
      "burn_name": "Orbit raising burn #1",
      "execution_time": 3600.0,
      "valid": true,
      "fuel_validation": {
        "required_kg": 0.52,
        "available_kg": 50.0,
        "status": "OK"
      },
      "los_validation": {
        "in_line_of_sight": true,
        "elevation": 45.2,
        "azimuth": 123.5,
        "range": 850000.0,
        "min_elevation_required": 10.0,
        "reason": "LoS OK"
      },
      "errors": []
    }
  ],
  "total_fuel_required_kg": 1.89,
  "fuel_remaining_after_kg": 48.11,
  "timestamp": "2024-01-15T12:00:01Z"
}
```

### 3. Simulation Step

Advance simulation time, integrate physics, execute burns, and detect collisions.

```bash
curl -X POST "http://localhost:8000/api/simulate/step" \
  -H "Content-Type: application/json" \
  -d '{
    "step_seconds": 60.0,
    "detect_collisions": true,
    "collision_threshold_m": 1000.0
  }'
```

**Response:**
```json
{
  "status": "STEP_COMPLETE",
  "new_timestamp": "2024-01-15T12:01:00Z",
  "simulation_time": 3600.0,
  "current_position": {"x": 6779000.0, "y": 459600.0, "z": 0.0},
  "current_velocity": {"x": -50.0, "y": 7650.0, "z": 0.0},
  "collisions_detected": [],
  "maneuvers_executed": [
    {
      "execution_time": 3600.0,
      "delta_v": [10.0, 5.0, 0.0],
      "fuel_consumed_kg": 0.52,
      "status": "SUCCESS"
    }
  ],
  "fuel_remaining_kg": 49.48,
  "active_cdm_count": 0
}
```

### 4. Legacy Orbit Simulation

For simple orbit propagation without state management:

```bash
curl -X POST "http://localhost:8000/simulate" \
  -H "Content-Type: application/json" \
  -d '{
    "position": {"x": 6778000, "y": 0, "z": 0},
    "velocity": {"x": 0, "y": 7660, "z": 0},
    "dt": 60,
    "total_time": 5400
  }'
```

## Physics Engine

### Coordinate System

- **Frame**: Earth-Centered Inertial (ECI) J2000
- **Origin**: Earth's center of mass
- **X-axis**: Vernal equinox direction
- **Z-axis**: Earth's rotational axis (North)
- **Y-axis**: Completes right-handed system

### Equations of Motion

The orbital propagation solves:

```
r̈ = a_2body + a_J2
```

Where:
- **Two-body acceleration**: `a_2body = -μ/r³ * r`
- **J2 perturbation components** (ECI frame):
  - `a_x = (3/2) * J2 * (μ*Re²/r⁵) * x * (5*z²/r² - 1)`
  - `a_y = (3/2) * J2 * (μ*Re²/r⁵) * y * (5*z²/r² - 1)`
  - `a_z = (3/2) * J2 * (μ*Re²/r⁵) * z * (5*z²/r² - 3)`

### RK4 Integration

The 4th-order Runge-Kutta method:

```
k1 = f(t_n, y_n)
k2 = f(t_n + dt/2, y_n + dt*k1/2)
k3 = f(t_n + dt/2, y_n + dt*k2/2)
k4 = f(t_n + dt, y_n + dt*k3)
y_{n+1} = y_n + (dt/6) * (k1 + 2*k2 + 2*k3 + k4)
```

### Fuel Consumption (Tsiolkovsky Equation)

```
m_fuel = m_initial * (1 - exp(-|Δv| / (Isp * g0)))
```

Where:
- `m_fuel`: Fuel consumed [kg]
- `m_initial`: Total mass before burn [kg]
- `|Δv|`: Magnitude of velocity change [m/s]
- `Isp`: Specific impulse [s] (default: 300s)
- `g0`: Standard gravity [9.80665 m/s²]

### Constants

| Symbol | Value | Description |
|--------|-------|-------------|
| μ | 3.986004418e14 m³/s² | Earth's gravitational parameter |
| Rₑ | 6.378137e6 m | Earth's equatorial radius |
| J₂ | 1.08262668e-3 | Earth's oblateness coefficient |
| g₀ | 9.80665 m/s² | Standard gravitational acceleration |

### Ground Stations

**IIT Delhi Ground Station:**
- Latitude: 28.5449° N
- Longitude: 77.1926° E
- Altitude: 230 m
- Min Elevation: 10°

## Project Structure

```
.
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI entry point
│   ├── api/
│   │   ├── __init__.py
│   │   ├── models.py           # Pydantic schemas
│   │   └── routes.py           # API endpoints
│   └── physics/
│       ├── __init__.py
│       ├── constants.py        # Physical constants
│       └── engine.py           # RK4 + J2 + burns + fuel + LoS
├── Dockerfile                  # Ubuntu 22.04 + Python 3.12
├── docker-compose.yml          # Service orchestration
├── requirements.txt            # Python dependencies
├── LICENSE                     # MIT License
├── CODE_OF_CONDUCT.md          # Contributor Covenant
└── README.md
```

## Recommended Time Steps

| Orbit Type | Altitude | Recommended dt |
|------------|----------|----------------|
| LEO | 400-1000 km | 10-60 seconds |
| MEO | 2000-35000 km | 60-300 seconds |
| GEO | ~35786 km | 300-600 seconds |

Smaller time steps improve accuracy but increase computation time.

## Development

The application supports hot-reloading in development mode. When running with
docker-compose, changes to the `app/` directory are automatically reflected.

### Running Tests

```bash
# Add pytest to requirements and run tests
pip install pytest
pytest tests/
```

## License

MIT License - Copyright (c) 2024-2025 Subhra Chakraborti, for the IIT Tryst'26 National Space Hackathon

See [LICENSE](LICENSE) for details.

## Code of Conduct

This project adheres to the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md).

## Acknowledgments

- Built for the **IIT Tryst'26 National Space Hackathon**
- Physics engine inspired by standard orbital mechanics textbooks
- Uses [FastAPI](https://fastapi.tiangolo.com/) for the REST API
