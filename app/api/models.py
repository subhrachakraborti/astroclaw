"""
Pydantic models for API request/response validation.
AstroClaw: The future! - Orbital Mechanics API
"""

from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime


class Vector3D(BaseModel):
    """3D vector representation."""
    x: float = Field(..., description="X component in km or km/s")
    y: float = Field(..., description="Y component in km or km/s")
    z: float = Field(..., description="Z component in km or km/s")

    class Config:
        json_schema_extra = {
            "example": {"x": 6778.137, "y": 0.0, "z": 0.0}
        }


class RTNVector(BaseModel):
    """RTN (Radial-Transverse-Normal) frame vector representation."""
    radial: float = Field(..., description="Radial component [km/s]")
    transverse: float = Field(..., description="Transverse component [km/s]")
    normal: float = Field(..., description="Normal component [km/s]")

    class Config:
        json_schema_extra = {
            "example": {"radial": 0.0, "transverse": 0.01, "normal": 0.0}
        }


class TelemetryResponse(BaseModel):
    """Response model for telemetry query."""

    timestamp: float = Field(..., description="Simulation timestamp [s]")
    position: Vector3D = Field(..., description="Position vector [km] ECI")
    velocity: Vector3D = Field(..., description="Velocity vector [km/s] ECI")
    mass_wet: float = Field(..., description="Total wet mass [kg]")
    mass_fuel: float = Field(..., description="Fuel mass [kg]")
    mass_dry: float = Field(..., description="Dry mass [kg]")
    out_of_station_keeping: bool = Field(
        default=False,
        description="True if satellite is outside 10km station-keeping box"
    )
    has_los: bool = Field(
        default=True,
        description="True if satellite has Line-of-Sight to any ground station"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "timestamp": 100.0,
                "position": {"x": 6778.137, "y": 0.0, "z": 0.0},
                "velocity": {"x": 0.0, "y": 7.66, "z": 0.0},
                "mass_wet": 550.0,
                "mass_fuel": 50.0,
                "mass_dry": 500.0,
                "out_of_station_keeping": False,
                "has_los": True
            }
        }


class ManeuverRequest(BaseModel):
    """Request model for scheduling a maneuver in RTN frame."""

    burn_time: float = Field(
        ...,
        gt=0,
        description="Simulation time when burn should execute [seconds from start]"
    )
    dv_rtn: RTNVector = Field(
        ...,
        description="Delta-V vector in RTN frame [radial, transverse, normal] [km/s]"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "burn_time": 600.0,
                "dv_rtn": {"radial": 0.0, "transverse": 0.01, "normal": 0.0}
            }
        }


class StepRequest(BaseModel):
    """Request model for advancing simulation."""

    dt: float = Field(
        ...,
        gt=0,
        description="Time step to advance simulation [seconds]"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "dt": 60.0
            }
        }


class StepResponse(BaseModel):
    """Response model for simulation step."""

    status: str = Field(..., description="Step status")
    new_timestamp: str = Field(..., description="ISO 8601 timestamp after step")
    simulation_time: float = Field(..., description="Total simulation time elapsed [s]")
    fuel_remaining_kg: float = Field(..., description="Remaining fuel [kg]")
    maneuvers_executed: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Maneuvers executed during this step"
    )
    out_of_station_keeping: bool = Field(
        default=False,
        description="True if satellite is outside station-keeping box"
    )
    collisions_detected: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Collision warnings from this step"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "status": "STEP_COMPLETE",
                "new_timestamp": "2024-01-15T12:01:00Z",
                "simulation_time": 60.0,
                "fuel_remaining_kg": 49.5,
                "maneuvers_executed": [],
                "out_of_station_keeping": False,
                "collisions_detected": []
            }
        }

class TelemetryRequest(BaseModel):
    """Request model for telemetry updates."""

    state_vectors: List[Dict[str, Any]] = Field(
        ...,
        description="List of high-frequency state vectors with position and velocity"
    )
    timestamp: Optional[str] = Field(
        None,
        description="ISO 8601 timestamp of telemetry batch"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "state_vectors": [
                    {
                        "position": {"x": 6778.137, "y": 0.0, "z": 0.0},
                        "velocity": {"x": 0.0, "y": 7.66, "z": 0.0},
                        "time_offset": 0.0
                    }
                ],
                "timestamp": "2024-01-15T12:00:00Z"
            }
        }


