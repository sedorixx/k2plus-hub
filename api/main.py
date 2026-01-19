import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import UUID

import asyncpg
from fastapi import FastAPI, HTTPException, Query, Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# Database connection
DB_URL = os.environ.get("DATABASE_URL", "postgresql://k2hub:k2hub@timescaledb:5432/k2hub")
SNAPSHOT_DIR = Path(os.environ.get("SNAPSHOT_DIR", "/snapshots"))

app = FastAPI(
    title="K2 Plus Hub API",
    description="REST API for K2 Plus Hub multi-printer monitoring system",
    version="1.0.0",
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Database connection pool
async def get_db_pool():
    """Get database connection pool."""
    if not hasattr(app.state, "db_pool"):
        app.state.db_pool = await asyncpg.create_pool(DB_URL, min_size=2, max_size=10)
    return app.state.db_pool


@app.on_event("startup")
async def startup():
    """Initialize database pool on startup."""
    await get_db_pool()


@app.on_event("shutdown")
async def shutdown():
    """Close database pool on shutdown."""
    if hasattr(app.state, "db_pool"):
        await app.state.db_pool.close()


# Pydantic models
class Printer(BaseModel):
    printer_name: str
    moonraker_host: str
    moonraker_port: int
    camera_host: Optional[str]
    camera_port: Optional[int]
    enabled: bool
    created_at: datetime
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Job(BaseModel):
    job_id: UUID
    printer: str
    start_time: datetime
    end_time: Optional[datetime]
    status: Optional[str]
    filename: Optional[str]
    duration_seconds: Optional[float]
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Metric(BaseModel):
    time: datetime
    printer: str
    job_id: Optional[UUID]
    metric: str
    value: Optional[float]
    tags: Dict[str, Any] = Field(default_factory=dict)


class PrinterStatus(BaseModel):
    printer: str
    current_state: Optional[str]
    current_job: Optional[Job]
    temperatures: Dict[str, Optional[float]]
    progress: Optional[float]
    last_update: Optional[datetime]


class Snapshot(BaseModel):
    filename: str
    printer: str
    job_id: Optional[str]
    timestamp: datetime
    size_bytes: int
    url: str


class TimelapseVideo(BaseModel):
    video_id: UUID
    job_id: UUID
    printer: str
    created_at: datetime
    filename: str
    duration_sec: Optional[float]
    frame_count: Optional[int]
    file_size_bytes: Optional[int]
    status: str
    error_message: Optional[str]
    url: Optional[str]


# API Endpoints

@app.get("/")
async def root():
    """API root endpoint."""
    return {
        "name": "K2 Plus Hub API",
        "version": "1.0.0",
        "endpoints": {
            "printers": "/api/v1/printers",
            "docs": "/docs",
            "health": "/health",
        }
    }


@app.get("/health")
async def health():
    """Health check endpoint."""
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return {"status": "healthy", "database": "connected"}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database error: {str(e)}")


@app.get("/api/v1/printers", response_model=List[Printer])
async def list_printers():
    """List all registered printers."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT printer_name, moonraker_host, moonraker_port, 
                   camera_host, camera_port, enabled, created_at, metadata
            FROM printers
            ORDER BY created_at DESC
            """
        )
    return [dict(row) for row in rows]


