// Orbital Insight Dashboard - High-Performance Visualization
// AstroClaw: The future!

const API_BASE = window.location.origin;

// Dashboard State
const state = {
    satellites: [],
    debris: [],
    conjunctions: [],
    autonomousStatus: {},
    groundTracks: {},
    groundTrackBaseMap: null,
    lastUpdate: null,
    updateInterval: null,
    canvasElements: {},
    animationFrame: null
};

// Very lightweight coastline polylines in [lon, lat] for map context.
const CONTINENT_OUTLINES = [
    [[-167, 72], [-150, 69], [-135, 60], [-126, 50], [-124, 40], [-118, 34], [-110, 31], [-97, 24], [-81, 25], [-66, 45], [-80, 58], [-110, 70], [-145, 72], [-167, 72]], // North America
    [[-81, 12], [-74, 5], [-70, -10], [-65, -20], [-60, -30], [-54, -38], [-49, -50], [-68, -55], [-75, -40], [-79, -20], [-81, 0], [-81, 12]], // South America
    [[-17, 35], [0, 45], [20, 55], [40, 60], [60, 55], [80, 50], [100, 55], [130, 50], [150, 45], [160, 60], [180, 70], [180, 35], [150, 20], [120, 10], [90, 8], [70, 15], [45, 25], [25, 35], [5, 38], [-10, 36], [-17, 35]], // Europe + Asia
    [[-20, 37], [0, 35], [20, 30], [35, 22], [45, 12], [50, 2], [42, -10], [35, -20], [20, -30], [10, -35], [0, -35], [-10, -25], [-15, -10], [-15, 5], [-10, 20], [-15, 30], [-20, 37]], // Africa
    [[112, -11], [125, -18], [140, -25], [153, -30], [154, -39], [140, -37], [128, -32], [116, -26], [112, -20], [112, -11]], // Australia
    [[-60, 80], [-20, 82], [20, 80], [60, 78], [100, 76], [140, 74], [180, 72], [-180, 72], [-140, 74], [-100, 76], [-60, 80]], // Greenland/Arctic rim
    [[-180, -60], [-120, -62], [-60, -64], [0, -65], [60, -64], [120, -62], [180, -60]] // Antarctica edge
];

// Initialize Dashboard
async function initDashboard() {
    console.log('Initializing AstroClaw Orbital Insight Dashboard...');

    // Load Mercator basemap used by the ground-track panel.
    loadGroundTrackBaseMap();

    // Initialize canvases
    initCanvases();

    // Fetch initial data
    await fetchSnapshot();
    await fetchConjunctions();
    await fetchAutonomousStatus();

    // Set up auto-refresh (every 5 seconds)
    state.updateInterval = setInterval(fetchAllData, 5000);

    // Handle window resize
    window.addEventListener('resize', handleResize);
}

// Initialize Canvas Elements
function initCanvases() {
    const canvasConfigs = [
        { id: 'orbit-canvas', container: 'orbit-canvas-container', renderer: renderOrbitView },
        { id: 'ground-track-canvas', container: 'ground-track-container', renderer: renderGroundTrack },
        { id: 'bullseye-canvas', container: 'bullseye-container', renderer: renderBullseye },
        { id: 'heatmap-canvas', container: 'heatmap-container', renderer: renderHeatmap }
    ];

    canvasConfigs.forEach(config => {
        const canvas = document.getElementById(config.id);
        const container = document.getElementById(config.container);

        if (canvas && container) {
            // Set canvas size to match container
            canvas.width = container.clientWidth;
            canvas.height = container.clientHeight;

            state.canvasElements[config.id] = {
                canvas: canvas,
                ctx: canvas.getContext('2d'),
                renderer: config.renderer,
                container: container
            };
        }
    });

    // Start animation loop
    animate();
}

// Handle Window Resize
function handleResize() {
    Object.values(state.canvasElements).forEach(el => {
        el.canvas.width = el.container.clientWidth;
        el.canvas.height = el.container.clientHeight;
    });
}

