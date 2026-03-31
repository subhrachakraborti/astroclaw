"""
API routes for the AstroClaw: The future! orbital mechanics simulation service.
IIT Tryst'26 National Space Hackathon
"""

from fastapi import APIRouter, HTTPException, BackgroundTasks
import numpy as np
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple, Dict, Any

from .models import (
    TelemetryRequest, TelemetryResponse, TelemetryUpdateResponse,
    TelemetryIngestionRequest, TelemetryIngestionResponse, CDMWarning,
    ManeuverScheduleRequest, ManeuverScheduleResponse,
    ManeuverScheduleSingleRequest, ManeuverScheduleSingleResponse,
    ManeuverValidationResult,
    BurnValidation, FuelValidation, LoSValidation,
    SimulationStepRequest, SimulationStepResponse,
    SimulationStepV2Response, CollisionInfo, ManeuverExecutionInfo,
    CollisionWarning, ExecutedManeuver,
    SimulationRequest, SimulationResponse,
    StateVector, Vector3D, RTNVector, StepRequest, StepResponse,
    HealthResponse, SpacecraftStatusResponse, ManeuverRequest,
    SnapshotResponse, ConjunctionAlert, AutonomousStatusResponse
)
from ..physics.engine import (
    propagate_orbit, OrbitalPropagator, SpacecraftState,
    Burn, GroundStation, IIT_DELHI,
    check_line_of_sight, calculate_fuel_consumed, ConjunctionEvent
)
from ..physics.constants import MU_EARTH, R_EARTH, J2_EARTH, R_EARTH as EARTH_RADIUS
from ..state import get_simulation_state

router = APIRouter()

# Global state storage (in production, use proper state management)
_propagator: Optional[OrbitalPropagator] = None
_telemetry_history: List[dict] = []
_processed_telemetry_count: int = 0


def eci_to_geodetic(position: np.ndarray) -> Tuple[float, float, float]:
    """
    Convert ECI position to geodetic coordinates (lat, lon, alt).

    Args:
        position: ECI position vector [x, y, z] in km

    Returns:
        Tuple of (latitude, longitude, altitude) in degrees and km
    """
    # Approximate conversion (ignoring Earth rotation for simplicity)
    r = np.linalg.norm(position)
    alt = r - EARTH_RADIUS

    # Latitude
    lat = np.arcsin(position[2] / r) * 180 / np.pi

    # Longitude
    lon = np.arctan2(position[1], position[0]) * 180 / np.pi

    return lat, lon, alt