@app.get("/api/v1/printers/{printer}/status", response_model=PrinterStatus)
async def get_printer_status(printer: str = PathParam(..., description="Printer name")):
    """Get current status of a printer."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        # Check if printer exists
        printer_exists = await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM printers WHERE printer_name = $1)",
            printer
        )
        if not printer_exists:
            raise HTTPException(status_code=404, detail=f"Printer '{printer}' not found")
        
        # Get current job
        current_job = await conn.fetchrow(
            """
            SELECT job_id, printer, start_time, end_time, status, filename,
                   EXTRACT(EPOCH FROM (COALESCE(end_time, NOW()) - start_time)) as duration_seconds,
                   metadata
            FROM jobs
            WHERE printer = $1 AND end_time IS NULL
            ORDER BY start_time DESC
            LIMIT 1
            """,
            printer
        )
        
        # Get latest metrics
        metrics = await conn.fetch(
            """
            SELECT DISTINCT ON (metric) metric, value, time
            FROM metrics
            WHERE printer = $1
              AND metric IN (
                'extruder.temperature', 'heater_bed.temperature',
                'chamber.temperature', 'print_stats.progress'
              )
            ORDER BY metric, time DESC
            """
        ,
            printer
        )
        
        # Get last state change
        last_event = await conn.fetchrow(
            """
            SELECT payload->>'current' as state, time
            FROM events
            WHERE printer = $1 AND event_type = 'print_state_changed'
            ORDER BY time DESC
            LIMIT 1
            """,
            printer
        )
        
        temps = {}
        progress = None
        for row in metrics:
            if row["metric"] == "extruder.temperature":
                temps["extruder"] = row["value"]
            elif row["metric"] == "heater_bed.temperature":
                temps["bed"] = row["value"]
            elif row["metric"] == "chamber.temperature":
                temps["chamber"] = row["value"]
            elif row["metric"] == "print_stats.progress":
                progress = row["value"]
        
        return PrinterStatus(
            printer=printer,
            current_state=last_event["state"] if last_event else None,
            current_job=Job(**dict(current_job)) if current_job else None,
            temperatures=temps,
            progress=progress,
            last_update=last_event["time"] if last_event else None,
        )


@app.get("/api/v1/printers/{printer}/jobs", response_model=List[Job])
async def list_printer_jobs(
    printer: str = PathParam(..., description="Printer name"),
    limit: int = Query(50, ge=1, le=500, description="Maximum number of jobs to return"),
    status: Optional[str] = Query(None, description="Filter by status (complete, cancelled, error)"),
):
    """List print jobs for a printer."""
    pool = await get_db_pool()
    
    query = """
        SELECT job_id, printer, start_time, end_time, status, filename,
               EXTRACT(EPOCH FROM (COALESCE(end_time, NOW()) - start_time)) as duration_seconds,
               metadata
        FROM jobs
        WHERE printer = $1
    """
    params = [printer]
    
    if status:
        query += " AND status = $2"
        params.append(status)
    
    query += " ORDER BY start_time DESC LIMIT $" + str(len(params) + 1)
    params.append(limit)
    
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
    
    return [Job(**dict(row)) for row in rows]


@app.get("/api/v1/printers/{printer}/jobs/{job_id}", response_model=Job)
async def get_job(
    printer: str = PathParam(..., description="Printer name"),
    job_id: UUID = PathParam(..., description="Job ID"),
):
    """Get details of a specific job."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT job_id, printer, start_time, end_time, status, filename,
                   EXTRACT(EPOCH FROM (COALESCE(end_time, NOW()) - start_time)) as duration_seconds,
                   metadata
            FROM jobs
            WHERE printer = $1 AND job_id = $2
            """,
            printer,
            job_id,
        )
    
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return Job(**dict(row))


@app.get("/api/v1/printers/{printer}/metrics")
async def get_printer_metrics(
    printer: str = PathParam(..., description="Printer name"),
    metric: Optional[str] = Query(None, description="Filter by metric name"),
    job_id: Optional[UUID] = Query(None, description="Filter by job ID"),
    limit: int = Query(100, ge=1, le=10000, description="Maximum number of metrics"),
):
    """Get metrics for a printer."""
    pool = await get_db_pool()
    
    query = "SELECT time, printer, job_id, metric, value, tags FROM metrics WHERE printer = $1"
    params = [printer]
    
    if metric:
        query += " AND metric = $" + str(len(params) + 1)
        params.append(metric)
    
    if job_id:
        query += " AND job_id = $" + str(len(params) + 1)
        params.append(job_id)
    
    query += " ORDER BY time DESC LIMIT $" + str(len(params) + 1)
    params.append(limit)
    
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
    
    return [dict(row) for row in rows]


@app.get("/api/v1/printers/{printer}/snapshots", response_model=List[Snapshot])
async def list_snapshots(
    printer: str = PathParam(..., description="Printer name"),
    job_id: Optional[UUID] = Query(None, description="Filter by job ID"),
    limit: int = Query(50, ge=1, le=500),
):
    """List snapshots for a printer."""
    snapshots = []
    
    if job_id:
        # Get job-specific timelapse snapshots
        job_dir = SNAPSHOT_DIR / "timelapse" / str(job_id)
        if job_dir.exists():
            for snapshot in sorted(job_dir.glob("*.jpg"), reverse=True)[:limit]:
                snapshots.append(Snapshot(
                    filename=snapshot.name,
                    printer=printer,
                    job_id=str(job_id),
                    timestamp=datetime.fromtimestamp(snapshot.stat().st_mtime),
                    size_bytes=snapshot.stat().st_size,
                    url=f"/api/v1/snapshots/{printer}/{job_id}/{snapshot.name}",
                ))
    else:
        # Get general snapshots
        for snapshot in sorted(SNAPSHOT_DIR.glob("snapshot_*.jpg"), reverse=True)[:limit]:
            snapshots.append(Snapshot(
                filename=snapshot.name,
                printer=printer,
                job_id=None,
                timestamp=datetime.fromtimestamp(snapshot.stat().st_mtime),
                size_bytes=snapshot.stat().st_size,
                url=f"/api/v1/snapshots/{printer}/{snapshot.name}",
            ))
    
    return snapshots


@app.get("/api/v1/snapshots/{printer}/{filename}")
async def get_snapshot(
    printer: str = PathParam(..., description="Printer name"),
    filename: str = PathParam(..., description="Snapshot filename"),
):
    """Download a snapshot image."""
    snapshot_path = SNAPSHOT_DIR / filename
    
    if not snapshot_path.exists() or not snapshot_path.is_file():
        raise HTTPException(status_code=404, detail="Snapshot not found")
    
    return FileResponse(snapshot_path, media_type="image/jpeg")


@app.get("/api/v1/snapshots/{printer}/{job_id}/{filename}")
async def get_job_snapshot(
    printer: str = PathParam(..., description="Printer name"),
    job_id: UUID = PathParam(..., description="Job ID"),
    filename: str = PathParam(..., description="Snapshot filename"),
):
    """Download a job-specific snapshot image."""
    snapshot_path = SNAPSHOT_DIR / "timelapse" / str(job_id) / filename
    
    if not snapshot_path.exists() or not snapshot_path.is_file():
        raise HTTPException(status_code=404, detail="Snapshot not found")
    
    return FileResponse(snapshot_path, media_type="image/jpeg")


@app.get("/api/v1/printers/{printer}/timelapses", response_model=List[TimelapseVideo])
async def list_timelapses(
    printer: str = PathParam(..., description="Printer name"),
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=500),
):
    """List timelapse videos for a printer."""
    pool = await get_db_pool()
    
    query = """
        SELECT video_id, job_id, printer, created_at, filename,
               duration_sec, frame_count, file_size_bytes, status, error_message
        FROM timelapse_videos
        WHERE printer = $1
    """
    params = [printer]
    
    if status:
        query += " AND status = $2"
        params.append(status)
    
    query += " ORDER BY created_at DESC LIMIT $" + str(len(params) + 1)
    params.append(limit)
    
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
    
    videos = []
    for row in rows:
        video_data = dict(row)
        if video_data["status"] == "completed":
            video_data["url"] = f"/api/v1/timelapses/{printer}/{video_data['job_id']}"
        else:
            video_data["url"] = None
        videos.append(TimelapseVideo(**video_data))
    
    return videos


@app.get("/api/v1/timelapses/{printer}/{job_id}")
async def get_timelapse(
    printer: str = PathParam(..., description="Printer name"),
    job_id: UUID = PathParam(..., description="Job ID"),
):
    """Download a timelapse video."""
    video_path = SNAPSHOT_DIR / "timelapse" / str(job_id) / "timelapse.mp4"
    
    if not video_path.exists() or not video_path.is_file():
        raise HTTPException(status_code=404, detail="Timelapse video not found")
    
    return FileResponse(video_path, media_type="video/mp4")


@app.post("/api/v1/printers/{printer}/timelapse/{job_id}", status_code=202)
async def trigger_timelapse_generation(
    printer: str = PathParam(..., description="Printer name"),
    job_id: UUID = PathParam(..., description="Job ID"),
):
    """Manually trigger timelapse generation for a job."""
    pool = await get_db_pool()
    
    # Check if job exists
    async with pool.acquire() as conn:
        job = await conn.fetchrow(
            "SELECT job_id, status FROM jobs WHERE printer = $1 AND job_id = $2",
            printer,
            job_id,
        )
    
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    
    # Check if timelapse already exists
    async with pool.acquire() as conn:
        existing = await conn.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM timelapse_videos 
                WHERE job_id = $1 AND status IN ('completed', 'generating')
            )
            """,
            job_id,
        )
    
    if existing:
        raise HTTPException(status_code=409, detail="Timelapse already exists or is being generated")
    
    # Note: In production, this would trigger an async task
    # For now, we return accepted and let the camera service pick it up
    return {
        "message": "Timelapse generation queued",
        "job_id": str(job_id),
        "status": "queued"
    }