// Fetch All Data
async function fetchAllData() {
    // Step the simulation forward to generate movement
    try {
        await fetch(`${API_BASE}/api/simulate/step`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({step_seconds: 60.0}) // 60s per refresh
        });
    } catch (error) {
        console.error('Error stepping simulation:', error);
    }

    await Promise.all([
        fetchSnapshot(),
        fetchConjunctions(),
        fetchAutonomousStatus()
    ]);
}

// Fetch Snapshot Data
async function fetchSnapshot() {
    try {
        const startTime = performance.now();
        const response = await fetch(`${API_BASE}/api/visualization/snapshot`);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();
        const endTime = performance.now();

        // Update state
        state.satellites = data.satellites;
        state.debris = data.debris;
        state.lastUpdate = new Date(data.timestamp);
        updateGroundTracks();

        // Update UI
        updateStats(data, endTime - startTime);
        updateSatelliteTable();
        updateTimeline();

        console.log(`Snapshot fetched in ${(endTime - startTime).toFixed(2)}ms`);
        console.log(`Satellites: ${data.satellites.length}, Debris: ${data.debris.length}`);

    } catch (error) {
        console.error('Error fetching snapshot:', error);
        showError('Failed to fetch data. Retrying...');
    }
}

function updateGroundTracks() {
    const MAX_TRACK_POINTS = 180;
    const TRACK_RETENTION_MS = 20 * 60 * 1000;
    const now = Date.now();

    state.satellites.forEach(sat => {
        const [id, lat, lon] = sat;
        const key = String(id);

        if (!state.groundTracks[key]) {
            state.groundTracks[key] = [];
        }

        const track = state.groundTracks[key];
        const last = track[track.length - 1];
        const changed = !last || Math.abs(last.lat - lat) > 0.02 || Math.abs(last.lon - lon) > 0.02;

        if (changed) {
            track.push({ lat, lon, t: now });
        }

        // Keep track length bounded and remove stale points.
        while (track.length > MAX_TRACK_POINTS) {
            track.shift();
        }
        while (track.length > 0 && now - track[0].t > TRACK_RETENTION_MS) {
            track.shift();
        }
    });

    // Remove tracks for satellites no longer present.
    const activeIds = new Set(state.satellites.map(sat => String(sat[0])));
    Object.keys(state.groundTracks).forEach(id => {
        if (!activeIds.has(id)) {
            delete state.groundTracks[id];
        }
    });
}

function loadGroundTrackBaseMap() {
    const mapImage = new Image();
    mapImage.onload = () => {
        state.groundTrackBaseMap = mapImage;
        console.log('Ground-track Mercator basemap loaded');
    };
    mapImage.onerror = () => {
        state.groundTrackBaseMap = null;
        console.warn('Ground-track Mercator basemap failed to load');
    };
    mapImage.src = `${API_BASE}/media/mercator-map.svg`;
}

function projectMercator(lat, lon, padding, mapWidth, mapHeight) {
    const clampedLat = Math.max(-85, Math.min(85, lat));
    const lonWrapped = ((lon + 540) % 360) - 180;

    const x = padding + ((lonWrapped + 180) / 360) * mapWidth;
    const mercN = Math.log(Math.tan(Math.PI / 4 + (clampedLat * Math.PI / 180) / 2));
    const maxMerc = Math.log(Math.tan(Math.PI / 4 + (85 * Math.PI / 180) / 2));
    const yNorm = (maxMerc - mercN) / (2 * maxMerc);
    const y = padding + yNorm * mapHeight;

    return { x, y };
}

function drawCoastlines(ctx, padding, mapWidth, mapHeight) {
    ctx.strokeStyle = 'rgba(130, 180, 220, 0.6)';
    ctx.lineWidth = 1.2;

    CONTINENT_OUTLINES.forEach(polyline => {
        if (polyline.length < 2) return;

        ctx.beginPath();
        polyline.forEach(([lon, lat], idx) => {
            const p = projectMercator(lat, lon, padding, mapWidth, mapHeight);
            if (idx === 0) {
                ctx.moveTo(p.x, p.y);
            } else {
                ctx.lineTo(p.x, p.y);
            }
        });
        ctx.stroke();
    });
}

