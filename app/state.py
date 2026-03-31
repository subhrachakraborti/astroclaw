"""
Simulation state management for AstroClaw: The future!

This module provides a singleton SimulationState class to manage
the current simulation time, satellite state, fuel mass, maneuver queue,
debris catalog, and autonomous maneuver capabilities.
"""

import numpy as np
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from threading import Lock

from .physics.engine import (
    SpacecraftState, OrbitalPropagator, Burn,
    rtn_to_eci, check_los,
    VectorizedPropagator, AutonomousManeuverManager,
    generate_debris_catalog, ConjunctionEvent
)
from .physics.constants import (
    M_DRY, M_FUEL_INIT, ISP, MAX_DV, COOLDOWN,
    COMMAND_LATENCY, GROUND_STATIONS, DEBRIS_COUNT,
    DEBRIS_ALTITUDE_MIN, DEBRIS_ALTITUDE_MAX
)


class SimulationState:
    """
    Singleton simulation state manager.

    Tracks:
    - Current simulation time
    - Satellite state (ECI position/velocity)
    - Fuel mass (wet and dry)
    - Maneuver queue with cooldown tracking
    - Station-keeping reference and status
    - Debris catalog with vectorized propagation
    - Autonomous maneuver manager
    - Active conjunctions and warnings
    """

    _instance: Optional['SimulationState'] = None
    _lock: Lock = Lock()

    def __new__(cls) -> 'SimulationState':
        """Singleton pattern implementation."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """Initialize simulation state with default LEO orbit and debris catalog."""
        if self._initialized:
            return

        # Current simulation time (seconds from epoch)
        self.simulation_time: float = 0.0

        # Satellite state [km, km/s]
        self.position: np.ndarray = np.array([6778.137, 0.0, 0.0])  # ~400km altitude
        self.velocity: np.ndarray = np.array([0.0, 7.66, 0.0])     # ~7.66 km/s

        # Mass properties
        self.mass_dry: float = M_DRY
        self.mass_fuel: float = M_FUEL_INIT

        # Propulsion constraints
        self.isp: float = ISP
        self.max_dv: float = MAX_DV
        self.cooldown: float = COOLDOWN
        self.last_maneuver_time: float = -COOLDOWN  # Allow immediate first burn

        # Command latency
        self.command_latency: float = COMMAND_LATENCY

        # Maneuver queue (list of Burn objects)
        self.maneuver_queue: List[Burn] = []

        # Station-keeping reference (initial position)
        self.station_keeping_ref: Optional[np.ndarray] = self.position.copy()
        self.out_of_station_keeping: bool = False

        # Ground station network status
        self.has_los: bool = True  # Assume LOS at start

        # Debris catalog
        self.debris_states: Optional[np.ndarray] = None
        self.debris_propagator: Optional[VectorizedPropagator] = None

        # Autonomous maneuver manager
        self.autonomous_manager: Optional[AutonomousManeuverManager] = None

        # Active conjunctions
        self.active_conjunctions: List[ConjunctionEvent] = []

        # Autonomous mode flag
        self.autonomous_mode: bool = True

        # Lock for thread-safe operations
        self.state_lock: Lock = Lock()

        # Initialize propagator for physics calculations
        initial_state = SpacecraftState(
            position=self.position,
            velocity=self.velocity,
            fuel_mass=self.mass_fuel,
            dry_mass=self.mass_dry,
            timestamp=datetime.now(timezone.utc)
        )
        self.propagator = OrbitalPropagator(
            initial_state=initial_state,
            isp=self.isp
        )

        # Initialize autonomous manager
        self.autonomous_manager = AutonomousManeuverManager(self.propagator)

        # Initialize debris catalog
        self._initialize_debris_catalog()

        self._initialized = True

    def _initialize_debris_catalog(self, n_debris: int = DEBRIS_COUNT):
        """
        Initialize the debris catalog with realistic orbital objects.

        Args:
            n_debris: Number of debris objects to generate
        """
        # Generate debris states
        self.debris_states = generate_debris_catalog(
            n_debris=n_debris,
            alt_min=DEBRIS_ALTITUDE_MIN,
            alt_max=DEBRIS_ALTITUDE_MAX
        )

        # Initialize vectorized propagator for debris
        self.debris_propagator = VectorizedPropagator(self.debris_states)

    def get_telemetry(self) -> dict:
        """
        Get current satellite telemetry.

        Returns:
            Dictionary with timestamp, position, velocity, and mass information
        """
        with self.state_lock:
            total_mass = self.mass_dry + self.mass_fuel
            return {
                "timestamp": self.simulation_time,
                "position": self.position.copy().tolist(),
                "velocity": self.velocity.copy().tolist(),
                "mass_wet": float(total_mass),
                "mass_fuel": float(self.mass_fuel),
                "mass_dry": float(self.mass_dry),
                "out_of_station_keeping": self.out_of_station_keeping,
                "has_los": self.has_los,
                "is_eol": self.propagator.state.is_eol,
                "in_graveyard": self.propagator.state.in_graveyard,
                "autonomous_mode": self.autonomous_mode,
                "active_conjunctions_count": len(self.active_conjunctions)
            }

    def schedule_maneuver(
        self,
        burn_time: float,
        dv_rtn: List[float]
    ) -> dict:
        """
        Schedule a maneuver with validation.

        Args:
            burn_time: Simulation time when burn should execute [seconds]
            dv_rtn: Delta-V vector in RTN frame [vr, vt, vn] [m/s]

        Returns:
            Dictionary with validation results and status
        """
        with self.state_lock:
            # Convert RTN to ECI
            dv_rtn_array = np.array(dv_rtn)
            dv_eci = rtn_to_eci(dv_rtn_array, self.position, self.velocity)

            # Create Burn object
            burn = Burn(
                delta_v=dv_eci,
                execution_time=burn_time
            )

            # Validate and schedule
            validation = self.propagator.schedule_burn(burn)

            # Update local state if successful
            if validation["valid"]:
                self.maneuver_queue.append(burn)

            return validation

    def step(self, dt: float) -> dict:
        """
        Advance simulation by one time step.

        Args:
            dt: Time step in seconds

        Returns:
            Dictionary with step results including executed maneuvers and autonomous actions
        """
        with self.state_lock:
            # Check LOS at current time
            self.has_los = check_los(
                self.position,
                datetime.now(timezone.utc)
            )

            # Run autonomous cycle if enabled
            autonomous_result = {}
            if self.autonomous_mode and self.debris_propagator and self.autonomous_manager:
                autonomous_result = self.autonomous_manager.run_autonomous_cycle(
                    self.debris_propagator,
                    forecast_interval=3600.0  # Forecast every hour of sim time
                )
                self.active_conjunctions = self.autonomous_manager.active_conjunctions

            # Execute propagation step
            result = self.propagator.step(dt)

            # Propagate debris (vectorized)
            if self.debris_propagator:
                self.debris_states = self.debris_propagator.propagate(dt)

            # Update local state from propagator
            self.position = self.propagator.state.position.copy()
            self.velocity = self.propagator.state.velocity.copy()
            self.mass_fuel = self.propagator.state.fuel_mass
            self.simulation_time = self.propagator.simulation_time
            self.last_maneuver_time = self.propagator.last_maneuver_time
            self.out_of_station_keeping = self.propagator.out_of_station_keeping

            # Update maneuver queue (remove executed burns)
            self.maneuver_queue = [b for b in self.maneuver_queue if not b.executed]

            # Add autonomous results to step result
            result.update({
                "autonomous_mode": self.autonomous_mode,
                "autonomous_result": autonomous_result,
                "active_conjunctions_count": len(self.active_conjunctions)
            })

            return result

    def reset(self):
        """Reset simulation to initial state."""
        with self.state_lock:
            self.simulation_time = 0.0
            self.position = np.array([6778.137, 0.0, 0.0])
            self.velocity = np.array([0.0, 7.66, 0.0])
            self.mass_fuel = M_FUEL_INIT
            self.last_maneuver_time = -COOLDOWN
            self.maneuver_queue = []
            self.station_keeping_ref = self.position.copy()
            self.out_of_station_keeping = False
            self.has_los = True
            self.active_conjunctions = []
            self.autonomous_mode = True

            # Reinitialize debris catalog
            self._initialize_debris_catalog()

            # Reinitialize propagator
            initial_state = SpacecraftState(
                position=self.position,
                velocity=self.velocity,
                fuel_mass=self.mass_fuel,
                dry_mass=self.mass_dry,
                timestamp=datetime.now(timezone.utc)
            )
            self.propagator = OrbitalPropagator(
                initial_state=initial_state,
                isp=self.isp
            )

            # Reinitialize autonomous manager
            self.autonomous_manager = AutonomousManeuverManager(self.propagator)


# Global singleton instance
_sim_state: Optional[SimulationState] = None


def get_simulation_state() -> SimulationState:
    """Get the global simulation state singleton instance."""
    global _sim_state
    if _sim_state is None:
        _sim_state = SimulationState()
    return _sim_state