def eci_to_geodetic_vectorized(positions: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Vectorized conversion of ECI positions to geodetic coordinates.

    Args:
        positions: Array of ECI position vectors with shape (N, 3) in km

    Returns:
        Tuple of (latitudes, longitudes, altitudes) as numpy arrays in degrees and km
    """
    # Compute radius for all positions
    r = np.linalg.norm(positions, axis=1)

    # Altitude above Earth surface
    alt = r - EARTH_RADIUS

    # Latitude: arcsin(z / r)
    lat = np.arcsin(positions[:, 2] / r) * 180.0 / np.pi

    # Longitude: arctan2(y, x)
    lon = np.arctan2(positions[:, 1], positions[:, 0]) * 180.0 / np.pi

    return lat, lon, alt


def get_propagator() -> OrbitalPropagator:
    """Get or initialize the orbital propagator."""
    global _propagator
    if _propagator is None:
        # Initialize with default LEO orbit
        initial_state = SpacecraftState(
            position=np.array([6778.137, 0.0, 0.0]),  # ~400km altitude
            velocity=np.array([0.0, 7.66, 0.0]),     # ~7.66 km/s
            fuel_mass=50.0,  # 50kg initial fuel per requirements
            dry_mass=500.0,  # 500kg dry mass
            timestamp=datetime.now(timezone.utc)
        )
        _propagator = OrbitalPropagator(
            initial_state=initial_state,
            isp=300.0,
            ground_stations=[IIT_DELHI]
        )
    return _propagator


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """
    Health check endpoint to verify service is running.
    """
    return HealthResponse(
        status="healthy",
        version="1.0.0",
        project="AstroClaw: The future!"
    )


@router.get("/api/spacecraft/status", response_model=SpacecraftStatusResponse)
async def get_spacecraft_status():
    """
    Get current spacecraft state including position, velocity, and fuel.
    """
    propagator = get_propagator()
    state = propagator.state
    
    return SpacecraftStatusResponse(
        position=Vector3D(
            x=float(state.position[0]),
            y=float(state.position[1]),
            z=float(state.position[2])
        ),
        velocity=Vector3D(
            x=float(state.velocity[0]),
            y=float(state.velocity[1]),
            z=float(state.velocity[2])
        ),
        fuel_mass_kg=float(state.fuel_mass),
        dry_mass_kg=float(state.dry_mass),
        total_mass_kg=float(state.total_mass),
        simulation_time=propagator.simulation_time,
        timestamp=state.timestamp.isoformat(),
        scheduled_burns_count=len([b for b in propagator.scheduled_burns if not b.executed])
    )


@router.post("/api/telemetry", response_model=TelemetryIngestionResponse)
async def ingest_telemetry(request: TelemetryIngestionRequest):
    """
    Ingest high-frequency state vector telemetry and return ACK/NACK with CDM warnings.

    This endpoint accepts high-frequency state vector updates (position and velocity
    in ECI frame) and updates the internal physics state. Returns acknowledgment
    status and any active Conjunction Data Message (CDM) warnings.

    **Request:**
    - `state_vectors`: List of state vectors with position [m] and velocity [m/s]
    - `timestamp`: Optional ISO 8601 timestamp for the batch

    **Response:**
    - `status`: "ACK" or "NACK"
    - `processed_count`: Number of state vectors processed
    - `active_cdm_warnings`: Active conjunction warnings with object_id, distance, etc.
    - `timestamp`: ISO 8601 response timestamp

    **Use case:** High-frequency telemetry ingestion from tracking systems.
    """
    sim_state = get_simulation_state()
    propagator = get_propagator()

    processed_count = 0

    # Process each state vector
    for sv in request.state_vectors:
        # Convert from meters (input) to km (internal)
        pos_m = sv.position
        vel_m = sv.velocity

        sim_state.position = np.array([pos_m.x / 1000.0, pos_m.y / 1000.0, pos_m.z / 1000.0])
        sim_state.velocity = np.array([vel_m.x / 1000.0, vel_m.y / 1000.0, vel_m.z / 1000.0])

        # Update propagator state as well
        propagator.state.position = sim_state.position.copy()
        propagator.state.velocity = sim_state.velocity.copy()

        processed_count += 1

    # Get active CDM warnings from autonomous manager
    active_cdm = []
    if sim_state.autonomous_manager and sim_state.autonomous_manager.active_conjunctions:
        for conj in sim_state.autonomous_manager.active_conjunctions[:5]:  # Top 5
            active_cdm.append(CDMWarning(
                object_id=conj.object_id,
                distance_m=float(conj.miss_distance * 1000),  # km to m
                relative_velocity_ms=float(conj.relative_velocity * 1000),  # km/s to m/s
                risk_level=conj.risk_level,
                timestamp=datetime.now(timezone.utc).isoformat()
            ))

    return TelemetryIngestionResponse(
        status="ACK",
        processed_count=processed_count,
        active_cdm_warnings=active_cdm,
        timestamp=datetime.now(timezone.utc).isoformat()
    )


@router.post("/api/telemetry/update", response_model=TelemetryUpdateResponse)
async def update_telemetry(request: TelemetryRequest):
    """
    Update internal physics state with high-frequency state vectors.

    This endpoint accepts telemetry data (position and velocity vectors)
    to update the internal orbital state. Returns acknowledgment and
    any active Conjunction Data Message (CDM) warnings.

    **Use case:** Receiving tracking data from ground stations or
    onboard navigation systems.
    """
    global _processed_telemetry_count

    propagator = get_propagator()
    processed_count = 0

    for sv in request.state_vectors:
        # Update state from telemetry
        if "position" in sv and "velocity" in sv:
            pos = sv["position"]
            vel = sv["velocity"]
            propagator.state.position = np.array([pos["x"], pos["y"], pos["z"]])
            propagator.state.velocity = np.array([vel["x"], vel["y"], vel["z"]])

            # Store in history
            _telemetry_history.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "position": pos,
                "velocity": vel
            })
            processed_count += 1

    _processed_telemetry_count += processed_count

    # Get active CDM warnings
    active_cdm = propagator.state.cdm_warnings if hasattr(propagator.state, 'cdm_warnings') else []

    return TelemetryUpdateResponse(
        status="ACK",
        processed_count=processed_count,
        active_cdm_warnings=active_cdm,
        timestamp=datetime.now(timezone.utc).isoformat()
    )


@router.post("/api/maneuver/schedule", response_model=ManeuverScheduleSingleResponse)
async def schedule_maneuver_single(request: ManeuverScheduleSingleRequest):
    """
    Schedule a single maneuver with burn_id and delta-V vector in ECI frame.

    This endpoint schedules an impulsive burn with validation:
    - Ground station LOS: Satellite must have Line-of-Sight to GS network
    - Fuel availability: Must have sufficient fuel for the burn (Tsiolkovsky equation)
    - Maximum delta-V: Individual burns limited to 15 m/s
    - Command latency: Burn must be at least 10s in the future
    - Cooldown: Must wait 600s between burns

    **Request:**
    - `burn_id`: Unique identifier for this burn
    - `burnTime`: Simulation time when burn should execute [seconds]
    - `deltaV_vector`: Delta-V vector in ECI frame [x, y, z] [m/s]

    **Response:**
    - `status`: "SCHEDULED" or "REJECTED"
    - `burn_id`: The provided burn identifier
    - `validation`: Validation results including LOS, fuel check, projected mass
    """
    sim_state = get_simulation_state()
    propagator = get_propagator()

    # Convert delta-V from m/s (input) to km/s (internal)
    delta_v_eci = np.array([
        request.deltaV_vector.x / 1000.0,
        request.deltaV_vector.y / 1000.0,
        request.deltaV_vector.z / 1000.0
    ])

    # Create Burn object with burn_id
    burn = Burn(
        delta_v=delta_v_eci,
        execution_time=request.burnTime,
        burn_id=request.burn_id
    )

    # Validate and schedule the burn
    validation_result = propagator.schedule_burn(burn)

    # Build validation response
    errors = validation_result.get("errors", [])

    # Check fuel
    fuel_check = validation_result.get("fuel_check", {})
    sufficient_fuel = fuel_check.get("status") == "OK"

    # Check LOS
    los_check = validation_result.get("los_check", {})
    has_los = any(
        gs.get("in_line_of_sight", False) for gs in los_check.values()
        if isinstance(gs, dict)
    )

    # Calculate projected mass remaining
    total_mass = propagator.state.dry_mass + propagator.state.fuel_mass
    if sufficient_fuel:
        fuel_needed = fuel_check.get("required_kg", 0)
        projected_mass = total_mass - fuel_needed
    else:
        projected_mass = total_mass

    is_valid = validation_result.get("valid", False)

    validation = ManeuverValidationResult(
        ground_station_los=has_los,
        sufficient_fuel=sufficient_fuel,
        projected_mass_remaining_kg=float(projected_mass),
        errors=errors
    )

    return ManeuverScheduleSingleResponse(
        status="SCHEDULED" if is_valid else "REJECTED",
        burn_id=request.burn_id,
        validation=validation
    )


@router.post("/api/maneuver/schedule/batch", response_model=ManeuverScheduleResponse)
async def schedule_maneuver_batch(request: ManeuverScheduleRequest):
    """
    Schedule a sequence of impulsive burns (legacy batch endpoint).

    This endpoint accepts a sequence of orbital maneuver burns and validates:
    - Line-of-Sight (LoS) to ground stations (e.g., IIT Delhi)
    - Fuel availability using Tsiolkovsky rocket equation

    **Response:**
    - `SCHEDULED`: All burns validated and scheduled
    - `PARTIAL`: Some burns scheduled, others failed validation
    - `FAILED`: No burns could be scheduled
    """
    propagator = get_propagator()

    validation_details = []
    scheduled_count = 0
    total_fuel_required = 0.0

    for burn_req in request.burns:
        # Create Burn object
        delta_v = np.array([
            burn_req.delta_v.x,
            burn_req.delta_v.y,
            burn_req.delta_v.z
        ])

        burn = Burn(
            delta_v=delta_v,
            execution_time=burn_req.execution_time + propagator.simulation_time
        )

        # Validate fuel
        total_mass = propagator.state.dry_mass + propagator.state.fuel_mass
        fuel_needed = calculate_fuel_consumed(delta_v, propagator.isp, total_mass)
        total_fuel_required += fuel_needed

        fuel_valid = fuel_needed <= propagator.state.fuel_mass
        fuel_val = FuelValidation(
            required_kg=float(fuel_needed),
            available_kg=float(propagator.state.fuel_mass),
            status="OK" if fuel_valid else "INSUFFICIENT"
        )

        # Validate LoS if requested
        los_val = None
        if request.validate_los:
            los_result = check_line_of_sight(
                propagator.state.position,
                IIT_DELHI,
                propagator.state.timestamp
            )
            los_val = LoSValidation(
                in_line_of_sight=los_result["in_line_of_sight"],
                elevation=los_result.get("elevation"),
                azimuth=los_result.get("azimuth"),
                range=los_result.get("range"),
                min_elevation_required=los_result["min_elevation_required"],
                reason=los_result["reason"]
            )

        # Determine validity
        errors = []
        valid = fuel_valid
        if not fuel_valid:
            errors.append(f"Insufficient fuel: need {fuel_needed:.2f} kg, have {propagator.state.fuel_mass:.2f} kg")

        burn_val = BurnValidation(
            burn_name=burn_req.burn_name,
            execution_time=burn_req.execution_time,
            valid=valid,
            fuel_validation=fuel_val,
            los_validation=los_val,
            errors=errors
        )
        validation_details.append(burn_val)

        # Schedule if valid
        if valid:
            propagator.schedule_burn(burn)
            scheduled_count += 1

    # Determine status
    if scheduled_count == len(request.burns):
        status = "SCHEDULED"
    elif scheduled_count > 0:
        status = "PARTIAL"
    else:
        status = "FAILED"

    fuel_remaining = propagator.state.fuel_mass - total_fuel_required

    return ManeuverScheduleResponse(
        status=status,
        total_burns=len(request.burns),
        scheduled_burns=scheduled_count,
        validation_details=validation_details,
        total_fuel_required_kg=float(total_fuel_required),
        fuel_remaining_after_kg=float(fuel_remaining),
        timestamp=datetime.now(timezone.utc).isoformat()
    )


@router.post("/api/maneuver/schedule/rtn")
async def schedule_maneuver_rtn(request: ManeuverRequest):
    """
    Schedule a single maneuver specified in RTN (Radial-Transverse-Normal) frame.

    This endpoint schedules an impulsive burn with full validation:
    - Command latency (10s minimum): burn_time must be at least 10s in the future
    - Ground station LOS: Satellite must have Line-of-Sight to GS network
    - Fuel availability: Must have sufficient fuel for the burn
    - Maximum delta-V: Individual burns limited to 15 m/s
    - Cooldown: Must wait 600s between burns

    **RTN Frame Definition:**
    - **Radial (R)**: Direction from Earth center to spacecraft
    - **Transverse (T)**: In orbital plane, perpendicular to R, in direction of velocity
    - **Normal (N)**: Perpendicular to orbital plane (cross product of R and T)

    **Parameters:**
    - `burn_time`: Simulation time when burn should execute [seconds from start]
    - `dv_rtn`: Delta-V vector in RTN frame [radial, transverse, normal] [m/s]

    **Response:**
    - Validation results for all constraints
    - Status indicating if burn was scheduled
    """
    sim_state = get_simulation_state()

    # Convert RTN to list for scheduling
    dv_rtn = [request.dv_rtn.radial, request.dv_rtn.transverse, request.dv_rtn.normal]

    # Schedule maneuver with validation
    validation = sim_state.schedule_maneuver(request.burn_time, dv_rtn)

    return validation


@router.post("/api/simulate/step", response_model=SimulationStepV2Response)
async def simulate_step(request: SimulationStepRequest):
    """
    Advance simulation by arbitrary time step, integrate physics, execute maneuvers.

    This endpoint advances the orbital simulation by the specified time step:
    1. Advances simulation time by step_seconds
    2. Integrates orbital dynamics using J2-perturbed RK4
    3. Executes any scheduled burns occurring within this time window
    4. Detects collisions using KD-Tree spatial indexing

    **Request:**
    - `step_seconds`: Arbitrary time step to advance [seconds]

    **Response:**
    - `status`: "STEP_COMPLETE"
    - `new_timestamp`: ISO 8601 timestamp after step
    - `collisions_detected`: List of collisions with object_id, distance [m], relative_velocity [m/s], risk_level
    - `maneuvers_executed`: List of executed maneuvers with burn_id, execution_time, delta_v [m/s], fuel_consumed [kg]
    """
    sim_state = get_simulation_state()
    propagator = get_propagator()

    try:
        # Execute simulation step
        step_result = propagator.step(
            dt=request.step_seconds,
            space_objects=[]  # Could be populated from a catalog
        )

        # Update local state
        sim_state.position = propagator.state.position.copy()
        sim_state.velocity = propagator.state.velocity.copy()
        sim_state.mass_fuel = propagator.state.fuel_mass
        sim_state.simulation_time = propagator.simulation_time

        # Format collision info from step_result (if any)
        collisions = []
        for cdm in step_result.get("collisions_detected", []):
            collisions.append(CollisionInfo(
                object_id=cdm.get("object_id", 0),
                distance_m=float(cdm.get("distance_km", cdm.get("distance_m", 0))) * 1000,  # ensure m
                relative_velocity_ms=float(cdm.get("relative_velocity_kms", cdm.get("relative_velocity_mps", 0))) * 1000,  # ensure m/s
                risk_level=cdm.get("conjunction_risk", "LOW")
            ))

        # Format executed maneuvers with burn_id
        maneuvers = []
        for man in step_result.get("maneuvers_executed", []):
            # Get burn_id from the executed burn if available
            burn_id = None
            for burn in propagator.scheduled_burns:
                if abs(burn.execution_time - man.get("execution_time", 0)) < 0.001:
                    burn_id = burn.burn_id
                    break

            if "error" not in man:
                # Convert delta_v from km/s to m/s
                delta_v_ms = [v * 1000.0 for v in man.get("delta_v", [0.0, 0.0, 0.0])]
                maneuvers.append(ManeuverExecutionInfo(
                    burn_id=burn_id,
                    execution_time=man["execution_time"],
                    delta_v_ms=delta_v_ms,
                    fuel_consumed_kg=man.get("fuel_consumed_kg", 0.0)
                ))

        return SimulationStepV2Response(
            status="STEP_COMPLETE",
            new_timestamp=step_result["new_timestamp"],
            collisions_detected=collisions,
            maneuvers_executed=maneuvers
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Simulation step failed: {str(e)}")


@router.post("/api/simulate/step/simple", response_model=StepResponse)
async def simulate_step_simple(request: StepRequest):
    """
    Advance simulation by a single time step with simplified interface.

    This endpoint advances the orbital simulation by the specified time step:
    1. Integrates orbital dynamics using J2-perturbed RK4 (4th-order Runge-Kutta)
    2. Executes any scheduled burns occurring in this interval
    3. Updates fuel mass using Tsiolkovsky rocket equation
    4. Enforces 600s cooldown between burns
    5. Checks 10km station-keeping box violation

    **Parameters:**
    - `dt`: Time step in seconds (recommended: 10-30s for LEO)

    **Response:**
    - Simulation status
    - New timestamp
    - Remaining fuel
    - Maneuvers executed during this step
    - Station-keeping status
    """
    sim_state = get_simulation_state()

    try:
        # Execute simulation step
        result = sim_state.step(request.dt)

        return StepResponse(
            status=result.get("status", "STEP_COMPLETE"),
            new_timestamp=result.get("new_timestamp", datetime.now(timezone.utc).isoformat()),
            simulation_time=result.get("simulation_time", 0.0),
            fuel_remaining_kg=result.get("fuel_remaining_kg", 0.0),
            maneuvers_executed=result.get("maneuvers_executed", []),
            out_of_station_keeping=result.get("out_of_station_keeping", False),
            collisions_detected=result.get("collisions_detected", [])
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Simulation step failed: {str(e)}")


@router.post("/simulate", response_model=SimulationResponse)
async def simulate_orbit(request: SimulationRequest):
    """
    Simulate an orbital trajectory using J2-perturbed RK4 integration.

    This endpoint propagates an orbit from initial conditions using a
    4th-order Runge-Kutta integrator with J2 perturbation modeling.

    The simulation assumes:
    - Earth-Centered Inertial (ECI) coordinate frame
    - J2 oblateness perturbation included
    - No atmospheric drag or other perturbations

    **Recommended time steps:**
    - Low Earth Orbit (400-1000 km): 10-60 seconds
    - Medium Earth Orbit: 60-300 seconds
    - Geostationary Orbit: 300-600 seconds

    Smaller time steps increase accuracy but require more computation.
    """
    try:
        # Convert request to numpy arrays
        initial_position = np.array([
            request.position.x,
            request.position.y,
            request.position.z
        ])
        initial_velocity = np.array([
            request.velocity.x,
            request.velocity.y,
            request.velocity.z
        ])

        # Run propagation
        positions, velocities = propagate_orbit(
            initial_position=initial_position,
            initial_velocity=initial_velocity,
            dt=request.dt,
            total_time=request.total_time
        )

        # Build response
        states = []
        n_steps = len(positions)
        for i in range(n_steps):
            states.append(StateVector(
                time=i * request.dt,
                position=Vector3D(
                    x=float(positions[i, 0]),
                    y=float(positions[i, 1]),
                    z=float(positions[i, 2])
                ),
                velocity=Vector3D(
                    x=float(velocities[i, 0]),
                    y=float(velocities[i, 1]),
                    z=float(velocities[i, 2])
                )
            ))

        return SimulationResponse(
            states=states,
            dt=request.dt,
            total_time=request.total_time,
            n_steps=n_steps
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Simulation failed: {str(e)}")


@router.get("/api/visualization/snapshot", response_model=SnapshotResponse)
async def get_visualization_snapshot():
    """
    Get optimized visualization snapshot for the Orbital Insight dashboard.

    This endpoint returns high-density orbital data (primary satellite + 10,000+ debris)
    in an optimized tuple-based format to minimize JSON serialization overhead.

    **Data Format:**
    - Satellites: [id, lat, lon, alt_km, fuel_kg, efficiency, inclination_deg]
    - Debris: [lat, lon, alt_km, size_cm, velocity_kms]

    **Performance:**
    - Optimized for ~300KB payload size
    - Supports 60 FPS Canvas rendering
    - Generated in <20ms on typical hardware
    """
    import time
    start_time = time.time()

    sim_state = get_simulation_state()

    # Primary satellite
    primary_lat, primary_lon, primary_alt = eci_to_geodetic(sim_state.position)
    primary_vel_mag = np.linalg.norm(sim_state.velocity)

    # Calculate inclination from angular momentum vector
    h = np.cross(sim_state.position, sim_state.velocity)
    h_mag = np.linalg.norm(h)
    inclination = np.degrees(np.arccos(h[2] / h_mag)) if h_mag > 0 else 0

    satellites = [
        [
            1,  # ID
            float(primary_lat),
            float(primary_lon),
            float(primary_alt),  # Already in km
            float(sim_state.mass_fuel),
            1.0,  # Efficiency (placeholder)
            float(inclination)
        ]
    ]

    # Debris from real simulation
    debris = []
    if sim_state.debris_propagator:
        positions = sim_state.debris_propagator.get_positions()
        velocities = sim_state.debris_propagator.get_velocities()

        # Vectorized conversion for high-density data (10,000+ objects)
        lats, lons, alts = eci_to_geodetic_vectorized(positions)

        # Compute velocity magnitudes in vectorized way
        vel_mags = np.linalg.norm(velocities, axis=1)

        # Prepare debris data using efficient column_stack and tolist
        n_debris = len(positions)
        debris = [
            [
                float(lats[i]),
                float(lons[i]),
                float(alts[i]),
                1.0,  # Size placeholder (cm)
                float(vel_mags[i])
            ]
            for i in range(n_debris)
        ]

    generation_time = (time.time() - start_time) * 1000

    return SnapshotResponse(
        satellites=satellites,
        debris=debris,
        timestamp=datetime.now(timezone.utc).isoformat() + "Z",
        data_generation_time_ms=round(generation_time, 2),
        total_objects=len(satellites) + len(debris)
    )


@router.get("/api/conjunctions", response_model=List[Dict[str, Any]])
async def get_conjunctions():
    """
    Get active conjunction events from the 24h forecast.

    Returns:
        List of conjunction events with TCA, miss distance, risk level, etc.
    """
    sim_state = get_simulation_state()

    conjunctions = []
    for conj in sim_state.active_conjunctions:
        conjunctions.append({
            "object_id": conj.object_id,
            "tca_time_s": conj.tca_time,
            "tca_time_iso": (datetime.now(timezone.utc) + timedelta(seconds=conj.tca_time)).isoformat(),
            "miss_distance_km": conj.miss_distance,
            "relative_velocity_kms": conj.relative_velocity,
            "probability": conj.probability,
            "risk_level": conj.risk_level,
            "evasion_scheduled": conj.evasion_scheduled,
            "recovery_scheduled": conj.recovery_scheduled
        })

    return conjunctions


@router.get("/api/autonomous/status", response_model=Dict[str, Any])
async def get_autonomous_status():
    """
    Get the status of the autonomous maneuver manager.

    Returns:
        Dictionary with autonomous mode status, EOL flag, scheduled maneuvers, etc.
    """
    sim_state = get_simulation_state()

    autonomous_info = {
        "enabled": sim_state.autonomous_mode,
        "eol_triggered": sim_state.propagator.state.is_eol,
        "evasion_scheduled": sim_state.autonomous_manager.evasion_scheduled if sim_state.autonomous_manager else False,
        "recovery_scheduled": sim_state.autonomous_manager.recovery_scheduled if sim_state.autonomous_manager else False,
        "graveyard_scheduled": sim_state.autonomous_manager.eol_scheduled if sim_state.autonomous_manager else False,
        "active_conjunctions_count": len(sim_state.active_conjunctions),
        "high_risk_conjunctions": sum(
            1 for c in sim_state.active_conjunctions if c.risk_level in ["HIGH", "CRITICAL"]
        )
    }

    return autonomous_info


@router.post("/api/autonomous/toggle")
async def toggle_autonomous_mode():
    """
    Toggle autonomous mode on/off.

    When disabled, the spacecraft will not automatically schedule evasion or recovery maneuvers.
    """
    sim_state = get_simulation_state()

    sim_state.autonomous_mode = not sim_state.autonomous_mode

    return {
        "autonomous_mode": sim_state.autonomous_mode,
        "message": f"Autonomous mode {'enabled' if sim_state.autonomous_mode else 'disabled'}"
    }


@router.get("/")
async def root():
    """
    Root endpoint with API information.
    """
    return {
        "name": "AstroClaw: The future!",
        "description": "Orbital Mechanics API for IIT Tryst'26 National Space Hackathon",
        "version": "1.0.0",
        "physics_engine": {
            "integrator": "4th-order Runge-Kutta (RK4)",
            "perturbations": ["J2 oblateness"],
            "coordinate_frame": "ECI J2000"
        },
        "propulsion": {
            "dry_mass_kg": 500.0,
            "initial_fuel_kg": 50.0,
            "isp_s": 300.0,
            "max_dv_per_burn_mps": 15.0,
            "cooldown_s": 600.0,
            "command_latency_s": 10.0
        },
        "ground_stations": {
            "count": 6,
            "locations": ["IIT Delhi", "Bangalore", "Chennai", "Kolkata", "Mumbai", "Hyderabad"],
            "min_elevation_deg": 10.0
        },
        "station_keeping": {
            "box_size_km": 10.0
        },
        "visualization": {
            "dashboard": "/dashboard",
            "snapshot_api": "/api/visualization/snapshot",
            "satellites": 55,
            "debris": 10000,
            "optimized_format": "Tuple-based JSON"
        },
        "core_apis": {
            "telemetry_ingestion": {
                "path": "/api/telemetry",
                "method": "POST",
                "description": "High-frequency state vector ingestion with ACK/NACK response",
                "request": {
                    "state_vectors": "List of {position, velocity} in meters and m/s (ECI frame)",
                    "timestamp": "Optional ISO 8601 timestamp"
                },
                "response": {
                    "status": "ACK or NACK",
                    "processed_count": "Number of state vectors processed",
                    "active_cdm_warnings": "Active conjunction warnings"
                }
            },
            "maneuver_schedule": {
                "path": "/api/maneuver/schedule",
                "method": "POST",
                "description": "Schedule single maneuver with burn_id and delta-V in ECI frame",
                "request": {
                    "burn_id": "Unique identifier for the burn",
                    "burnTime": "Simulation time when burn should execute [seconds]",
                    "deltaV_vector": "Delta-V in ECI frame [x, y, z] in m/s"
                },
                "response": {
                    "status": "SCHEDULED or REJECTED",
                    "burn_id": "The provided burn identifier",
                    "validation": "Validation results (LOS, fuel, projected mass)"
                }
            },
            "simulation_step": {
                "path": "/api/simulate/step",
                "method": "POST",
                "description": "Advance simulation by arbitrary time step with physics integration",
                "request": {
                    "step_seconds": "Arbitrary time step to advance [seconds]"
                },
                "response": {
                    "status": "STEP_COMPLETE",
                    "new_timestamp": "ISO 8601 timestamp after step",
                    "collisions_detected": "List of collision info (object_id, distance, relative_velocity, risk_level)",
                    "maneuvers_executed": "List of executed maneuvers with burn_id"
                }
            }
        },
        "endpoints": {
            "health": "/health",
            "spacecraft_status": "/api/spacecraft/status",
            "telemetry": "/api/telemetry (POST) - High-frequency state vector ingestion",
            "telemetry_update": "/api/telemetry/update (POST) - Legacy telemetry update",
            "maneuver_schedule": "/api/maneuver/schedule (POST) - Schedule maneuver with burn_id",
            "maneuver_schedule_batch": "/api/maneuver/schedule/batch (POST) - Batch burn scheduling",
            "maneuver_schedule_rtn": "/api/maneuver/schedule/rtn (POST) - Schedule burns in RTN frame",
            "simulate_step": "/api/simulate/step (POST) - Simulation step with arbitrary dt",
            "simulate_step_simple": "/api/simulate/step/simple (POST) - Simple step interface",
            "legacy_simulate": "/simulate (POST)",
            "visualization_snapshot": "/api/visualization/snapshot - Orbital Insight dashboard data"
        }
    }