function drawGroundTrackPath(ctx, track, color, padding, mapWidth, mapHeight) {
    if (!track || track.length < 2) return;

    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.globalAlpha = 0.75;

    ctx.beginPath();
    let hasActiveSegment = false;

    for (let i = 0; i < track.length; i++) {
        const point = track[i];
        const p = projectMercator(point.lat, point.lon, padding, mapWidth, mapHeight);

        if (i === 0) {
            ctx.moveTo(p.x, p.y);
            hasActiveSegment = true;
            continue;
        }

        const prev = track[i - 1];
        const lonJump = Math.abs(point.lon - prev.lon);

        // Split line near the date line so the track remains visually continuous.
        if (lonJump > 180) {
            if (hasActiveSegment) {
                ctx.stroke();
            }
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            hasActiveSegment = true;
        } else {
            ctx.lineTo(p.x, p.y);
        }
    }

    if (hasActiveSegment) {
        ctx.stroke();
    }
    ctx.globalAlpha = 1;
}

// Fetch Conjunctions
async function fetchConjunctions() {
    try {
        const response = await fetch(`${API_BASE}/api/conjunctions`);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();
        state.conjunctions = data;

        updateConjunctionAlerts();
        console.log(`Conjunctions: ${data.length}`);

    } catch (error) {
        console.error('Error fetching conjunctions:', error);
    }
}

// Fetch Autonomous Status
async function fetchAutonomousStatus() {
    try {
        const response = await fetch(`${API_BASE}/api/autonomous/status`);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();
        state.autonomousStatus = data;

        updateAutonomousStatus();
        console.log('Autonomous status updated:', data);

    } catch (error) {
        console.error('Error fetching autonomous status:', error);
    }
}

// Update Statistics Display
function updateStats(data, fetchTime) {
    document.getElementById('stat-satellites').textContent = data.satellites.length;
    document.getElementById('stat-debris').textContent = data.debris.length.toLocaleString();
    document.getElementById('stat-total').textContent = data.total_objects.toLocaleString();
    document.getElementById('stat-time').textContent = data.data_generation_time_ms.toFixed(1) + 'ms';

    // Update timestamps
    const now = new Date();
    document.getElementById('last-update').textContent = `Last Update: ${formatTime(now)}`;
}

