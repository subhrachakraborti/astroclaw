"""
J2-perturbed orbital mechanics engine using 4th-order Runge-Kutta integration.

This module implements numerical integration of orbital trajectories
accounting for Earth's oblateness (J2 perturbation) in the ECI frame.
Includes impulsive burn logic, fuel mass tracking, RTN frame conversions,
Line-of-Sight validation, vectorized propagation, spatial indexing,
collision forecasting, and autonomous maneuver capabilities.

All position, velocity, and distance values are in kilometer-based units:
- Positions: km (ECI frame)
- Velocities: km/s
- Distances: km
- Acceleration: km/s^2
"""

import numpy as np
from typing import Tuple, List, Optional, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from .constants import (
    MU_EARTH, R_EARTH, J2_EARTH, OMEGA_EARTH,
    M_DRY, M_FUEL_INIT, ISP, G0, MAX_DV, COOLDOWN,
    COMMAND_LATENCY, GROUND_STATIONS, STATION_KEEPING_BOX,
    COLLISION_WARNING_THRESHOLD, COLLISION_CRITICAL_THRESHOLD,
    FORECAST_HORIZON, EVASION_DV_NORMAL, RECOVERY_THRESHOLD_RATIO,
    EOL_FUEL_THRESHOLD, GRAVEYARD_ALTITUDE_DELTA,
    DEBRIS_COUNT, DEBRIS_ALTITUDE_MIN, DEBRIS_ALTITUDE_MAX
)


@dataclass
class Burn:
    """Represents an impulsive orbital maneuver."""
    delta_v: np.ndarray  # Delta-V vector [km/s]
    execution_time: float  # Simulation time when burn should execute [seconds]
    executed: bool = False
    execution_timestamp: Optional[datetime] = None
    fuel_consumed: float = 0.0  # kg
    burn_id: Optional[str] = None  # Unique identifier for the burn


@dataclass
class SpacecraftState:
    """Complete state of a spacecraft including position, velocity, and fuel."""
    position: np.ndarray  # [x, y, z] km (ECI)
    velocity: np.ndarray  # [vx, vy, vz] km/s (ECI)
    fuel_mass: float  # kg
    dry_mass: float  # kg
    total_mass: float = field(init=False)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    cdm_warnings: List[Dict[str, Any]] = field(default_factory=list)
    is_eol: bool = False  # End-of-Life flag
    in_graveyard: bool = False  # Graveyard orbit status

    def __post_init__(self):
        self.total_mass = self.dry_mass + self.fuel_mass


@dataclass
class ConjunctionEvent:
    """Represents a predicted conjunction event."""
    object_id: int
    tca_time: float  # Time of Closest Approach [seconds]
    miss_distance: float  # Predicted miss distance [km]
    relative_velocity: float  # Relative velocity at TCA [km/s]
    probability: float  # Collision probability [0-1]
    risk_level: str  # "LOW", "MEDIUM", "HIGH", "CRITICAL"
    position_at_tca: np.ndarray  # Primary position at TCA
    object_position_at_tca: np.ndarray  # Secondary position at TCA
    evasion_scheduled: bool = False
    recovery_scheduled: bool = False


@dataclass
class GroundStation:
    """Ground station with geographic coordinates."""
    name: str
    latitude: float  # degrees
    longitude: float  # degrees
    altitude: float  # km above ellipsoid
    min_elevation: float = 10.0  # minimum elevation angle for visibility [degrees]

    def get_ecef_position(self) -> np.ndarray:
        """
        Convert geodetic coordinates to ECEF (Earth-Centered Earth-Fixed).
        
        Returns:
            ECEF position vector [x, y, z] in km
        """
        # WGS-84 parameters
        a = 6378.137  # semi-major axis [km]
        f = 1 / 298.257223563  # flattening
        e2 = 2 * f - f * f  # eccentricity squared
        
        lat_rad = np.radians(self.latitude)
        lon_rad = np.radians(self.longitude)
        
        # Radius of curvature in the prime vertical
        N = a / np.sqrt(1 - e2 * np.sin(lat_rad) ** 2)
        
        x = (N + self.altitude) * np.cos(lat_rad) * np.cos(lon_rad)
        y = (N + self.altitude) * np.cos(lat_rad) * np.sin(lon_rad)
        z = (N * (1 - e2) + self.altitude) * np.sin(lat_rad)
        
        return np.array([x, y, z])


def compute_j2_acceleration(position: np.ndarray) -> np.ndarray:
    """
    Compute J2 perturbation acceleration in ECI frame.
    
    The J2 perturbation accounts for Earth's oblateness and causes
    secular variations in orbital elements, particularly affecting
    the right ascension of ascending node and argument of perigee.
    
    Args:
        position: Position vector [x, y, z] in km (ECI frame)
        
    Returns:
        Acceleration vector [ax, ay, az] in km/s^2 due to J2 perturbation
        
    Equations:
        ax = (3/2) * J2 * (mu * Re^2 / r^5) * x * (5*z^2/r^2 - 1)
        ay = (3/2) * J2 * (mu * Re^2 / r^5) * y * (5*z^2/r^2 - 1)
        az = (3/2) * J2 * (mu * Re^2 / r^5) * z * (5*z^2/r^2 - 3)
    """
    r = np.linalg.norm(position)
    x, y, z = position
    
    # Precompute common terms
    r2 = r * r
    r5 = r2 * r2 * r
    z2_over_r2 = (z * z) / r2
    
    # J2 coefficient factor
    j2_factor = 1.5 * J2_EARTH * MU_EARTH * R_EARTH * R_EARTH / r5
    
    # Compute acceleration components
    ax = j2_factor * x * (5.0 * z2_over_r2 - 1.0)
    ay = j2_factor * y * (5.0 * z2_over_r2 - 1.0)
    az = j2_factor * z * (5.0 * z2_over_r2 - 3.0)
    
    return np.array([ax, ay, az])


def compute_two_body_acceleration(position: np.ndarray) -> np.ndarray:
    """
    Compute two-body (Keplerian) gravitational acceleration.
    
    Args:
        position: Position vector [x, y, z] in km (ECI frame)
        
    Returns:
        Acceleration vector due to Earth's gravity [ax, ay, az] in km/s^2
        
    Equation:
        a = -mu / r^3 * r
    """
    r = np.linalg.norm(position)
    return -MU_EARTH / (r ** 3) * position


def compute_total_acceleration(position: np.ndarray) -> np.ndarray:
    """
    Compute total acceleration including two-body and J2 perturbation.

    Args:
        position: Position vector [x, y, z] in km (ECI frame)

    Returns:
        Total acceleration vector [ax, ay, az] in km/s^2
    """
    a_two_body = compute_two_body_acceleration(position)
    a_j2 = compute_j2_acceleration(position)
    return a_two_body + a_j2