class TelemetryUpdateResponse(BaseModel):
    """Response model for telemetry updates."""

    status: str = Field(..., description="Processing status")
    processed_count: int = Field(..., description="Number of state vectors processed")
    active_cdm_warnings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Active conjunction data message warnings"
    )
    timestamp: str = Field(..., description="Response timestamp")


class StateVectorInput(BaseModel):
    """Input state vector for telemetry ingestion."""
    position: Vector3D = Field(..., description="Position vector [x, y, z] in meters ECI")
    velocity: Vector3D = Field(..., description="Velocity vector [vx, vy, vz] in m/s ECI")
    timestamp: Optional[str] = Field(None, description="ISO 8601 timestamp for this state vector")


class TelemetryIngestionRequest(BaseModel):
    """Request model for high-frequency telemetry ingestion."""
    state_vectors: List[StateVectorInput] = Field(
        ...,
        description="High-frequency state vector updates"
    )
    timestamp: Optional[str] = Field(None, description="ISO 8601 timestamp of batch")

    class Config:
        json_schema_extra = {
            "example": {
                "state_vectors": [
                    {
                        "position": {"x": 6778137.0, "y": 0.0, "z": 0.0},
                        "velocity": {"x": 0.0, "y": 7660.0, "z": 0.0}
                    }
                ],
                "timestamp": "2024-01-15T12:00:00Z"
            }
        }


class CDMWarning(BaseModel):
    """Conjunction Data Message warning."""
    object_id: int = Field(..., description="ID of approaching object")
    distance_m: float = Field(..., description="Distance to object [m]")
    relative_velocity_ms: float = Field(..., description="Relative velocity [m/s]")
    risk_level: str = Field(..., description="Risk level: LOW, MEDIUM, HIGH, CRITICAL")
    timestamp: str = Field(..., description="ISO 8601 timestamp")


class TelemetryIngestionResponse(BaseModel):
    """Response model for telemetry ingestion with ACK/NACK status."""
    status: str = Field(..., description="ACK or NACK")
    processed_count: int = Field(..., description="Number of state vectors processed")
    active_cdm_warnings: List[CDMWarning] = Field(
        default_factory=list,
        description="Active conjunction data message warnings"
    )
    timestamp: str = Field(..., description="ISO 8601 timestamp")


class BurnRequest(BaseModel):
    """Single burn request for maneuver scheduling."""

    delta_v: Vector3D = Field(
        ...,
        description="Delta-V vector in km/s [ECI frame]"
    )
    execution_time: float = Field(
        ...,
        description="Simulation time when burn should execute [seconds from now]"
    )
    burn_name: Optional[str] = Field(
        None,
        description="Optional name/identifier for this burn"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "delta_v": {"x": 0.01, "y": 0.005, "z": 0.0},
                "execution_time": 3600.0,
                "burn_name": "Orbit raising burn #1"
            }
        }


class ManeuverScheduleRequest(BaseModel):
    """Request model for scheduling a sequence of burns."""

    burns: List[BurnRequest] = Field(
        ...,
        description="Sequence of impulsive burns to schedule"
    )
    validate_los: bool = Field(
        default=True,
        description="Whether to validate Line-of-Sight to ground stations"
    )
    ground_station: Optional[str] = Field(
        default="IIT Delhi Ground Station",
        description="Ground station to check LoS against"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "burns": [
                    {
                        "delta_v": {"x": 0.01, "y": 0.005, "z": 0.0},
                        "execution_time": 3600.0,
                        "burn_name": "First burn"
                    },
                    {
                        "delta_v": {"x": 0.0, "y": 0.015, "z": 0.0},
                        "execution_time": 7200.0,
                        "burn_name": "Second burn"
                    }
                ],
                "validate_los": True,
                "ground_station": "IIT Delhi Ground Station"
            }
        }


class FuelValidation(BaseModel):
    """Fuel validation result for a burn."""
    required_kg: float = Field(..., description="Fuel required for burn [kg]")
    available_kg: float = Field(..., description="Current fuel available [kg]")
    status: str = Field(..., description="Fuel status: OK or INSUFFICIENT")