// Update Conjunction Alerts
function updateConjunctionAlerts() {
    const container = document.getElementById('conjunction-alerts');

    if (!container) return;

    container.innerHTML = '';

    if (state.conjunctions.length === 0) {
        container.innerHTML = '<div class="alert alert-success">No conjunctions detected in 24h forecast</div>';
        return;
    }

    // Sort by risk level and TCA
    const sortedConjunctions = [...state.conjunctions].sort((a, b) => {
        const riskOrder = { 'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3 };
        return riskOrder[a.risk_level] - riskOrder[b.risk_level];
    });

    // Show top 5 conjunctions
    sortedConjunctions.slice(0, 5).forEach(conj => {
        const alertClass = getAlertClass(conj.risk_level);
        const tcaDate = new Date(conj.tca_time_iso);
        const timeToTca = Math.round((tcaDate - new Date()) / 1000 / 60); // minutes

        const alert = document.createElement('div');
        alert.className = `alert ${alertClass}`;
        alert.innerHTML = `
            <div class="alert-header">
                <strong>CONJUNCTION ALERT - Object #${conj.object_id}</strong>
                <span class="badge ${conj.risk_level.toLowerCase()}">${conj.risk_level}</span>
            </div>
            <div class="alert-details">
                <div class="alert-item">
                    <span>Miss Distance:</span>
                    <strong>${(conj.miss_distance_km || conj.miss_distance_m / 1000).toFixed(3)} km</strong>
                </div>
                <div class="alert-item">
                    <span>TCA:</span>
                    <strong>${timeToTca} min</strong>
                </div>
                <div class="alert-item">
                    <span>Rel Velocity:</span>
                    <strong>${(conj.relative_velocity_kms || conj.relative_velocity_mps / 1000).toFixed(3)} km/s</strong>
                </div>
                <div class="alert-item">
                    <span>Probability:</span>
                    <strong>${(conj.probability * 100).toFixed(1)}%</strong>
                </div>
            </div>
            <div class="alert-actions">
                ${conj.evasion_scheduled ? '<span class="action-tag evasion">Evasion Scheduled</span>' : ''}
                ${conj.recovery_scheduled ? '<span class="action-tag recovery">Recovery Scheduled</span>' : ''}
            </div>
        `;
        container.appendChild(alert);
    });
}

// Update Autonomous Status
function updateAutonomousStatus() {
    const container = document.getElementById('autonomous-status');

    if (!container) return;

    const status = state.autonomousStatus;

    container.innerHTML = `
        <div class="status-item">
            <span>Autonomous Mode:</span>
            <span class="status-value ${status.enabled ? 'active' : 'inactive'}">
                ${status.enabled ? 'ENABLED' : 'DISABLED'}
            </span>
        </div>
        <div class="status-item">
            <span>End-of-Life:</span>
            <span class="status-value ${status.eol_triggered ? 'warning' : 'ok'}">
                ${status.eol_triggered ? 'TRIGGERED' : 'OK'}
            </span>
        </div>
        <div class="status-item">
            <span>Active Conjunctions:</span>
            <span class="status-value">${status.active_conjunctions_count}</span>
        </div>
        <div class="status-item">
            <span>High Risk:</span>
            <span class="status-value ${status.high_risk_conjunctions > 0 ? 'critical' : 'ok'}">
                ${status.high_risk_conjunctions}
            </span>
        </div>
        <div class="status-actions">
            <div class="action-item">
                <span>Evasion Scheduled:</span>
                <span class="action-status ${status.evasion_scheduled ? 'scheduled' : 'none'}">
                    ${status.evasion_scheduled ? 'YES' : 'NO'}
                </span>
            </div>
            <div class="action-item">
                <span>Recovery Scheduled:</span>
                <span class="action-status ${status.recovery_scheduled ? 'scheduled' : 'none'}">
                    ${status.recovery_scheduled ? 'YES' : 'NO'}
                </span>
            </div>
            <div class="action-item">
                <span>Graveyard Scheduled:</span>
                <span class="action-status ${status.graveyard_scheduled ? 'scheduled' : 'none'}">
                    ${status.graveyard_scheduled ? 'YES' : 'NO'}
                </span>
            </div>
        </div>
    `;
}

function getAlertClass(riskLevel) {
    switch(riskLevel) {
        case 'CRITICAL': return 'alert-critical';
        case 'HIGH': return 'alert-high';
        case 'MEDIUM': return 'alert-medium';
        default: return 'alert-low';
    }
}

// Update Satellite Table
function updateSatelliteTable() {
    const tbody = document.getElementById('satellite-table-body');
    tbody.innerHTML = '';

    state.satellites.forEach(sat => {
        const [id, lat, lon, alt, fuel, efficiency, inclination] = sat;
        const orbitType = getOrbitType(alt);

        const row = document.createElement('tr');
        row.innerHTML = `
            <td><strong>#${id}</strong></td>
            <td><span class="orbit-badge ${orbitType.class}">${orbitType.name}</span></td>
            <td>${lat.toFixed(4)}°</td>
            <td>${lon.toFixed(4)}°</td>
            <td>${alt.toFixed(1)}</td>
            <td>${inclination.toFixed(1)}°</td>
            <td>
                <div class="fuel-indicator">
                    <div class="fuel-level">
                        <div class="fuel-fill" style="width: ${(fuel / 60) * 100}%; background: ${getFuelColor(fuel)};"></div>
                    </div>
                    <span class="fuel-text">${fuel.toFixed(1)}</span>
                </div>
            </td>
            <td>
                <div class="progress-bar">
                    <div class="progress-fill ${getEfficiencyClass(efficiency)}" style="width: ${efficiency * 100}%;"></div>
                </div>
                <small>${(efficiency * 100).toFixed(0)}%</small>
            </td>
        `;
        tbody.appendChild(row);
    });
}

// Update Timeline
function updateTimeline() {
    const container = document.getElementById('timeline-container');
    container.innerHTML = '';

    // Generate sample timeline events
    const events = [
        {
            time: 'T+0h',
            title: 'Orbit Initialization',
            description: 'All satellites initialized in nominal orbits'
        },
        {
            time: 'T+2h',
            title: 'Fuel Efficiency Check',
            description: '55 satellites operational, fuel levels within parameters'
        },
        {
            time: 'T+4h',
            title: 'Debris Avoidance Maneuver',
            description: 'SAT-12 performing station-keeping burn',
            type: 'warning'
        },
        {
            time: 'T+6h',
            title: 'Conjunction Alert',
            description: 'SAT-23: High-risk approach with debris object #7842',
            type: 'critical'
        },
        {
            time: 'T+8h',
            title: 'Routine Maintenance',
            description: 'GEO satellite constellation status check'
        }
    ];

    events.forEach(event => {
        const item = document.createElement('div');
        item.className = `timeline-item ${event.type || ''}`;
        item.innerHTML = `
            <div class="timeline-time">${event.time}</div>
            <div class="timeline-content">
                <div class="timeline-title">${event.title}</div>
                <div class="timeline-description">${event.description}</div>
            </div>
        `;
        container.appendChild(item);
    });
}

// Animation Loop
function animate() {
    Object.values(state.canvasElements).forEach(el => {
        el.renderer(el.ctx, el.canvas.width, el.canvas.height);
    });

    state.animationFrame = requestAnimationFrame(animate);
}

// Render 2D Orbit View
function renderOrbitView(ctx, width, height) {
    // Clear canvas
    ctx.fillStyle = '#1A1A2E';
    ctx.fillRect(0, 0, width, height);

    const centerX = width / 2;
    const centerY = height / 2;
    const maxRadius = Math.min(width, height) / 2 - 20;

    // Draw Earth
    const earthRadius = maxRadius * 0.3;
    const earthGradient = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, earthRadius);
    earthGradient.addColorStop(0, '#4A90E2');
    earthGradient.addColorStop(0.7, '#1E3A5F');
    earthGradient.addColorStop(1, '#0D1B2A');

    ctx.beginPath();
    ctx.arc(centerX, centerY, earthRadius, 0, Math.PI * 2);
    ctx.fillStyle = earthGradient;
    ctx.fill();

    // Draw orbit rings
    ctx.strokeStyle = 'rgba(0, 212, 255, 0.2)';
    ctx.lineWidth = 1;

    for (let i = 1; i <= 3; i++) {
        ctx.beginPath();
        ctx.arc(centerX, centerY, earthRadius + (maxRadius - earthRadius) * (i / 3), 0, Math.PI * 2);
        ctx.stroke();
    }

    // Draw satellites
    state.satellites.forEach(sat => {
        const [id, lat, lon, alt, fuel, efficiency, inclination] = sat;

        // Calculate position based on altitude and longitude
        const normalizedAlt = (alt - 400) / 35000; // Normalize 0-1
        const angle = (lon + Date.now() * 0.01) * (Math.PI / 180); // Add time-based rotation
        const radius = earthRadius + 20 + normalizedAlt * (maxRadius - earthRadius - 20);

        const x = centerX + Math.cos(angle) * radius;
        const y = centerY + Math.sin(angle) * radius * 0.3; // Flatten for 3D effect

        // Determine color based on orbit type
        const color = getOrbitColor(alt);

        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();

        // Add glow effect
        ctx.shadowColor = color;
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;
    });

    // Draw debris (batch rendering for performance)
    ctx.fillStyle = 'rgba(255, 255, 255, 0.6)';
    ctx.beginPath();

    const debrisCount = Math.min(state.debris.length, 2000); // Limit for performance
    for (let i = 0; i < debrisCount; i++) {
        const [lat, lon, alt, size, velocity] = state.debris[i];

        const normalizedAlt = (alt - 400) / 1000;
        const angle = (lon + Date.now() * 0.005) * (Math.PI / 180);
        const radius = earthRadius + 15 + normalizedAlt * (maxRadius - earthRadius - 30);

        const x = centerX + Math.cos(angle) * radius;
        const y = centerY + Math.sin(angle) * radius * 0.3;

        ctx.moveTo(x, y);
        ctx.arc(x, y, Math.max(0.5, size / 5), 0, Math.PI * 2);
    }

    ctx.fill();
}