# ============================================================================
# ANOMALY ALERTS ENDPOINTS
# ============================================================================

class AlertResponse(BaseModel):
    """Alert response model"""
    id: int
    timestamp: datetime
    printer_id: str
    severity: str
    type: str
    message: str
    value: float
    expected_min: float
    expected_max: float
    confidence: float
    acknowledged: bool


@app.get("/alerts", response_model=List[AlertResponse], tags=["Monitoring"])
async def get_alerts(
    printer_id: Optional[str] = Query(None, description="Filter by printer ID"),
    severity: Optional[str] = Query(None, description="Filter by severity (low, medium, high, critical)"),
    alert_type: Optional[str] = Query(None, description="Filter by type (temperature, timing, detection, vibration)"),
    hours: int = Query(24, description="Hours to look back", ge=1, le=168),
    acknowledged: Optional[bool] = Query(None, description="Filter by acknowledgment status"),
    limit: int = Query(100, description="Maximum results", ge=1, le=1000)
):
    """Get anomaly alerts"""
    pool = await get_db_pool()
    
    query = """
        SELECT id, timestamp, printer_id, severity, type, message,
               value, expected_min, expected_max, confidence, acknowledged
        FROM anomaly_alerts
        WHERE timestamp > NOW() - INTERVAL '%s hours'
    """ % hours
    
    params = []
    param_count = 1
    
    if printer_id:
        query += f" AND printer_id = ${param_count}"
        params.append(printer_id)
        param_count += 1
    
    if severity:
        query += f" AND severity = ${param_count}"
        params.append(severity)
        param_count += 1
    
    if alert_type:
        query += f" AND type = ${param_count}"
        params.append(alert_type)
        param_count += 1
    
    if acknowledged is not None:
        query += f" AND acknowledged = ${param_count}"
        params.append(acknowledged)
        param_count += 1
    
    query += f" ORDER BY timestamp DESC LIMIT ${param_count}"
    params.append(limit)
    
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
        return [dict(row) for row in rows]


