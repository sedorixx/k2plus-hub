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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