// Render Ground Track Map
function renderGroundTrack(ctx, width, height) {
    // Clear canvas
    ctx.fillStyle = '#1A1A2E';
    ctx.fillRect(0, 0, width, height);

    const padding = 20;
    const mapWidth = width - padding * 2;
    const mapHeight = height - padding * 2;

    // Draw Mercator image backdrop when available.
    if (state.groundTrackBaseMap) {
        ctx.drawImage(state.groundTrackBaseMap, padding, padding, mapWidth, mapHeight);
        ctx.fillStyle = 'rgba(10, 14, 30, 0.35)';
        ctx.fillRect(padding, padding, mapWidth, mapHeight);
    }

    // Draw grid
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.1)';
    ctx.lineWidth = 1;

    // Latitude lines (Mercator)
    for (let lat = -80; lat <= 80; lat += 20) {
        const p = projectMercator(lat, 0, padding, mapWidth, mapHeight);
        const y = p.y;
        ctx.beginPath();
        ctx.moveTo(padding, y);
        ctx.lineTo(width - padding, y);
        ctx.stroke();
    }

    // Longitude lines
    for (let lon = -180; lon < 180; lon += 30) {
        const x = padding + ((lon + 180) / 360) * mapWidth;
        ctx.beginPath();
        ctx.moveTo(x, padding);
        ctx.lineTo(x, height - padding);
        ctx.stroke();
    }

    // Draw equator
    ctx.strokeStyle = 'rgba(0, 212, 255, 0.5)';
    ctx.lineWidth = 2;
    const eq = projectMercator(0, 0, padding, mapWidth, mapHeight);
    ctx.beginPath();
    ctx.moveTo(padding, eq.y);
    ctx.lineTo(width - padding, eq.y);
    ctx.stroke();

    // Draw prime meridian
    ctx.beginPath();
    ctx.moveTo(padding + mapWidth / 2, padding);
    ctx.lineTo(padding + mapWidth / 2, height - padding);
    ctx.stroke();

    // Fallback coastlines if map image is unavailable.
    if (!state.groundTrackBaseMap) {
        drawCoastlines(ctx, padding, mapWidth, mapHeight);
    }

    // Draw continuous ground tracks first so satellite markers stay visible on top.
    state.satellites.forEach(sat => {
        const [id, lat, lon, alt] = sat;
        const color = getOrbitColor(alt);
        const track = state.groundTracks[String(id)];
        drawGroundTrackPath(ctx, track, color, padding, mapWidth, mapHeight);
    });

    // Draw satellites
    state.satellites.forEach(sat => {
        const [id, lat, lon, alt, fuel, efficiency, inclination] = sat;
        const point = projectMercator(lat, lon, padding, mapWidth, mapHeight);
        const x = point.x;
        const y = point.y;

        const color = getOrbitColor(alt);

        ctx.beginPath();
        ctx.arc(x, y, 5, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
    });

    // Draw debris (simplified representation)
    ctx.fillStyle = 'rgba(255, 255, 255, 0.3)';

    const debrisSample = state.debris.filter((_, i) => i % 50 === 0);
    debrisSample.forEach(deb => {
        const [lat, lon, alt, size, velocity] = deb;
        const point = projectMercator(lat, lon, padding, mapWidth, mapHeight);
        const x = point.x;
        const y = point.y;

        ctx.beginPath();
        ctx.arc(x, y, 1.5, 0, Math.PI * 2);
        ctx.fill();
    });
}