@app.get("/alerts/summary", tags=["Monitoring"])
async def get_alerts_summary(
    printer_id: Optional[str] = Query(None, description="Filter by printer ID"),
    hours: int = Query(24, description="Hours to look back", ge=1, le=168)
):
    """Get summary of alerts"""
    pool = await get_db_pool()
    
    query = """
        SELECT 
            COUNT(*) as total,
            COUNT(*) FILTER (WHERE severity = 'critical') as critical,
            COUNT(*) FILTER (WHERE severity = 'high') as high,
            COUNT(*) FILTER (WHERE severity = 'medium') as medium,
            COUNT(*) FILTER (WHERE severity = 'low') as low,
            COUNT(*) FILTER (WHERE type = 'temperature') as temperature,
            COUNT(*) FILTER (WHERE type = 'timing') as timing,
            COUNT(*) FILTER (WHERE type = 'detection') as detection,
            COUNT(*) FILTER (WHERE type = 'vibration') as vibration,
            COUNT(*) FILTER (WHERE acknowledged = false) as unacknowledged
        FROM anomaly_alerts
        WHERE timestamp > NOW() - INTERVAL '%s hours'
    """ % hours
    
    if printer_id:
        query += " AND printer_id = $1"
        
    async with pool.acquire() as conn:
        if printer_id:
            row = await conn.fetchrow(query, printer_id)
        else:
            row = await conn.fetchrow(query)
        
        return dict(row)