# ============ Vectorized Physics Functions ============

def compute_two_body_acceleration_vectorized(positions: np.ndarray) -> np.ndarray:
    """
    Compute two-body gravitational acceleration for multiple objects.

    Args:
        positions: Array of position vectors [N, 3] in km (ECI frame)

    Returns:
        Array of acceleration vectors [N, 3] in km/s^2
    """
    r = np.linalg.norm(positions, axis=1, keepdims=True)
    r3 = r ** 3
    return -MU_EARTH / r3 * positions


def compute_j2_acceleration_vectorized(positions: np.ndarray) -> np.ndarray:
    """
    Compute J2 perturbation acceleration for multiple objects.

    Args:
        positions: Array of position vectors [N, 3] in km (ECI frame)

    Returns:
        Array of acceleration vectors [N, 3] in km/s^2 due to J2 perturbation
    """
    r = np.linalg.norm(positions, axis=1, keepdims=True)
    r2 = r * r
    r5 = r2 * r2 * r

    x, y, z = positions[:, 0:1], positions[:, 1:2], positions[:, 2:3]
    z2_over_r2 = (z * z) / r2

    j2_factor = 1.5 * J2_EARTH * MU_EARTH * R_EARTH * R_EARTH / r5

    ax = j2_factor * x * (5.0 * z2_over_r2 - 1.0)
    ay = j2_factor * y * (5.0 * z2_over_r2 - 1.0)
    az = j2_factor * z * (5.0 * z2_over_r2 - 3.0)

    return np.hstack([ax, ay, az])


def compute_total_acceleration_vectorized(positions: np.ndarray) -> np.ndarray:
    """
    Compute total acceleration for multiple objects.

    Args:
        positions: Array of position vectors [N, 3] in km (ECI frame)

    Returns:
        Array of total acceleration vectors [N, 3] in km/s^2
    """
    a_two_body = compute_two_body_acceleration_vectorized(positions)
    a_j2 = compute_j2_acceleration_vectorized(positions)
    return a_two_body + a_j2


def state_derivative_vectorized(states: np.ndarray) -> np.ndarray:
    """
    Compute derivative of state vectors for multiple objects.

    Args:
        states: Array of state vectors [N, 6] where each row is [x, y, z, vx, vy, vz]

    Returns:
        Array of state derivatives [N, 6] where each row is [vx, vy, vz, ax, ay, az]
    """
    positions = states[:, :3]
    velocities = states[:, 3:]

    accelerations = compute_total_acceleration_vectorized(positions)

    return np.hstack([velocities, accelerations])


def rk4_step_vectorized(states: np.ndarray, dt: float) -> np.ndarray:
    """
    Perform vectorized 4th-order Runge-Kutta integration for multiple objects.

    Args:
        states: Array of state vectors [N, 6]
        dt: Time step in seconds

    Returns:
        Updated state vectors [N, 6] after time dt
    """
    k1 = state_derivative_vectorized(states)
    k2 = state_derivative_vectorized(states + 0.5 * dt * k1)
    k3 = state_derivative_vectorized(states + 0.5 * dt * k2)
    k4 = state_derivative_vectorized(states + dt * k3)

    return states + (dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)


# ============ Spatial Indexing ============

class KDTree:
    """
    Simple KD-Tree implementation for spatial indexing of 3D points.
    Supports O(N log N) nearest neighbor queries for collision detection.
    """

    def __init__(self, points: np.ndarray, indices: Optional[np.ndarray] = None):
        """
        Build a KD-Tree from 3D points.

        Args:
            points: Array of 3D points [N, 3]
            indices: Optional array of point indices [N]
        """
        if indices is None:
            indices = np.arange(len(points))

        self.points = points
        self.indices = indices
        self.root = self._build_tree(points, indices, 0)

    def _build_tree(self, points: np.ndarray, indices: np.ndarray, depth: int):
        """Recursively build KD-Tree."""
        if len(points) == 0:
            return None

        axis = depth % 3

        # Sort points by axis and find median
        sorted_indices = np.argsort(points[:, axis])
        mid = len(points) // 2

        median_idx = sorted_indices[mid]
        median_point = points[median_idx]
        median_index = indices[median_idx]

        # Split points
        left_indices = indices[sorted_indices[:mid]]
        left_points = points[sorted_indices[:mid]]
        right_indices = indices[sorted_indices[mid + 1:]]
        right_points = points[sorted_indices[mid + 1:]]

        return {
            'point': median_point,
            'index': median_index,
            'axis': axis,
            'left': self._build_tree(left_points, left_indices, depth + 1),
            'right': self._build_tree(right_points, right_indices, depth + 1)
        }

    def query_radius(self, point: np.ndarray, radius: float) -> List[Tuple[int, float]]:
        """
        Find all points within radius of query point.

        Args:
            point: Query point [3]
            radius: Search radius [km]

        Returns:
            List of (index, distance) tuples for points within radius
        """
        results = []
        self._query_radius_recursive(self.root, point, radius, results, 0)
        return results

    def _query_radius_recursive(self, node, point: np.ndarray, radius: float,
                                 results: List[Tuple[int, float]], depth: int):
        """Recursively search for points within radius."""
        if node is None:
            return

        # Check if node point is within radius
        distance = np.linalg.norm(node['point'] - point)
        if distance <= radius:
            results.append((int(node['index']), float(distance)))

        # Determine which side to search first
        axis = node['axis']
        diff = point[axis] - node['point'][axis]

        # Search closer side
        if diff <= 0:
            self._query_radius_recursive(node['left'], point, radius, results, depth + 1)
            # Search farther side if needed
            if diff + radius >= 0:
                self._query_radius_recursive(node['right'], point, radius, results, depth + 1)
        else:
            self._query_radius_recursive(node['right'], point, radius, results, depth + 1)
            # Search farther side if needed
            if diff - radius <= 0:
                self._query_radius_recursive(node['left'], point, radius, results, depth + 1)

    def find_closest(self, point: np.ndarray) -> Tuple[Optional[int], Optional[float]]:
        """
        Find the closest point to the query point.

        Args:
            point: Query point [3]

        Returns:
            Tuple of (index, distance) or (None, None) if tree is empty
        """
        if self.root is None:
            return None, None

        best_dist = float('inf')
        best_idx = None

        def search(node):
            nonlocal best_dist, best_idx
            if node is None:
                return

            # Check current node
            dist = np.linalg.norm(node['point'] - point)
            if dist < best_dist:
                best_dist = dist
                best_idx = int(node['index'])

            # Determine search order
            axis = node['axis']
            diff = point[axis] - node['point'][axis]

            # Search closer side first
            if diff <= 0:
                search(node['left'])
                if diff + best_dist >= 0:
                    search(node['right'])
            else:
                search(node['right'])
                if diff - best_dist <= 0:
                    search(node['left'])

        search(self.root)
        return best_idx, best_dist