// Render Bullseye Plot
function renderBullseye(ctx, width, height) {
    // Clear canvas
    ctx.fillStyle = '#1A1A2E';
    ctx.fillRect(0, 0, width, height);

    const centerX = width / 2;
    const centerY = height / 2;
    const maxRadius = Math.min(width, height) / 2 - 20;

    // Draw concentric circles (range rings)
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)';
    ctx.lineWidth = 1;

    const ranges = [1000, 2000, 5000, 10000, 20000];
    ranges.forEach((range, i) => {
        const radius = (range / 20000) * maxRadius;
        ctx.beginPath();
        ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
        ctx.stroke();

        // Add label
        ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
        ctx.font = '10px Arial';
        ctx.textAlign = 'center';
        ctx.fillText(`${range}km`, centerX, centerY - radius - 5);
    });

    // Draw crosshair
    ctx.beginPath();
    ctx.moveTo(centerX - maxRadius, centerY);
    ctx.lineTo(centerX + maxRadius, centerY);
    ctx.moveTo(centerX, centerY - maxRadius);
    ctx.lineTo(centerX, centerY + maxRadius);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.1)';
    ctx.stroke();

    // Plot debris in polar coordinates
    ctx.fillStyle = 'rgba(255, 107, 107, 0.6)';

    const debSample = state.debris.filter((_, i) => i % 20 === 0);
    debSample.forEach(deb => {
        const [lat, lon, alt, size, velocity] = deb;

        // Convert to polar coordinates relative to center
        const range = (alt - 400) / 1000;
        const angle = (lat / 90) * Math.PI;

        const radius = (range / 20) * maxRadius;
        const x = centerX + Math.cos(angle) * radius;
        const y = centerY + Math.sin(angle) * radius;

        const sizeRadius = Math.max(1, size / 3);

        ctx.beginPath();
        ctx.arc(x, y, sizeRadius, 0, Math.PI * 2);
        ctx.fill();
    });

    // Draw center marker
    ctx.fillStyle = '#00FF88';
    ctx.beginPath();
    ctx.arc(centerX, centerY, 5, 0, Math.PI * 2);
    ctx.fill();

    // Draw "you are here" text
    ctx.fillStyle = '#00FF88';
    ctx.font = '12px Arial';
    ctx.textAlign = 'center';
    ctx.fillText('Reference Sat', centerX, centerY + maxRadius + 15);
}