class LoSValidation(BaseModel):
    """Line-of-Sight validation result."""
    in_line_of_sight: bool = Field(..., description="Whether satellite is visible")
    elevation: Optional[float] = Field(None, description="Elevation angle [degrees]")
    azimuth: Optional[float] = Field(None, description="Azimuth angle [degrees]")
    range: Optional[float] = Field(None, description="Distance to ground station [km]")
    min_elevation_required: float = Field(..., description="Minimum elevation for visibility")
    reason: str = Field(..., description="Status explanation")


class BurnValidation(BaseModel):
    """Validation result for a single burn."""
    burn_name: Optional[str] = Field(None, description="Burn identifier")
    execution_time: float = Field(..., description="Scheduled execution time")
    valid: bool = Field(..., description="Whether burn passes all validations")
    fuel_validation: FuelValidation
    los_validation: Optional[LoSValidation] = None
    errors: List[str] = Field(default_factory=list, description="Validation errors")


class ManeuverScheduleResponse(BaseModel):
    """Response model for maneuver scheduling."""

    status: str = Field(..., description="SCHEDULED or PARTIAL or FAILED")
    total_burns: int = Field(..., description="Total burns requested")
    scheduled_burns: int = Field(..., description="Number of burns successfully scheduled")
    validation_details: List[BurnValidation] = Field(
        ...,
        description="Per-burn validation results"
    )
    total_fuel_required_kg: float = Field(..., description="Total fuel needed for all burns")
    fuel_remaining_after_kg: float = Field(..., description="Projected remaining fuel")
    timestamp: str = Field(..., description="Response timestamp")


class ManeuverScheduleSingleRequest(BaseModel):
    """Request model for scheduling a single maneuver with burn_id."""
    burn_id: str = Field(..., description="Unique identifier for this burn")
    burnTime: float = Field(..., description="Simulation time when burn should execute [seconds]")
    deltaV_vector: Vector3D = Field(..., description="Delta-V vector in ECI frame [m/s]")

    class Config:
        json_schema_extra = {
            "example": {
                "burn_id": "burn_001",
                "burnTime": 600.0,
                "deltaV_vector": {"x": 10.0, "y": 0.0, "z": 5.0}
            }
        }


class ManeuverValidationResult(BaseModel):
    """Validation results for maneuver scheduling."""
    ground_station_los: bool = Field(..., description="Whether satellite has LOS to ground station network")
    sufficient_fuel: bool = Field(..., description="Whether there is sufficient fuel for the burn")
    projected_mass_remaining_kg: float = Field(..., description="Projected mass remaining after burn [kg]")
    errors: List[str] = Field(default_factory=list, description="Validation error messages")


class ManeuverScheduleSingleResponse(BaseModel):
    """Response model for single maneuver scheduling with burn_id."""
    status: str = Field(..., description="SCHEDULED or REJECTED")
    burn_id: str = Field(..., description="Unique identifier for this burn")
    validation: ManeuverValidationResult = Field(..., description="Validation results")

    class Config:
        json_schema_extra = {
            "example": {
                "status": "SCHEDULED",
                "burn_id": "burn_001",
                "validation": {
                    "ground_station_los": True,
                    "sufficient_fuel": True,
                    "projected_mass_remaining_kg": 545.5,
                    "errors": []
                }
            }
        }


class SimulationStepRequest(BaseModel):
    """Request model for advancing simulation with arbitrary time step."""

    step_seconds: float = Field(
        ...,
        gt=0,
        description="Time step to advance simulation [seconds]"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "step_seconds": 60.0
            }
        }


class CollisionWarning(BaseModel):
    """Conjunction data message warning."""
    object_id: int = Field(..., description="ID of approaching object")
    distance_km: float = Field(..., description="Current distance to object [km]")
    relative_velocity_kms: float = Field(..., description="Relative velocity [km/s]")
    miss_distance_km: float = Field(..., description="Predicted miss distance [km]")
    collision_threshold_km: float = Field(..., description="Collision threshold distance [km]")
    conjunction_risk: str = Field(..., description="Risk level: HIGH, MEDIUM, LOW")
    timestamp: str = Field(..., description="ISO 8601 timestamp")


class ExecutedManeuver(BaseModel):
    """Record of a maneuver executed during the step."""
    execution_time: float = Field(..., description="Simulation time of execution")
    delta_v: List[float] = Field(..., description="Applied delta-V vector [km/s]")
    fuel_consumed_kg: float = Field(..., description="Fuel consumed [kg]")
    status: Optional[str] = Field(None, description="SUCCESS or FAILED")
    error: Optional[str] = Field(None, description="Error message if failed")