# ============ Vectorized Propagator ============

class VectorizedPropagator:
    """
    High-performance propagator for handling thousands of space objects simultaneously.
    Uses vectorized NumPy operations for O(N) propagation and KD-Tree for O(N log N) collision detection.
    """

    def __init__(self, initial_states: np.ndarray, metadata: Optional[Dict] = None):
        """
        Initialize vectorized propagator.

        Args:
            initial_states: Array of state vectors [N, 6] for N objects
            metadata: Optional dictionary of object metadata (size, type, etc.)
        """
        self.states = initial_states.copy()
        self.n_objects = len(initial_states)
        self.metadata = metadata or {}

        # Build KD-Tree for spatial indexing
        positions = self.states[:, :3]
        self.kdtree = KDTree(positions)

    def propagate(self, dt: float) -> np.ndarray:
        """
        Propagate all objects forward by time step dt.

        Args:
            dt: Time step in seconds

        Returns:
            Updated state vectors [N, 6]
        """
        self.states = rk4_step_vectorized(self.states, dt)

        # Rebuild KD-Tree with new positions
        positions = self.states[:, :3]
        self.kdtree = KDTree(positions)

        return self.states

    def get_positions(self) -> np.ndarray:
        """Get current positions [N, 3]."""
        return self.states[:, :3]

    def get_velocities(self) -> np.ndarray:
        """Get current velocities [N, 3]."""
        return self.states[:, 3:]

    def find_nearby_objects(self, position: np.ndarray, radius: float) -> List[Tuple[int, float]]:
        """
        Find all objects within radius of a position.

        Args:
            position: Query position [3]
            radius: Search radius [km]

        Returns:
            List of (object_index, distance) tuples
        """
        return self.kdtree.query_radius(position, radius)


def state_derivative(state: np.ndarray) -> np.ndarray:
    """
    Compute derivative of state vector for ODE integration.
    
    State vector: [x, y, z, vx, vy, vz]
    Derivative: [vx, vy, vz, ax, ay, az]
    
    Args:
        state: Current state vector [position, velocity]
        
    Returns:
        Derivative of state vector
    """
    position = state[:3]
    velocity = state[3:]
    
    acceleration = compute_total_acceleration(position)
    
    return np.concatenate([velocity, acceleration])


def rk4_step(state: np.ndarray, dt: float) -> np.ndarray:
    """
    Perform one step of 4th-order Runge-Kutta integration.
    
    RK4 is a widely-used numerical integration method that provides
    good accuracy for orbital mechanics problems with moderate step sizes.
    
    Args:
        state: Current state vector [x, y, z, vx, vy, vz]
        dt: Time step in seconds
        
    Returns:
        Updated state vector after time dt
    """
    k1 = state_derivative(state)
    k2 = state_derivative(state + 0.5 * dt * k1)
    k3 = state_derivative(state + 0.5 * dt * k2)
    k4 = state_derivative(state + dt * k3)
    
    return state + (dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)


def calculate_fuel_consumed(delta_v: np.ndarray, isp: float, initial_mass: float) -> float:
    """
    Calculate fuel consumed for a maneuver using the Tsiolkovsky rocket equation.
    
    Args:
        delta_v: Delta-V vector [km/s]
        isp: Specific impulse [seconds]
        initial_mass: Mass before burn [kg]
        
    Returns:
        Fuel consumed in kg
        
    Equation:
        m_fuel = m_initial * (1 - exp(-|delta_v| / (Isp * g0)))
    """
    g0 = G0  # Standard gravitational acceleration [km/s^2]
    delta_v_mag = np.linalg.norm(delta_v)
    mass_ratio = np.exp(-delta_v_mag / (isp * g0))
    fuel_consumed = initial_mass * (1 - mass_ratio)
    return fuel_consumed


def apply_impulsive_burn(
    state: np.ndarray,
    fuel_mass: float,
    burn: Burn,
    isp: float = 300.0,
    dry_mass: float = 500.0
) -> Tuple[np.ndarray, float]:
    """
    Apply an impulsive burn to the spacecraft state.
    
    Args:
        state: Current state vector [position, velocity]
        fuel_mass: Current fuel mass [kg]
        burn: Burn object containing delta-V and timing
        isp: Specific impulse [seconds] (default 300s for chemical propulsion)
        dry_mass: Spacecraft dry mass [kg]
        
    Returns:
        Tuple of (new_state, new_fuel_mass)
    """
    total_mass = dry_mass + fuel_mass
    
    # Calculate fuel consumption using Tsiolkovsky equation
    fuel_consumed = calculate_fuel_consumed(burn.delta_v, isp, total_mass)
    
    # Check if we have enough fuel
    if fuel_consumed > fuel_mass:
        raise ValueError(f"Insufficient fuel: need {fuel_consumed:.2f} kg, have {fuel_mass:.2f} kg")
    
    # Update velocity (impulsive burn adds directly to velocity)
    new_state = state.copy()
    new_state[3:] += burn.delta_v
    
    new_fuel_mass = fuel_mass - fuel_consumed
    
    return new_state, new_fuel_mass