@app.post("/alerts/{alert_id}/acknowledge", tags=["Monitoring"])
async def acknowledge_alert(alert_id: int):
    """Acknowledge an alert"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE anomaly_alerts SET acknowledged = true WHERE id = $1",
            alert_id
        )
        
        if result == "UPDATE 0":
            raise HTTPException(status_code=404, detail="Alert not found")
        
        return {"message": "Alert acknowledged", "alert_id": alert_id}


@app.delete("/alerts/{alert_id}", tags=["Monitoring"])
async def delete_alert(alert_id: int):
    """Delete an alert"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM anomaly_alerts WHERE id = $1",
            alert_id
        )
        
        if result == "DELETE 0":
            raise HTTPException(status_code=404, detail="Alert not found")
        
        return {"message": "Alert deleted", "alert_id": alert_id}


# ============================================================================
# ENHANCED PRINTER STATUS ENDPOINTS
# ============================================================================

@app.get("/printers/{printer_id}/status/enhanced", tags=["Printers"])
async def get_enhanced_printer_status(
    printer_id: str = PathParam(..., description="Printer ID")
):
    """Get enhanced printer status with all details"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT *
            FROM enhanced_printer_status
            WHERE printer_id = $1
            ORDER BY timestamp DESC
            LIMIT 1
        """, printer_id)
        
        if not row:
            raise HTTPException(status_code=404, detail="Printer not found")
        
        return dict(row)


@app.get("/printers/{printer_id}/status/history", tags=["Printers"])
async def get_printer_status_history(
    printer_id: str = PathParam(..., description="Printer ID"),
    hours: int = Query(24, description="Hours to look back", ge=1, le=168),
    interval: str = Query("5m", description="Aggregation interval (1m, 5m, 15m, 1h)")
):
    """Get historical printer status"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT 
                time_bucket($2::interval, timestamp) AS bucket,
                AVG(extruder_temp) as avg_extruder_temp,
                AVG(extruder_target) as avg_extruder_target,
                AVG(bed_temp) as avg_bed_temp,
                AVG(bed_target) as avg_bed_target,
                AVG(position_z) as avg_z_height,
                AVG(print_speed) as avg_speed,
                AVG(flow_rate) as avg_flow,
                MAX(cpu_temp) as max_cpu_temp
            FROM enhanced_printer_status
            WHERE printer_id = $1
              AND timestamp > NOW() - INTERVAL '%s hours'
            GROUP BY bucket
            ORDER BY bucket DESC
        """ % hours, printer_id, interval)
        
        return [dict(row) for row in rows]


