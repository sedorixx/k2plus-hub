import asyncio
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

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
        
        print(f"[camera] Camera Service initialized")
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

    async def run(self) -> None:
        """Run camera service."""
        print(f"[camera] Starting camera service...")
        
        # Connect to database
        pool = await asyncpg.create_pool(self.db_url, min_size=1, max_size=2)
        
        try:
            await self.snapshot_loop(pool)
        finally:
            await pool.close()


async def main():
    service = CameraService()
    await service.run()


if __name__ == "__main__":
    asyncio.run(main())