def check_line_of_sight(
    satellite_position: np.ndarray,
    ground_station: GroundStation,
    timestamp: datetime
) -> Dict[str, Any]:
    """
    Check if there is Line-of-Sight (LoS) between satellite and ground station.

    Args:
        satellite_position: Satellite position in ECI frame [x, y, z] km
        ground_station: Ground station object
        timestamp: Current timestamp for coordinate transformation

    Returns:
        Dictionary with LoS status, elevation angle, and visibility info
    """
    # Convert satellite position from ECI to ECEF
    # For simplicity, assume instantaneous ECI to ECEF transformation
    # In production, use proper IERS corrections

    # Greenwich Mean Sidereal Time (GMST) approximation
    # Reference: J2000.0 epoch
    days_since_j2000 = (timestamp - datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)).total_seconds() / 86400.0
    gmst = 280.46061837 + 360.98564736629 * days_since_j2000
    gmst_rad = np.radians(gmst % 360)

    # ECI to ECEF rotation
    cos_gmst = np.cos(gmst_rad)
    sin_gmst = np.sin(gmst_rad)

    x_eci, y_eci, z_eci = satellite_position
    x_ecef = cos_gmst * x_eci + sin_gmst * y_eci
    y_ecef = -sin_gmst * x_eci + cos_gmst * y_eci
    z_ecef = z_eci

    sat_ecef = np.array([x_ecef, y_ecef, z_ecef])
    gs_ecef = ground_station.get_ecef_position()

    # Vector from ground station to satellite
    d_sat_gs = sat_ecef - gs_ecef
    d_sat_gs_mag = np.linalg.norm(d_sat_gs)

    # Check if satellite is above horizon (not blocked by Earth)
    # Minimum altitude check
    r_sat = np.linalg.norm(sat_ecef)
    if r_sat < R_EARTH:
        return {
            "in_line_of_sight": False,
            "elevation": None,
            "reason": "Satellite below Earth's surface"
        }

    # Calculate elevation angle
    # ENU (East-North-Up) coordinate system
    gs_lat_rad = np.radians(ground_station.latitude)
    gs_lon_rad = np.radians(ground_station.longitude)

    # Rotation matrix from ECEF to ENU
    sin_lat = np.sin(gs_lat_rad)
    cos_lat = np.cos(gs_lat_rad)
    sin_lon = np.sin(gs_lon_rad)
    cos_lon = np.cos(gs_lon_rad)

    # Transform to ENU
    dx = d_sat_gs[0]
    dy = d_sat_gs[1]
    dz = d_sat_gs[2]

    e = -sin_lon * dx + cos_lon * dy
    n = -sin_lat * cos_lon * dx - sin_lat * sin_lon * dy + cos_lat * dz
    u = cos_lat * cos_lon * dx + cos_lat * sin_lon * dy + sin_lat * dz

    # Elevation angle
    elevation = np.degrees(np.arctan2(u, np.sqrt(e * e + n * n)))

    # Azimuth angle
    azimuth = (np.degrees(np.arctan2(e, n)) + 360) % 360

    in_los = elevation >= ground_station.min_elevation

    return {
        "in_line_of_sight": in_los,
        "elevation": float(elevation),
        "azimuth": float(azimuth),
        "range": float(d_sat_gs_mag),
        "min_elevation_required": ground_station.min_elevation,
        "reason": "LoS OK" if in_los else "Below minimum elevation angle"
    }


def get_rtn_matrix(position: np.ndarray, velocity: np.ndarray) -> np.ndarray:
    """
    Compute the rotation matrix from ECI to RTN (Radial-Transverse-Normal) frame.

    The RTN frame is defined by:
    - R (Radial): Unit vector from Earth center to spacecraft
    - T (Transverse): Unit vector in the orbital plane, perpendicular to R, in direction of velocity
    - N (Normal): Cross product of R and T, perpendicular to orbital plane

    Args:
        position: Position vector [x, y, z] in ECI frame (km)
        velocity: Velocity vector [vx, vy, vz] in ECI frame (km/s)

    Returns:
        3x3 rotation matrix R_ECI_to_RTN such that v_RTN = R @ v_ECI
    """
    r_hat = position / np.linalg.norm(position)

    # Transverse direction: perpendicular to R, in the direction of velocity component
    # h = r x v (angular momentum vector)
    h = np.cross(position, velocity)
    h_hat = h / np.linalg.norm(h)

    # Transverse = h_hat x r_hat
    t_hat = np.cross(h_hat, r_hat)

    # Normal = h_hat
    n_hat = h_hat

    # Rotation matrix from ECI to RTN
    # Each column is the ECI coordinates of an RTN basis vector
    rotation_matrix = np.column_stack([r_hat, t_hat, n_hat])

    return rotation_matrix


def rtn_to_eci(delta_v_rtn: np.ndarray, position: np.ndarray, velocity: np.ndarray) -> np.ndarray:
    """
    Convert a delta-V vector from RTN frame to ECI frame.

    Args:
        delta_v_rtn: Delta-V vector in RTN frame [vr, vt, vn] (km/s)
        position: Position vector [x, y, z] in ECI frame (km)
        velocity: Velocity vector [vx, vy, vz] in ECI frame (km/s)

    Returns:
        Delta-V vector in ECI frame [vx, vy, vz] (km/s)
    """
    rtn_matrix = get_rtn_matrix(position, velocity)
    delta_v_eci = rtn_matrix @ delta_v_rtn
    return delta_v_eci


def eci_to_rtn(vector_eci: np.ndarray, position: np.ndarray, velocity: np.ndarray) -> np.ndarray:
    """
    Convert a vector from ECI frame to RTN frame.

    Args:
        vector_eci: Vector in ECI frame [x, y, z]
        position: Position vector [x, y, z] in ECI frame (km)
        velocity: Velocity vector [vx, vy, vz] in ECI frame (km/s)

    Returns:
        Vector in RTN frame [r, t, n]
    """
    rtn_matrix = get_rtn_matrix(position, velocity)
    vector_rtn = rtn_matrix.T @ vector_eci
    return vector_rtn


def get_elevation(sat_pos_eci: np.ndarray, gs_lla: Tuple[float, float, float], current_time: datetime) -> float:
    """
    Calculate elevation angle from satellite to ground station.

    Args:
        sat_pos_eci: Satellite position in ECI frame [x, y, z] km
        gs_lla: Ground station as (latitude, longitude, altitude) tuple (deg, deg, km)
        current_time: Current simulation timestamp

    Returns:
        Elevation angle in degrees (negative if below horizon)
    """
    lat, lon, alt = gs_lla

    # Create ground station object
    gs = GroundStation(name="temp", latitude=lat, longitude=lon, altitude=alt, min_elevation=0.0)

    los_result = check_line_of_sight(sat_pos_eci, gs, current_time)

    return los_result.get("elevation", -90.0)


def check_los(sat_pos_eci: np.ndarray, current_time: datetime) -> bool:
    """
    Check if satellite has Line-of-Sight to any ground station in the network.

    Args:
        sat_pos_eci: Satellite position in ECI frame [x, y, z] km
        current_time: Current simulation timestamp

    Returns:
        True if any ground station has LOS (elevation > mask), False otherwise
    """
    for gs_data in GROUND_STATIONS:
        name, lat, lon, alt, mask = gs_data
        gs = GroundStation(name=name, latitude=lat, longitude=lon, altitude=alt, min_elevation=mask)
        los_result = check_line_of_sight(sat_pos_eci, gs, current_time)
        if los_result["in_line_of_sight"]:
            return True
    return False