class SimulationStepResponseFull(BaseModel):
    """Response model for simulation step (full version)."""

    status: str = Field(..., description="STEP_COMPLETE or ERROR")
    new_timestamp: str = Field(..., description="ISO 8601 timestamp after step")
    simulation_time: float = Field(..., description="Total simulation time elapsed [s]")
    current_position: Vector3D = Field(..., description="New position [km] ECI")
    current_velocity: Vector3D = Field(..., description="New velocity [km/s] ECI")
    collisions_detected: List[CollisionWarning] = Field(
        default_factory=list,
        description="Collision warnings from this step"
    )
    maneuvers_executed: List[ExecutedManeuver] = Field(
        default_factory=list,
        description="Burns executed during this step"
    )
    fuel_remaining_kg: float = Field(..., description="Remaining fuel [kg]")
    active_cdm_count: int = Field(..., description="Number of active collision warnings")


class SimulationStepResponse(BaseModel):
    """Response model for simulation step (compatibility alias)."""
    status: str = Field(..., description="STEP_COMPLETE or ERROR")
    new_timestamp: str = Field(..., description="ISO 8601 timestamp after step")
    simulation_time: float = Field(..., description="Total simulation time elapsed [s]")
    current_position: Vector3D = Field(..., description="New position [km] ECI")
    current_velocity: Vector3D = Field(..., description="New velocity [km/s] ECI")
    collisions_detected: List[CollisionWarning] = Field(
        default_factory=list,
        description="Collision warnings from this step"
    )
    maneuvers_executed: List[ExecutedManeuver] = Field(
        default_factory=list,
        description="Burns executed during this step"
    )
    fuel_remaining_kg: float = Field(..., description="Remaining fuel [kg]")
    active_cdm_count: int = Field(..., description="Number of active collision warnings")


class CollisionInfo(BaseModel):
    """Collision information for simulation step response."""
    object_id: int = Field(..., description="ID of approaching object")
    distance_m: float = Field(..., description="Distance to object [m]")
    relative_velocity_ms: float = Field(..., description="Relative velocity [m/s]")
    risk_level: str = Field(..., description="Risk level: LOW, MEDIUM, HIGH, CRITICAL")


class ManeuverExecutionInfo(BaseModel):
    """Maneuver execution information for simulation step response."""
    burn_id: Optional[str] = Field(None, description="Unique identifier for the burn")
    execution_time: float = Field(..., description="Simulation time of execution [s]")
    delta_v_ms: List[float] = Field(..., description="Applied delta-V vector [m/s]")
    fuel_consumed_kg: float = Field(..., description="Fuel consumed [kg]")


class SimulationStepV2Response(BaseModel):
    """Response model for simulation stepping with exact requirements."""
    status: str = Field(..., description="STEP_COMPLETE")
    new_timestamp: str = Field(..., description="ISO 8601 timestamp")
    collisions_detected: List[CollisionInfo] = Field(
        default_factory=list,
        description="Collisions detected during this step"
    )
    maneuvers_executed: List[ManeuverExecutionInfo] = Field(
        default_factory=list,
        description="Maneuvers executed during this step"
    )


class StateVector(BaseModel):
    """Orbital state at a specific time."""
    time: float = Field(..., description="Time since start in seconds")
    position: Vector3D = Field(..., description="Position vector [km]")
    velocity: Vector3D = Field(..., description="Velocity vector [km/s]")


class SimulationRequest(BaseModel):
    """Request model for orbital simulation endpoint."""

    position: Vector3D = Field(
        ...,
        description="Initial position vector in ECI frame [km]"
    )
    velocity: Vector3D = Field(
        ...,
        description="Initial velocity vector in ECI frame [km/s]"
    )
    dt: float = Field(
        default=60.0,
        gt=0,
        description="Integration time step in seconds (recommend 10-60s for LEO)"
    )
    total_time: float = Field(
        ...,
        gt=0,
        description="Total simulation time in seconds"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "position": {"x": 6778.137, "y": 0.0, "z": 0.0},
                "velocity": {"x": 0.0, "y": 7.66, "z": 0.0},
                "dt": 60.0,
                "total_time": 5400.0
            }
        }


