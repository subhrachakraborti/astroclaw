"""
FastAPI application entry point for AstroClaw: The future!
IIT Tryst'26 National Space Hackathon

A J2-perturbed orbital propagation service using 4th-order Runge-Kutta integration
with impulsive burn scheduling, fuel tracking, and Line-of-Sight validation.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api.routes import router

# Create FastAPI application
app = FastAPI(
    title="AstroClaw: The future!",
    description="""
    **IIT Tryst'26 National Space Hackathon**

    J2-perturbed orbital propagation service with 4th-order Runge-Kutta integration,
    impulsive burn scheduling, fuel mass tracking, and Line-of-Sight validation.

    ## Features

    * **ECI J2000 Frame**: Earth-Centered Inertial coordinate system
    * **J2 Perturbation**: Earth's equatorial bulge acceleration modeling
    * **RK4 Integration**: 4th-order Runge-Kutta for accurate orbit propagation
    * **Impulsive Burns**: Delta-V maneuver planning with Tsiolkovsky equation
    * **Fuel Tracking**: 50kg initial fuel with consumption calculation
    * **LoS Validation**: Line-of-Sight checks to ground stations (IIT Delhi)
    * **CDM Warnings**: Conjunction Data Messages for collision detection
    * **Orbital Insight Dashboard**: Real-time visualization of 55 satellites and 10,000+ debris

    ## API Endpoints

    ### Telemetry
    * `POST /api/telemetry` - Update physics state with state vectors

    ### Maneuvers
    * `POST /api/maneuver/schedule` - Schedule impulsive burn sequences

    ### Simulation
    * `POST /api/simulate/step` - Advance simulation with physics integration

    ### Visualization
    * `GET /api/visualization/snapshot` - High-density orbital data for dashboard
    * `GET /dashboard` - Orbital Insight web interface

    ### Status
    * `GET /api/spacecraft/status` - Current spacecraft state
    * `GET /health` - Service health check
    """,
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Add CORS middleware for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API routes
app.include_router(router, prefix="")

# Mount static files for dashboard
app.mount("/dashboard", StaticFiles(directory="app/static", html=True), name="dashboard")
app.mount("/media", StaticFiles(directory="public/media"), name="media")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