def check_station_keeping_box(current_pos: np.ndarray, reference_pos: np.ndarray) -> bool:
    """
    Check if satellite is within the station-keeping box (10km tolerance).

    Args:
        current_pos: Current position vector [x, y, z] in km
        reference_pos: Reference position vector [x, y, z] in km

    Returns:
        True if within the 10km box, False if outside
    """
    distance = np.linalg.norm(current_pos - reference_pos)
    return distance <= STATION_KEEPING_BOX


def detect_collisions(
    primary_state: SpacecraftState,
    objects: List[SpacecraftState],
    threshold_distance: float = 1.0  # km
) -> List[Dict[str, Any]]:
    """
    Detect potential collisions with other space objects.

    Args:
        primary_state: Primary spacecraft state
        objects: List of other space objects
        threshold_distance: Distance threshold for collision warning [km]

    Returns:
        List of collision warnings (CDM - Conjunction Data Messages)
    """
    collisions = []

    for i, obj in enumerate(objects):
        relative_position = obj.position - primary_state.position
        distance = np.linalg.norm(relative_position)

        if distance < threshold_distance:
            relative_velocity = obj.velocity - primary_state.velocity
            approach_speed = np.linalg.norm(relative_velocity)

            collision_warning = {
                "object_id": i,
                "distance_km": float(distance),
                "relative_velocity_kms": float(approach_speed),
                "miss_distance_km": float(distance),
                "collision_threshold_km": threshold_distance,
                "conjunction_risk": "HIGH" if distance < 0.1 else "MEDIUM",
                "timestamp": primary_state.timestamp.isoformat()
            }
            collisions.append(collision_warning)

    return collisions


# ============ Debris Catalog Generator ============

def generate_debris_catalog(n_debris: int = DEBRIS_COUNT,
                            alt_min: float = DEBRIS_ALTITUDE_MIN,
                            alt_max: float = DEBRIS_ALTITUDE_MAX,
                            seed: int = 42) -> np.ndarray:
    """
    Generate a debris catalog with realistic orbital distributions.

    Args:
        n_debris: Number of debris objects to generate
        alt_min: Minimum altitude [km]
        alt_max: Maximum altitude [km]
        seed: Random seed for reproducibility

    Returns:
        Array of state vectors [N, 6] for debris objects
    """
    np.random.seed(seed)

    # Generate spherical distribution
    phi = np.random.uniform(0, 2 * np.pi, n_debris)
    costheta = np.random.uniform(-1, 1, n_debris)
    u = np.random.uniform(0, 1, n_debris)

    theta = np.arccos(costheta)
    r = R_EARTH + alt_min + u * (alt_max - alt_min)

    # Convert to Cartesian coordinates
    x = r * np.sin(theta) * np.cos(phi)
    y = r * np.sin(theta) * np.sin(phi)
    z = r * np.cos(theta)

    positions = np.column_stack([x, y, z])

    # Generate velocities for circular orbits
    v_mag = np.sqrt(MU_EARTH / r)

    # Velocity direction: cross position with a random vector to get tangential
    # For simplicity, we'll use the cross product with the local "up" direction
    v_dir = np.cross(positions, np.array([0, 0, 1]))
    v_norm = np.linalg.norm(v_dir, axis=1, keepdims=True)
    v_dir = v_dir / (v_norm + 1e-10)

    velocities = v_dir * v_mag[:, np.newaxis]

    # Add some inclination variation (in km/s)
    v_random = np.random.normal(0, 0.1, (n_debris, 3))
    velocities = velocities + v_random

    return np.hstack([positions, velocities])


# ============ Collision Forecasting ============

def forecast_conjunctions(
    primary_state: np.ndarray,
    debris_propagator: VectorizedPropagator,
    forecast_duration: float = FORECAST_HORIZON,
    time_step: float = 60.0,
    threshold_distance: float = COLLISION_WARNING_THRESHOLD
) -> List[ConjunctionEvent]:
    """
    Forecast conjunctions over a future time horizon using vectorized propagation.

    Uses O(N log N) spatial indexing with KD-Tree to efficiently detect
    close approaches with debris objects.

    Args:
        primary_state: Primary spacecraft state [6] (position, velocity)
        debris_propagator: VectorizedPropagator managing debris objects
        forecast_duration: Forecast horizon in seconds (default: 24h)
        time_step: Propagation time step in seconds
        threshold_distance: Distance threshold for conjunction detection [km]

    Returns:
        List of ConjunctionEvent objects for predicted conjunctions
    """
    conjunctions = []
    current_time = 0.0
    n_steps = int(forecast_duration / time_step)

    # Create a copy for forecasting
    primary_copy = primary_state.copy()
    debris_states = debris_propagator.states.copy()

    for step in range(n_steps):
        # Propagate primary spacecraft
        primary_copy = rk4_step(primary_copy, time_step)

        # Propagate debris (vectorized)
        debris_states = rk4_step_vectorized(debris_states, time_step)

        # Build KD-Tree for debris positions
        positions = debris_states[:, :3]
        kdtree = KDTree(positions)

        # Find debris near primary spacecraft
        primary_pos = primary_copy[:3]
        nearby = kdtree.query_radius(primary_pos, threshold_distance)

        current_time += time_step

        # Process nearby objects
        for debris_idx, distance in nearby:
            if distance < threshold_distance:
                # Calculate relative velocity
                primary_vel = primary_copy[3:]
                debris_vel = debris_states[debris_idx, 3:]
                rel_vel = np.linalg.norm(primary_vel - debris_vel)

                # Estimate collision probability based on distance and relative velocity
                # Simplified model: probability increases with proximity and decreases with relative velocity
                miss_ratio = distance / COLLISION_CRITICAL_THRESHOLD
                probability = np.exp(-miss_ratio) * (1 - min(rel_vel / 15.0, 1))

                # Determine risk level
                if distance < COLLISION_CRITICAL_THRESHOLD:
                    risk_level = "CRITICAL"
                elif distance < COLLISION_CRITICAL_THRESHOLD * 3:
                    risk_level = "HIGH"
                elif distance < threshold_distance * 0.5:
                    risk_level = "MEDIUM"
                else:
                    risk_level = "LOW"

                # Check if this is a new conjunction or an update to an existing one
                existing = None
                for conj in conjunctions:
                    if conj.object_id == debris_idx:
                        existing = conj
                        break

                if existing:
                    # Update if this is closer than previous prediction
                    if distance < existing.miss_distance:
                        existing.tca_time = current_time
                        existing.miss_distance = distance
                        existing.relative_velocity = rel_vel
                        existing.probability = probability
                        existing.risk_level = risk_level
                        existing.position_at_tca = primary_pos.copy()
                        existing.object_position_at_tca = positions[debris_idx].copy()
                else:
                    # Create new conjunction event
                    conjunctions.append(ConjunctionEvent(
                        object_id=debris_idx,
                        tca_time=current_time,
                        miss_distance=distance,
                        relative_velocity=rel_vel,
                        probability=probability,
                        risk_level=risk_level,
                        position_at_tca=primary_pos.copy(),
                        object_position_at_tca=positions[debris_idx].copy()
                    ))

    # Sort by time of closest approach
    conjunctions.sort(key=lambda c: c.tca_time)

    return conjunctions