class SimulationResponse(BaseModel):
    """Response model for orbital simulation endpoint."""

    states: List[StateVector] = Field(
        ...,
        description="List of state vectors at each time step"
    )
    dt: float = Field(..., description="Integration time step used")
    total_time: float = Field(..., description="Total simulation time")
    n_steps: int = Field(..., description="Number of integration steps")

    class Config:
        json_schema_extra = {
            "example": {
                "states": [
                    {
                        "time": 0.0,
                        "position": {"x": 6778.137, "y": 0.0, "z": 0.0},
                        "velocity": {"x": 0.0, "y": 7.66, "z": 0.0}
                    }
                ],
                "dt": 60.0,
                "total_time": 5400.0,
                "n_steps": 91
            }
        }


class HealthResponse(BaseModel):
    """Health check response."""
    status: str = Field(..., description="Service status")
    version: str = Field(..., description="API version")
    project: str = Field(..., description="Project name")


class SpacecraftStatusResponse(BaseModel):
    """Current spacecraft status."""
    position: Vector3D
    velocity: Vector3D
    fuel_mass_kg: float
    dry_mass_kg: float
    total_mass_kg: float
    simulation_time: float
    timestamp: str
    scheduled_burns_count: int


class SnapshotResponse(BaseModel):
    """Optimized visualization snapshot for high-density orbital data.

    Uses tuple-based format to minimize JSON serialization overhead.
    Satellites: [id, lat, lon, alt, fuel, efficiency, inclination]
    Debris: [lat, lon, alt, size, velocity]
    """
    satellites: List[Tuple[int, float, float, float, float, float, float]] = Field(
        ...,
        description="List of satellite tuples: [id, lat, lon, alt_km, fuel_kg, efficiency, inclination_deg]"
    )
    debris: List[Tuple[float, float, float, float, float]] = Field(
        ...,
        description="List of debris tuples: [lat, lon, alt_km, size_cm, velocity_kms]"
    )
    timestamp: str = Field(..., description="ISO 8601 timestamp of snapshot")
    data_generation_time_ms: float = Field(..., description="Time to generate snapshot data [ms]")
    total_objects: int = Field(..., description="Total number of space objects")

    class Config:
        json_schema_extra = {
            "example": {
                "satellites": [
                    [1, 28.6139, 77.2090, 400.0, 45.2, 0.92, 51.6],
                    [2, 28.6139, 77.2090, 450.0, 38.1, 0.88, 98.2]
                ],
                "debris": [
                    [28.5, 77.3, 420.5, 5.0, 7.5],
                    [28.7, 77.1, 415.2, 3.2, 7.6]
                ],
                "timestamp": "2024-01-15T12:00:00Z",
                "data_generation_time_ms": 15.3,
                "total_objects": 10002
            }
        }


class ConjunctionAlert(BaseModel):
    """Conjunction data message alert."""
    object_id: int = Field(..., description="ID of approaching object")
    tca_time_s: float = Field(..., description="Time of Closest Approach [seconds from now]")
    tca_time_iso: str = Field(..., description="ISO 8601 timestamp of TCA")
    miss_distance_km: float = Field(..., description="Predicted miss distance [km]")
    relative_velocity_kms: float = Field(..., description="Relative velocity at TCA [km/s]")
    probability: float = Field(..., description="Collision probability [0-1]")
    risk_level: str = Field(..., description="Risk level: LOW, MEDIUM, HIGH, CRITICAL")
    evasion_scheduled: bool = Field(..., description="Whether evasion maneuver is scheduled")
    recovery_scheduled: bool = Field(..., description="Whether recovery maneuver is scheduled")


class AutonomousStatusResponse(BaseModel):
    """Autonomous maneuver manager status."""
    enabled: bool = Field(..., description="Whether autonomous mode is enabled")
    eol_triggered: bool = Field(..., description="Whether End-of-Life has been triggered")
    evasion_scheduled: bool = Field(..., description="Whether evasion maneuver is scheduled")
    recovery_scheduled: bool = Field(..., description="Whether recovery maneuver is scheduled")
    graveyard_scheduled: bool = Field(..., description="Whether graveyard transfer is scheduled")
    active_conjunctions_count: int = Field(..., description="Number of active conjunctions")
    high_risk_conjunctions: int = Field(..., description="Number of high/critical risk conjunctions")
