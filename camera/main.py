import asyncio
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Set

import aiohttp
import asyncpg


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CameraService:
    def __init__(self) -> None:
        self.printer_name = os.getenv("PRINTER_NAME", "k2plus")
        self.camera_host = os.getenv("CAMERA_HOST", os.environ["MOONRAKER_HOST"])
        self.camera_port = int(os.getenv("CAMERA_PORT", "8000"))
        
        # Snapshot settings
        self.snapshot_interval = int(os.getenv("CAMERA_SNAPSHOT_INTERVAL", "30"))  # seconds
        self.snapshot_dir = Path(os.getenv("SNAPSHOT_DIR", "/snapshots"))
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        
        # Timelapse settings
        self.timelapse_enabled = os.getenv("TIMELAPSE_ENABLED", "true").lower() == "true"
        self.timelapse_dir = self.snapshot_dir / "timelapse"
        self.timelapse_dir.mkdir(parents=True, exist_ok=True)
        
        self.db_url = os.environ["DATABASE_URL"]
        self.current_job_id: Optional[str] = None
        self.is_printing = False
        self.processed_jobs: Set[str] = set()  # Track jobs we've already generated timelapses for
        
        print(f"[camera] Camera Service initialized")
        print(f"[camera] Printer: {self.printer_name}")
        print(f"[camera] Camera: http://{self.camera_host}:{self.camera_port}")
        print(f"[camera] Snapshot interval: {self.snapshot_interval}s")
        print(f"[camera] Snapshot dir: {self.snapshot_dir}")
        print(f"[camera] Timelapse enabled: {self.timelapse_enabled}")

    async def get_snapshot_url(self) -> str:
        """Get snapshot URL for K2 Plus camera."""
        # K2 Plus uses mjpeg stream, we can grab a snapshot
        return f"http://{self.camera_host}:{self.camera_port}/snapshot"

    async def capture_snapshot(self, session: aiohttp.ClientSession) -> Optional[bytes]:
        """Capture a single snapshot from camera."""
        try:
            url = await self.get_snapshot_url()
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    return await resp.read()
                else:
                    print(f"[camera] Failed to capture snapshot: HTTP {resp.status}")
                    return None
        except asyncio.TimeoutError:
            print(f"[camera] Timeout capturing snapshot")
            return None
        except Exception as e:
            print(f"[camera] Error capturing snapshot: {e}")
            return None

    async def save_snapshot(self, image_data: bytes, job_id: Optional[str] = None) -> Path:
        """Save snapshot to disk."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        if job_id and self.timelapse_enabled:
            # Save to job-specific timelapse folder
            job_dir = self.timelapse_dir / str(job_id)
            job_dir.mkdir(parents=True, exist_ok=True)
            filename = job_dir / f"{timestamp}.jpg"
        else:
            # Save to general snapshots
            filename = self.snapshot_dir / f"snapshot_{timestamp}.jpg"
        
        filename.write_bytes(image_data)
        return filename

    async def generate_timelapse_for_job(self, pool: asyncpg.Pool, job_id: str) -> bool:
        """Generate timelapse video from snapshots for a completed job."""
        job_dir = self.timelapse_dir / job_id
        
        if not job_dir.exists():
            print(f"[camera] No snapshots found for job {job_id}")
            return False
        
        # Count frames
        frames = sorted(job_dir.glob("*.jpg"))
        frame_count = len(frames)
        
        if frame_count < 10:
            print(f"[camera] Not enough frames ({frame_count}) for timelapse {job_id}")
            return False
        
        video_path = job_dir / "timelapse.mp4"
        
        # Check if already exists
        if video_path.exists():
            print(f"[camera] Timelapse already exists for job {job_id}")
            return True
        
        print(f"[camera] Generating timelapse for job {job_id} ({frame_count} frames)...")
        
        # Insert initial record
        video_id = uuid.uuid4()
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO timelapse_videos 
                    (video_id, job_id, printer, filename, frame_count, status)
                    VALUES ($1, $2, $3, $4, $5, 'generating')
                    """,
                    video_id,
                    uuid.UUID(job_id),
                    self.printer_name,
                    str(video_path.relative_to(self.snapshot_dir)),
                    frame_count,
                )
        except Exception as e:
            print(f"[camera] Error inserting timelapse record: {e}")
            return False
        
        # Generate timelapse using ffmpeg
        try:
            # Use ffmpeg to create video from images
            # -framerate 30: 30 fps output
            # -pattern_type glob: use glob pattern for input files
            # -i '*.jpg': input pattern
            # -c:v libx264: H.264 codec
            # -pix_fmt yuv420p: Pixel format for compatibility
            # -movflags +faststart: Optimize for streaming
            result = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-y",  # Overwrite output file
                "-framerate", "30",
                "-pattern_type", "glob",
                "-i", str(job_dir / "*.jpg"),
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "23",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(video_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            
            stdout, stderr = await result.communicate()
            
            if result.returncode != 0:
                error_msg = stderr.decode() if stderr else "Unknown error"
                print(f"[camera] ffmpeg error: {error_msg}")
                
                # Update status to failed
                async with pool.acquire() as conn:
                    await conn.execute(
                        """
                        UPDATE timelapse_videos 
                        SET status = 'failed', error_message = $2
                        WHERE video_id = $1
                        """,
                        video_id,
                        error_msg[:500],  # Limit error message length
                    )
                return False
            
            # Get video info
            file_size = video_path.stat().st_size
            
            # Get duration using ffprobe
            duration = None
            try:
                probe_result = await asyncio.create_subprocess_exec(
                    "ffprobe",
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(video_path),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await probe_result.communicate()
                if probe_result.returncode == 0:
                    duration = float(stdout.decode().strip())
            except Exception as e:
                print(f"[camera] Could not determine video duration: {e}")
            
            # Update record with success
            async with pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE timelapse_videos 
                    SET status = 'completed',
                        duration_sec = $2,
                        file_size_bytes = $3
                    WHERE video_id = $1
                    """,
                    video_id,
                    duration,
                    file_size,
                )
            
            print(f"[camera] ✅ Timelapse generated: {video_path.name} ({file_size / 1024 / 1024:.1f} MB)")
            return True
            
        except Exception as e:
            print(f"[camera] Error generating timelapse: {e}")
            
            # Update status to failed
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        """
                        UPDATE timelapse_videos 
                        SET status = 'failed', error_message = $2
                        WHERE video_id = $1
                        """,
                        video_id,
                        str(e)[:500],
                    )
            except Exception:
                pass
            
            return False
    
    async def cleanup_old_snapshots(self, keep_days: int = 7) -> None:
        """Remove snapshots older than keep_days."""
        cutoff = time.time() - (keep_days * 86400)
        
        for snapshot in self.snapshot_dir.glob("snapshot_*.jpg"):
            if snapshot.stat().st_mtime < cutoff:
                snapshot.unlink()
                print(f"[camera] Deleted old snapshot: {snapshot.name}")

    async def check_print_status(self, pool: asyncpg.Pool) -> None:
        """Check current print status from database."""
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT job_id
                    FROM jobs
                    WHERE end_time IS NULL
                    ORDER BY start_time DESC
                    LIMIT 1
                """)
                
                if row:
                    self.current_job_id = str(row["job_id"])
                    self.is_printing = True
                else:
                    self.current_job_id = None
                    self.is_printing = False
        except Exception as e:
            print(f"[camera] Error checking print status: {e}")

    async def snapshot_loop(self, pool: asyncpg.Pool) -> None:
        """Main snapshot loop."""
        async with aiohttp.ClientSession() as session:
            while True:
                try:
                    # Check if we're printing
                    await self.check_print_status(pool)
                    
                    # Capture snapshot
                    image_data = await self.capture_snapshot(session)
                    
                    if image_data:
                        # Save snapshot
                        filepath = await self.save_snapshot(
                            image_data,
                            job_id=self.current_job_id if self.is_printing else None
                        )
                        
                        status = "printing" if self.is_printing else "idle"
                        print(f"[camera] Snapshot saved: {filepath.name} (status: {status})")
                    
                    # Cleanup old snapshots every hour
                    if int(time.time()) % 3600 < self.snapshot_interval:
                        await self.cleanup_old_snapshots()
                    
                except Exception as e:
                    print(f"[camera] Error in snapshot loop: {e}")
                
                await asyncio.sleep(self.snapshot_interval)
    
    async def job_monitor_loop(self, pool: asyncpg.Pool) -> None:
        """Monitor for completed jobs and generate timelapses."""
        check_interval = 30  # Check every 30 seconds
        
        while True:
            try:
                if not self.timelapse_enabled:
                    await asyncio.sleep(check_interval)
                    continue
                
                # Find completed jobs that need timelapses
                async with pool.acquire() as conn:
                    rows = await conn.fetch(
                        """
                        SELECT DISTINCT j.job_id::text
                        FROM jobs j
                        WHERE j.printer = $1
                          AND j.end_time IS NOT NULL
                          AND j.status IN ('complete', 'cancelled', 'error')
                          AND NOT EXISTS (
                              SELECT 1 FROM timelapse_videos tv
                              WHERE tv.job_id = j.job_id
                              AND tv.status IN ('completed', 'generating')
                          )
                        ORDER BY j.end_time DESC
                        LIMIT 10
                        """,
                        self.printer_name,
                    )
                
                for row in rows:
                    job_id = row["job_id"]
                    
                    # Skip if we've already processed this job (in case of transient failures)
                    if job_id in self.processed_jobs:
                        continue
                    
                    print(f"[camera] Found completed job {job_id}, generating timelapse...")
                    success = await self.generate_timelapse_for_job(pool, job_id)
                    
                    # Mark as processed regardless of success to avoid infinite retries
                    self.processed_jobs.add(job_id)
                    
                    # Limit size of processed set
                    if len(self.processed_jobs) > 1000:
                        self.processed_jobs = set(list(self.processed_jobs)[-500:])
                
            except Exception as e:
                print(f"[camera] Error in job monitor loop: {e}")
            
            await asyncio.sleep(check_interval)

    async def run(self) -> None:
        """Run camera service."""
        print(f"[camera] Starting camera service...")
        
        # Connect to database
        pool = await asyncpg.create_pool(self.db_url, min_size=1, max_size=3)
        
        try:
            # Run both loops concurrently
            await asyncio.gather(
                self.snapshot_loop(pool),
                self.job_monitor_loop(pool),
            )
        finally:
            await pool.close()


async def main():
    service = CameraService()
    await service.run()


if __name__ == "__main__":
    asyncio.run(main())