# ============ Autonomous Maneuver Manager ============

class AutonomousManeuverManager:
    """
    Autonomous decision engine for collision evasion and station-keeping.

    Implements:
    - Evasion maneuvers in Normal direction for collision avoidance
    - Recovery burns to return to station-keeping box
    - End-of-Life (EOL) graveyard orbit transfer when fuel < 5%
    """

    def __init__(self, propagator: 'OrbitalPropagator'):
        """
        Initialize autonomous maneuver manager.

        Args:
            propagator: OrbitalPropagator instance controlling the spacecraft
        """
        self.propagator = propagator
        self.evasion_scheduled = False
        self.recovery_scheduled = False
        self.eol_scheduled = False
        self.active_conjunctions: List[ConjunctionEvent] = []
        self.last_forecast_time: float = -1.0

    def check_eol_condition(self) -> bool:
        """
        Check if spacecraft has reached End-of-Life (fuel < 5%).

        Returns:
            True if fuel below 5% threshold
        """
        fuel_ratio = self.propagator.state.fuel_mass / M_FUEL_INIT
        return fuel_ratio < EOL_FUEL_THRESHOLD

    def schedule_graveyard_transfer(self) -> Optional[Burn]:
        """
        Schedule a Hohmann transfer to graveyard orbit.

        The graveyard orbit is 300km above the nominal orbit.

        Returns:
            Burn object if scheduled, None if already scheduled or executed
        """
        if self.eol_scheduled:
            return None

        state = self.propagator.state
        current_alt = np.linalg.norm(state.position) - R_EARTH
        target_alt = current_alt + GRAVEYARD_ALTITUDE_DELTA

        # Calculate Hohmann transfer delta-V
        r1 = R_EARTH + current_alt
        r2 = R_EARTH + target_alt

        # First burn: raise apoapsis
        v1 = np.sqrt(MU_EARTH / r1)
        v_transfer1 = np.sqrt(MU_EARTH * r2 / (r1 * (r1 + r2)))
        dv = v_transfer1 - v1

        # Convert to RTN (transverse direction)
        dv_rtn = np.array([0.0, dv, 0.0])
        dv_eci = rtn_to_eci(dv_rtn, state.position, state.velocity)

        # Schedule burn (after latency)
        burn_time = self.propagator.simulation_time + COMMAND_LATENCY + 300  # 5 min preparation

        burn = Burn(
            delta_v=dv_eci,
            execution_time=burn_time
        )

        self.eol_scheduled = True
        state.is_eol = True

        return burn

    def plan_evasion_maneuver(self, conjunction: ConjunctionEvent) -> Optional[Burn]:
        """
        Plan an evasion maneuver in the Normal direction.

        The maneuver is scheduled to execute before Time of Closest Approach (TCA).

        Args:
            conjunction: ConjunctionEvent to avoid

        Returns:
            Burn object if evasion is feasible, None otherwise
        """
        if conjunction.evasion_scheduled:
            return None

        # Schedule burn 2 minutes before TCA (gives time for command latency)
        burn_time = conjunction.tca_time - 120.0

        # Ensure burn is in future (account for latency)
        min_time = self.propagator.simulation_time + COMMAND_LATENCY
        if burn_time < min_time:
            burn_time = min_time + 60.0

        # Compute evasion delta-V in Normal direction
        # Use the current state to compute RTN frame
        state = self.propagator.state
        dv_rtn = np.array([0.0, 0.0, EVASION_DV_NORMAL])
        dv_eci = rtn_to_eci(dv_rtn, state.position, state.velocity)

        burn = Burn(
            delta_v=dv_eci,
            execution_time=burn_time
        )

        conjunction.evasion_scheduled = True
        self.evasion_scheduled = True

        return burn

    def plan_recovery_maneuver(self) -> Optional[Burn]:
        """
        Plan a recovery maneuver to return to station-keeping box.

        The recovery burn brings the spacecraft back within 80% of the box.

        Returns:
            Burn object if recovery is needed and feasible, None otherwise
        """
        if self.recovery_scheduled or not self.evasion_scheduled:
            return None

        state = self.propagator.state
        ref_pos = self.propagator.station_keeping_ref

        if ref_pos is None:
            return None

        # Check current distance from reference
        distance = np.linalg.norm(state.position - ref_pos)
        threshold = STATION_KEEPING_BOX * RECOVERY_THRESHOLD_RATIO

        # Only recover if we're outside the recovery threshold
        if distance < threshold:
            return None

        # Calculate delta-V to return to reference position
        # This is a simplified approach - in practice would solve Lambert's problem
        displacement = ref_pos - state.position

        # Convert displacement to RTN frame
        displacement_rtn = eci_to_rtn(displacement, state.position, state.velocity)

        # Apply delta-V in transverse and normal directions
        dv_rtn = np.array([
            0.0,  # Minimal radial adjustment
            displacement_rtn[1] * 0.01,  # Small transverse correction
            displacement_rtn[2] * 0.01  # Small normal correction
        ])

        # Clamp to maximum allowed delta-V
        dv_mag = np.linalg.norm(dv_rtn)
        if dv_mag > MAX_DV:
            dv_rtn = dv_rtn / dv_mag * MAX_DV

        dv_eci = rtn_to_eci(dv_rtn, state.position, state.velocity)

        # Schedule burn after cooldown
        time_since_last = self.propagator.simulation_time - self.propagator.last_maneuver_time
        min_wait = COOLDOWN - time_since_last if time_since_last < COOLDOWN else 0
        burn_time = self.propagator.simulation_time + COMMAND_LATENCY + min_wait

        burn = Burn(
            delta_v=dv_eci,
            execution_time=burn_time
        )

        self.recovery_scheduled = True

        return burn

    def evaluate_conjunctions(self, conjunctions: List[ConjunctionEvent]) -> List[Burn]:
        """
        Evaluate conjunctions and schedule autonomous maneuvers.

        Args:
            conjunctions: List of predicted conjunctions

        Returns:
            List of scheduled burns
        """
        burns = []

        # Check for EOL condition first
        if self.check_eol_condition() and not self.eol_scheduled:
            graveyard_burn = self.schedule_graveyard_transfer()
            if graveyard_burn:
                burns.append(graveyard_burn)

        # Process high and critical risk conjunctions
        for conj in conjunctions:
            if conj.risk_level in ["HIGH", "CRITICAL"] and not conj.evasion_scheduled:
                evasion_burn = self.plan_evasion_maneuver(conj)
                if evasion_burn:
                    burns.append(evasion_burn)
                    # Break - only one evasion at a time
                    break

        # Plan recovery if evasion was completed
        if self.evasion_scheduled and not self.recovery_scheduled:
            recovery_burn = self.plan_recovery_maneuver()
            if recovery_burn:
                burns.append(recovery_burn)

        return burns

    def run_autonomous_cycle(self, debris_propagator: VectorizedPropagator,
                             forecast_interval: float = 3600.0) -> Dict[str, Any]:
        """
        Run a full autonomous decision cycle:
        1. Check EOL condition
        2. Forecast conjunctions
        3. Evaluate and schedule maneuvers

        Args:
            debris_propagator: VectorizedPropagator managing debris objects
            forecast_interval: Time between forecasts [seconds]

        Returns:
            Dictionary with cycle results
        """
        # Check if it's time for a new forecast
        time_since_last = self.propagator.simulation_time - self.last_forecast_time
        should_forecast = time_since_last >= forecast_interval or self.last_forecast_time < 0

        new_conjunctions = []
        scheduled_burns = []

        if should_forecast:
            # Run conjunction forecast
            primary_state = np.concatenate([
                self.propagator.state.position,
                self.propagator.state.velocity
            ])

            new_conjunctions = forecast_conjunctions(
                primary_state,
                debris_propagator,
                forecast_duration=FORECAST_HORIZON,
                time_step=60.0
            )

            self.active_conjunctions = new_conjunctions
            self.last_forecast_time = self.propagator.simulation_time

        # Evaluate conjunctions and schedule maneuvers
        scheduled_burns = self.evaluate_conjunctions(new_conjunctions)

        # Schedule burns through propagator
        for burn in scheduled_burns:
            validation = self.propagator.schedule_burn(burn)
            if not validation["valid"]:
                # Log warning - autonomous burn failed validation
                pass

        return {
            "forecast_performed": should_forecast,
            "conjunctions_detected": len(new_conjunctions),
            "high_risk_conjunctions": sum(1 for c in new_conjunctions if c.risk_level in ["HIGH", "CRITICAL"]),
            "maneuvers_scheduled": len(scheduled_burns),
            "eol_triggered": self.eol_scheduled,
            "evasion_scheduled": self.evasion_scheduled,
            "recovery_scheduled": self.recovery_scheduled
        }