// Render Heatmap
function renderHeatmap(ctx, width, height) {
    // Clear canvas
    ctx.fillStyle = '#1A1A2E';
    ctx.fillRect(0, 0, width, height);

    const padding = 30;
    const chartWidth = (width - padding * 3) / 2;
    const chartHeight = height - padding * 2;

    // Fuel Heatmap
    drawFuelHeatmap(ctx, padding, padding, chartWidth, chartHeight);

    // Efficiency Heatmap
    drawEfficiencyHeatmap(ctx, padding * 2 + chartWidth, padding, chartWidth, chartHeight);
}

function drawFuelHeatmap(ctx, x, y, width, height) {
    // Title
    ctx.fillStyle = '#00D4FF';
    ctx.font = '12px Arial';
    ctx.textAlign = 'left';
    ctx.fillText('Fuel Levels by Altitude', x, y - 10);

    // Create altitude bins
    const bins = 10;
    const binWidth = width / bins;
    const maxFuel = 60;

    for (let i = 0; i < bins; i++) {
        const altMin = 400 + i * 3500;
        const altMax = 400 + (i + 1) * 3500;

        // Get satellites in this altitude range
        const satsInRange = state.satellites.filter(sat => sat[3] >= altMin && sat[3] < altMax);

        if (satsInRange.length > 0) {
            const avgFuel = satsInRange.reduce((sum, sat) => sum + sat[4], 0) / satsInRange.length;
            const intensity = avgFuel / maxFuel;

            // Color gradient from red (low) to green (high)
            const color = getHeatmapColor(intensity);

            ctx.fillStyle = color;
            ctx.fillRect(x + i * binWidth + 2, y, binWidth - 4, height);

            // Add label
            ctx.fillStyle = 'rgba(255, 255, 255, 0.8)';
            ctx.font = '9px Arial';
            ctx.textAlign = 'center';
            ctx.fillText(`${(altMax / 1000).toFixed(0)}k`, x + i * binWidth + binWidth / 2, y + height + 15);
        }
    }

    // Y-axis label
    ctx.save();
    ctx.translate(x - 5, y + height / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
    ctx.font = '10px Arial';
    ctx.textAlign = 'center';
    ctx.fillText('Fuel Level', 0, 0);
    ctx.restore();
}

function drawEfficiencyHeatmap(ctx, x, y, width, height) {
    // Title
    ctx.fillStyle = '#00D4FF';
    ctx.font = '12px Arial';
    ctx.textAlign = 'left';
    ctx.fillText('Efficiency by Altitude', x, y - 10);

    // Create altitude bins
    const bins = 10;
    const binWidth = width / bins;

    for (let i = 0; i < bins; i++) {
        const altMin = 400 + i * 3500;
        const altMax = 400 + (i + 1) * 3500;

        // Get satellites in this altitude range
        const satsInRange = state.satellites.filter(sat => sat[3] >= altMin && sat[3] < altMax);

        if (satsInRange.length > 0) {
            const avgEff = satsInRange.reduce((sum, sat) => sum + sat[5], 0) / satsInRange.length;
            const intensity = avgEff;

            // Color gradient from red (low) to green (high)
            const color = getHeatmapColor(intensity);

            ctx.fillStyle = color;
            ctx.fillRect(x + i * binWidth + 2, y, binWidth - 4, height);

            // Add label
            ctx.fillStyle = 'rgba(255, 255, 255, 0.8)';
            ctx.font = '9px Arial';
            ctx.textAlign = 'center';
            ctx.fillText(`${(altMax / 1000).toFixed(0)}k`, x + i * binWidth + binWidth / 2, y + height + 15);
        }
    }

    // Y-axis label
    ctx.save();
    ctx.translate(x - 5, y + height / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
    ctx.font = '10px Arial';
    ctx.textAlign = 'center';
    ctx.fillText('Efficiency', 0, 0);
    ctx.restore();
}

// Utility Functions
function getOrbitColor(altitude) {
    if (altitude < 2000) return '#00D4FF'; // LEO - Cyan
    if (altitude < 20000) return '#7B2CBF'; // MEO - Purple
    return '#00FF88'; // GEO - Green
}

function getOrbitType(altitude) {
    if (altitude < 2000) return { name: 'LEO', class: 'leo' };
    if (altitude < 20000) return { name: 'MEO', class: 'meo' };
    return { name: 'GEO', class: 'geo' };
}

function getFuelColor(fuel) {
    if (fuel > 40) return '#00FF88';
    if (fuel > 20) return '#FFD93D';
    return '#FF6B6B';
}

function getEfficiencyClass(efficiency) {
    if (efficiency > 0.8) return 'high';
    if (efficiency > 0.5) return 'medium';
    return 'low';
}

function getHeatmapColor(intensity) {
    // Gradient from red (0) to green (1)
    const r = Math.round(255 * (1 - intensity));
    const g = Math.round(255 * intensity);
    return `rgb(${r}, ${g}, 50)`;
}

function formatTime(date) {
    return date.toLocaleTimeString('en-US', {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit'
    });
}

function showError(message) {
    console.error(message);
    // Could add a UI toast notification here
}

// Initialize when DOM is ready
document.addEventListener('DOMContentLoaded', initDashboard);