# Statistics endpoints
@app.get("/statistics/printer/{printer_id}", tags=["Statistics"])
async def get_printer_statistics(
    printer_id: str = PathParam(..., description="Printer ID"),
    days: int = Query(30, description="Days to analyze", ge=1, le=365)
):
    """Get comprehensive statistics for a printer"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        # Print counts by status
        stats = await conn.fetchrow("""
            SELECT 
                COUNT(*) as total_prints,
                COUNT(CASE WHEN status = 'completed' THEN 1 END) as successful,
                COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed,
                COUNT(CASE WHEN status = 'cancelled' THEN 1 END) as cancelled,
                SUM(EXTRACT(EPOCH FROM (end_time - start_time))/3600) as total_hours,
                AVG(EXTRACT(EPOCH FROM (end_time - start_time))/3600) as avg_hours
            FROM jobs
            WHERE printer = $1
              AND start_time >= NOW() - INTERVAL '%s days'
              AND end_time IS NOT NULL
        """ % days, printer_id)
        
        # Most printed file
        most_printed = await conn.fetchrow("""
            SELECT filename, COUNT(*) as count
            FROM jobs
            WHERE printer = $1
              AND start_time >= NOW() - INTERVAL '%s days'
              AND filename IS NOT NULL
            GROUP BY filename
            ORDER BY count DESC
            LIMIT 1
        """ % days, printer_id)
        
        result = dict(stats)
        result['success_rate'] = (stats['successful'] / stats['total_prints'] * 100) if stats['total_prints'] > 0 else 0
        result['most_printed_file'] = most_printed['filename'] if most_printed else None
        result['most_printed_count'] = most_printed['count'] if most_printed else 0
        
        return result


@app.get("/statistics/global", tags=["Statistics"])
async def get_global_statistics(
    days: int = Query(30, description="Days to analyze", ge=1, le=365)
):
    """Get global statistics across all printers"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        # Global stats
        global_stats = await conn.fetchrow("""
            SELECT 
                COUNT(*) as total_prints,
                COUNT(CASE WHEN status = 'completed' THEN 1 END) as successful,
                COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed,
                SUM(EXTRACT(EPOCH FROM (end_time - start_time))/3600) as total_hours
            FROM jobs
            WHERE start_time >= NOW() - INTERVAL '%s days'
              AND end_time IS NOT NULL
        """ % days)
        
        # Per-printer breakdown
        printer_stats = await conn.fetch("""
            SELECT 
                printer,
                COUNT(*) as prints,
                COUNT(CASE WHEN status = 'completed' THEN 1 END) as successful
            FROM jobs
            WHERE start_time >= NOW() - INTERVAL '%s days'
              AND end_time IS NOT NULL
            GROUP BY printer
            ORDER BY prints DESC
        """ % days)
        
        result = dict(global_stats)
        result['success_rate'] = (global_stats['successful'] / global_stats['total_prints'] * 100) if global_stats['total_prints'] > 0 else 0
        result['printers'] = [
            {
                'printer': r['printer'],
                'prints': r['prints'],
                'successful': r['successful'],
                'success_rate': (r['successful'] / r['prints'] * 100) if r['prints'] > 0 else 0
            }
            for r in printer_stats
        ]
        
        return result


@app.get("/statistics/failures", tags=["Statistics"])
async def get_failure_analysis(
    days: int = Query(30, description="Days to analyze", ge=1, le=365)
):
    """Analyze print failures"""
    pool = await get_db_pool()
    
    async with pool.acquire() as conn:
        # Failures by type
        failure_types = await conn.fetch("""
            SELECT 
                type,
                severity,
                COUNT(*) as count
            FROM anomaly_alerts
            WHERE timestamp >= NOW() - INTERVAL '%s days'
              AND severity IN ('high', 'critical')
            GROUP BY type, severity
            ORDER BY count DESC
        """ % days)
        
        # Failures by printer
        failures_by_printer = await conn.fetch("""
            SELECT 
                printer_id,
                COUNT(*) as failure_count
            FROM anomaly_alerts
            WHERE timestamp >= NOW() - INTERVAL '%s days'
              AND severity IN ('high', 'critical')
            GROUP BY printer_id
            ORDER BY failure_count DESC
        """ % days)
        
        return {
            'total_failures': sum(r['count'] for r in failure_types),
            'failure_types': [dict(r) for r in failure_types],
            'by_printer': [dict(r) for r in failures_by_printer]
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