class OrbitalPropagator:
    """
    J2-perturbed orbital propagator with burn scheduling and fuel tracking.
    """

    def __init__(
        self,
        initial_state: SpacecraftState,
        isp: float = ISP,
        ground_stations: Optional[List[GroundStation]] = None
    ):
        self.state = initial_state
        self.isp = isp
        self.scheduled_burns: List[Burn] = []
        self.ground_stations = ground_stations or []
        self.simulation_time: float = 0.0  # seconds since epoch
        self.state_history: List[SpacecraftState] = [initial_state]
        self.last_maneuver_time: float = -COOLDOWN  # Track last burn time for cooldown
        self.station_keeping_ref: Optional[np.ndarray] = initial_state.position.copy()  # Reference position for station-keeping
        self.out_of_station_keeping: bool = False
        
    def schedule_burn(self, burn: Burn) -> Dict[str, Any]:
        """
        Schedule an impulsive burn after validating LoS and fuel constraints.

        Args:
            burn: Burn object to schedule

        Returns:
            Validation result dictionary
        """
        validation = {
            "valid": True,
            "los_check": {},
            "fuel_check": {},
            "latency_check": {},
            "cooldown_check": {},
            "max_dv_check": {},
            "errors": []
        }

        # Check fuel availability
        total_mass = self.state.dry_mass + self.state.fuel_mass
        fuel_needed = calculate_fuel_consumed(burn.delta_v, self.isp, total_mass)

        if fuel_needed > self.state.fuel_mass:
            validation["valid"] = False
            validation["fuel_check"] = {
                "required_kg": float(fuel_needed),
                "available_kg": float(self.state.fuel_mass),
                "status": "INSUFFICIENT"
            }
            validation["errors"].append(f"Insufficient fuel: need {fuel_needed:.2f} kg")
        else:
            validation["fuel_check"] = {
                "required_kg": float(fuel_needed),
                "available_kg": float(self.state.fuel_mass),
                "status": "OK"
            }

        # Check command latency: burn must be at least COMMAND_LATENCY seconds in the future
        time_to_burn = burn.execution_time - self.simulation_time
        if time_to_burn < COMMAND_LATENCY:
            validation["valid"] = False
            validation["latency_check"] = {
                "time_to_burn_s": float(time_to_burn),
                "minimum_latency_s": COMMAND_LATENCY,
                "status": "TOO_SOON"
            }
            validation["errors"].append(
                f"Command latency violation: burn in {time_to_burn:.1f}s, minimum {COMMAND_LATENCY}s"
            )
        else:
            validation["latency_check"] = {
                "time_to_burn_s": float(time_to_burn),
                "minimum_latency_s": COMMAND_LATENCY,
                "status": "OK"
            }

        # Check cooldown: must wait COOLDOWN seconds since last burn
        time_since_last_burn = self.simulation_time - self.last_maneuver_time
        if time_since_last_burn < COOLDOWN and self.scheduled_burns:
            validation["valid"] = False
            validation["cooldown_check"] = {
                "time_since_last_burn_s": float(time_since_last_burn),
                "required_cooldown_s": COOLDOWN,
                "status": "COOLDOWN_ACTIVE"
            }
            validation["errors"].append(
                f"Cooldown active: {time_since_last_burn:.1f}s since last burn, need {COOLDOWN}s"
            )
        else:
            validation["cooldown_check"] = {
                "time_since_last_burn_s": float(time_since_last_burn),
                "required_cooldown_s": COOLDOWN,
                "status": "OK"
            }

        # Check maximum delta-V constraint
        dv_mag = np.linalg.norm(burn.delta_v)
        if dv_mag > MAX_DV:
            validation["valid"] = False
            validation["max_dv_check"] = {
                "dv_mag_mps": float(dv_mag),
                "max_dv_mps": MAX_DV,
                "status": "EXCEEDED"
            }
            validation["errors"].append(
                f"Max delta-V exceeded: {dv_mag:.2f} m/s, maximum {MAX_DV} m/s"
            )
        else:
            validation["max_dv_check"] = {
                "dv_mag_mps": float(dv_mag),
                "max_dv_mps": MAX_DV,
                "status": "OK"
            }

        # Check LoS to ground stations at burn time
        # For burns scheduled in the future, we estimate position at burn time
        los_results = {}
        has_los = False

        for gs_data in GROUND_STATIONS:
            name, lat, lon, alt, mask = gs_data
            gs = GroundStation(name=name, latitude=lat, longitude=lon, altitude=alt, min_elevation=mask)

            # Estimate position at burn time (simplified - in practice would propagate forward)
            los_result = check_line_of_sight(
                self.state.position,
                gs,
                self.state.timestamp
            )
            los_results[name] = los_result
            if los_result["in_line_of_sight"]:
                has_los = True

        validation["los_check"] = los_results

        if not has_los:
            validation["valid"] = False
            validation["errors"].append("No Line-of-Sight to any ground station at current time")

        if validation["valid"]:
            self.scheduled_burns.append(burn)
            # Sort burns by execution time
            self.scheduled_burns.sort(key=lambda b: b.execution_time)

        return validation
    
    def step(self, dt: float, space_objects: Optional[List[SpacecraftState]] = None) -> Dict[str, Any]:
        """
        Advance simulation by one time step.

        Args:
            dt: Time step in seconds
            space_objects: Optional list of other space objects for collision detection

        Returns:
            Step result dictionary
        """
        # Create state array for integration
        state_array = np.concatenate([self.state.position, self.state.velocity])

        # Execute any scheduled burns that should occur during this step
        maneuvers_executed = []
        for burn in self.scheduled_burns:
            if not burn.executed and burn.execution_time <= self.simulation_time + dt:
                try:
                    state_array, new_fuel = apply_impulsive_burn(
                        state_array,
                        self.state.fuel_mass,
                        burn,
                        self.isp,
                        self.state.dry_mass
                    )
                    burn.executed = True
                    burn.execution_timestamp = self.state.timestamp + timedelta(seconds=burn.execution_time - self.simulation_time)
                    burn.fuel_consumed = self.state.fuel_mass - new_fuel
                    self.state.fuel_mass = new_fuel
                    self.last_maneuver_time = self.simulation_time

                    maneuvers_executed.append({
                        "execution_time": burn.execution_time,
                        "delta_v": burn.delta_v.tolist(),
                        "fuel_consumed_kg": float(burn.fuel_consumed),
                        "status": "SUCCESS"
                    })
                except ValueError as e:
                    burn.executed = True  # Mark as executed to avoid retry
                    maneuvers_executed.append({
                        "execution_time": burn.execution_time,
                        "error": str(e),
                        "status": "FAILED"
                    })

        # RK4 integration
        state_array = rk4_step(state_array, dt)

        # Update state
        self.state.position = state_array[:3]
        self.state.velocity = state_array[3:]
        self.simulation_time += dt
        self.state.timestamp += timedelta(seconds=dt)

        # Update total mass
        self.state.total_mass = self.state.dry_mass + self.state.fuel_mass

        # Check station-keeping box
        if self.station_keeping_ref is not None:
            in_box = check_station_keeping_box(self.state.position, self.station_keeping_ref)
            if not in_box:
                self.out_of_station_keeping = True

        # Check for collisions
        collisions_detected = []
        if space_objects:
            collisions_detected = detect_collisions(self.state, space_objects)
            self.state.cdm_warnings = collisions_detected

        # Store state history
        self.state_history.append(SpacecraftState(
            position=self.state.position.copy(),
            velocity=self.state.velocity.copy(),
            fuel_mass=self.state.fuel_mass,
            dry_mass=self.state.dry_mass,
            timestamp=self.state.timestamp
        ))

        return {
            "status": "STEP_COMPLETE",
            "new_timestamp": self.state.timestamp.isoformat(),
            "simulation_time": self.simulation_time,
            "collisions_detected": collisions_detected,
            "maneuvers_executed": maneuvers_executed,
            "fuel_remaining_kg": float(self.state.fuel_mass),
            "out_of_station_keeping": self.out_of_station_keeping
        }


def propagate_orbit(
    initial_position: np.ndarray,
    initial_velocity: np.ndarray,
    dt: float,
    total_time: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Propagate an orbit using J2-perturbed RK4 integration.
    
    Args:
        initial_position: Initial position vector [x, y, z] in meters (ECI)
        initial_velocity: Initial velocity vector [vx, vy, vz] in m/s (ECI)
        dt: Integration time step in seconds (recommend 10-60s for LEO)
        total_time: Total propagation time in seconds
        
    Returns:
        Tuple of (positions, velocities) as numpy arrays with shape (n_steps, 3)
        
    Example:
        # ISS-like orbit at ~400km altitude
        r0 = np.array([6.778e6, 0, 0])  # 400km altitude at equator
        v0 = np.array([0, 7.66e3, 0])   # ~7.66 km/s orbital velocity
        positions, velocities = propagate_orbit(r0, v0, dt=60.0, total_time=5400.0)
    """
    # Initialize state
    state = np.concatenate([initial_position, initial_velocity])
    
    # Calculate number of steps
    n_steps = int(total_time / dt) + 1
    
    # Preallocate arrays for efficiency
    positions = np.zeros((n_steps, 3))
    velocities = np.zeros((n_steps, 3))
    
    # Store initial conditions
    positions[0] = initial_position
    velocities[0] = initial_velocity
    
    # Propagate
    for i in range(1, n_steps):
        state = rk4_step(state, dt)
        positions[i] = state[:3]
        velocities[i] = state[3:]
    
    return positions, velocities


def propagate_orbit_with_states(
    initial_position: np.ndarray,
    initial_velocity: np.ndarray,
    dt: float,
    total_time: float
) -> np.ndarray:
    """
    Propagate an orbit and return full state history.
    
    Args:
        initial_position: Initial position vector [x, y, z] in meters (ECI)
        initial_velocity: Initial velocity vector [vx, vy, vz] in m/s (ECI)
        dt: Integration time step in seconds
        total_time: Total propagation time in seconds
        
    Returns:
        Array of state vectors with shape (n_steps, 6) where each row is
        [x, y, z, vx, vy, vz]
    """
    positions, velocities = propagate_orbit(
        initial_position, initial_velocity, dt, total_time
    )
    return np.hstack([positions, velocities])


# Predefined ground stations
IIT_DELHI = GroundStation(
    name="IIT Delhi Ground Station",
    latitude=28.5449,
    longitude=77.1926,
    altitude=0.230,
    min_elevation=10.0
)
