import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import asyncpg
import websockets


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    """Recursively merges src into dst (in-place)."""
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v


def safe_float(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        # Treat booleans explicitly so they don't become 1.0/0.0 by accident.
        if isinstance(v, bool):
            return float(1 if v else 0)
        return float(v)
    except (TypeError, ValueError):
        return None


def metric_key(s: str) -> str:
    """Turn an object/key into a stable metric segment."""
    s = s.strip().lower()
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^a-z0-9_]+", "_", s)
    s = re.sub(r"_+", "_", s)
    return s.strip("_")


def flatten_numeric(prefix: str, v: Any, out: list[tuple[str, float]]) -> None:
    """Flatten dicts/lists into (metric_name, float) pairs (numeric leaves only)."""
    if isinstance(v, dict):
        for k, vv in v.items():
            flatten_numeric(f"{prefix}.{metric_key(str(k))}", vv, out)
        return

    if isinstance(v, list):
        # Only flatten short numeric lists to keep cardinality/volume reasonable.
        if len(v) <= 8 and all(isinstance(x, (int, float, bool)) or x is None for x in v):
            for i, x in enumerate(v):
                fv = safe_float(x)
                if fv is None:
                    continue
                out.append((f"{prefix}.{i}", fv))
        return

    fv = safe_float(v)
    if fv is None:
        return
    out.append((prefix, fv))


class Collector:
    def __init__(self) -> None:
        self.printer = os.getenv("PRINTER_NAME", "k2plus")

        self.moonraker_host = os.environ["MOONRAKER_HOST"]
        self.moonraker_port = int(os.getenv("MOONRAKER_PORT", "7125"))
        self.moonraker_ws_scheme = os.getenv("MOONRAKER_WS_SCHEME", "ws")

        self.sample_interval = float(os.getenv("SAMPLE_INTERVAL_SEC", "1"))
        self.snapshot_interval = float(os.getenv("SNAPSHOT_INTERVAL_SEC", "10"))
        self.db_url = os.environ["DATABASE_URL"]

        self.state: Dict[str, Any] = {}
        self.last_print_state: Optional[str] = None
        self.current_job_id: Optional[uuid.UUID] = None

        # Keep this list small to avoid stressing the printer.
        self.subscribe_objects: Dict[str, Any] = {
            "print_stats": None,
            "extruder": None,
            "heater_bed": None,
            "toolhead": None,
            "gcode_move": None,
            "system_stats": None,
            "motion_report": None,
            "fan_feedback": None,

            "temperature_sensor mcu_temp": None,
            "temperature_sensor chamber_temp": None,

            "heater_generic chamber_heater": None,
            "heater_fan hotend_fan": None,
            "heater_fan chamber_fan": None,
            "temperature_fan chamber_fan": None,

            # Useful PWM/IO signals
            "output_pin fan0": None,
            "output_pin fan1": None,
            "output_pin fan2": None,
            "output_pin extruder_fan": None,
            "output_pin LED": None,
            "output_pin power": None,
            "output_pin ptc_power": None,

            "filament_switch_sensor filament_sensor": None,

            "pause_resume": None,
            "idle_timeout": None,
            "virtual_sdcard": None,

            # Creality/CFS related (state capture; may contain useful labels)
            "filament_rack": None,
            "box": None,
        }

    @property
    def ws_url(self) -> str:
        return f"{self.moonraker_ws_scheme}://{self.moonraker_host}:{self.moonraker_port}/websocket"

    async def insert_events(self, pool: asyncpg.Pool, rows: list[tuple]) -> None:
        if not rows:
            return
        q = """
            INSERT INTO events(time, printer, job_id, event_type, payload)
            VALUES($1, $2, $3, $4, $5::jsonb)
        """
        async with pool.acquire() as conn:
            await conn.executemany(q, rows)

    async def insert_metrics(self, pool: asyncpg.Pool, rows: list[tuple]) -> None:
        if not rows:
            return
        q = """
            INSERT INTO metrics(time, printer, job_id, metric, value, tags)
            VALUES($1, $2, $3, $4, $5, $6::jsonb)
        """
        async with pool.acquire() as conn:
            await conn.executemany(q, rows)

    async def ensure_jobs_schema(self, pool: asyncpg.Pool) -> None:
        q1 = """
            CREATE TABLE IF NOT EXISTS jobs (
              job_id      UUID PRIMARY KEY,
              printer     TEXT        NOT NULL,
              start_time  TIMESTAMPTZ NOT NULL,
              end_time    TIMESTAMPTZ NULL,
              status      TEXT        NULL,
              filename    TEXT        NULL,
              metadata    JSONB       NOT NULL DEFAULT '{}'::jsonb
            );
        """
        q2 = """
            CREATE INDEX IF NOT EXISTS jobs_printer_start_idx
            ON jobs (printer, start_time DESC);
        """
        async with pool.acquire() as conn:
            await conn.execute(q1)
            await conn.execute(q2)

    async def insert_job_start(self, pool: asyncpg.Pool, job_id: uuid.UUID, filename: Optional[str]) -> None:
        q = """
            INSERT INTO jobs(job_id, printer, start_time, status, filename, metadata)
            VALUES($1, $2, $3, $4, $5, $6::jsonb)
            ON CONFLICT (job_id) DO NOTHING
        """
        meta = {
            "moonraker_host": self.moonraker_host,
            "moonraker_port": self.moonraker_port,
        }
        async with pool.acquire() as conn:
            await conn.execute(
                q,
                job_id,
                self.printer,
                utcnow(),
                "printing",
                filename,
                json.dumps(meta, separators=(",", ":")),
            )

    async def update_job_end(self, pool: asyncpg.Pool, job_id: uuid.UUID, status: str, payload: dict) -> None:
        q = """
            UPDATE jobs
            SET end_time = $2,
                status = $3,
                filename = COALESCE($4, filename),
                metadata = metadata || $5::jsonb
            WHERE job_id = $1
        """
        async with pool.acquire() as conn:
            await conn.execute(
                q,
                job_id,
                utcnow(),
                status,
                payload.get("filename"),
                json.dumps(payload, separators=(",", ":")),
            )

    def extract_metrics(self) -> list[tuple]:
        """Return metric rows to insert."""
        ts = utcnow()
        job_id = self.current_job_id

        def add(metric: str, value: Any, tags: Optional[dict] = None) -> Optional[tuple]:
            fv = safe_float(value)
            if fv is None:
                return None
            return (
                ts,
                self.printer,
                job_id,
                metric,
                fv,
                json.dumps(tags or {}, separators=(",", ":")),
            )

        def add_flat(obj_name: str) -> None:
            obj = self.state.get(obj_name)
            if not isinstance(obj, dict):
                return
            pairs: list[tuple[str, float]] = []
            flatten_numeric(metric_key(obj_name), obj, pairs)
            for m, v in pairs:
                rows.append(
                    (
                        ts,
                        self.printer,
                        job_id,
                        m,
                        v,
                        "{}",
                    )
                )

        rows: list[tuple] = []

        # Temperatures / heaters
        rows += [r for r in [
            add("extruder.temperature", self.state.get("extruder", {}).get("temperature")),
            add("extruder.target", self.state.get("extruder", {}).get("target")),
            add("extruder.power", self.state.get("extruder", {}).get("power")),
            add("heater_bed.temperature", self.state.get("heater_bed", {}).get("temperature")),
            add("heater_bed.target", self.state.get("heater_bed", {}).get("target")),
            add("heater_bed.power", self.state.get("heater_bed", {}).get("power")),
            add(
                "chamber.temperature",
                self.state.get("temperature_sensor chamber_temp", {}).get("temperature"),
            ),
            add(
                "chamber_heater.temperature",
                self.state.get("heater_generic chamber_heater", {}).get("temperature"),
            ),
            add(
                "chamber_heater.target",
                self.state.get("heater_generic chamber_heater", {}).get("target"),
            ),
            add(
                "chamber_heater.power",
                self.state.get("heater_generic chamber_heater", {}).get("power"),
            ),
        ] if r is not None]

        # Print progress/state-ish numeric metrics
        ps = self.state.get("print_stats", {})
        rows += [r for r in [
            add("print.duration_s", ps.get("print_duration")),
            add("print.total_duration_s", ps.get("total_duration")),
        ] if r is not None]

        # System stats (keys vary by build; collect what exists)
        ss = self.state.get("system_stats", {})
        rows += [r for r in [
            add("system.cpu_temp", ss.get("cpu_temp")),
            add("system.cpu_usage", ss.get("cpu_usage")),
            add("system.memavail", ss.get("memavail")),
        ] if r is not None]

        # Generic numeric extraction for selected objects (keeps collector resilient to firmware changes)
        for obj_name in [
            "print_stats",
            "extruder",
            "heater_bed",
            "virtual_sdcard",
            "pause_resume",
            "system_stats",
            "motion_report",
            "fan_feedback",
            "temperature_sensor mcu_temp",
            "temperature_sensor chamber_temp",
            "heater_generic chamber_heater",
            "heater_fan hotend_fan",
            "heater_fan chamber_fan",
            "temperature_fan chamber_fan",
            "filament_switch_sensor filament_sensor",
            "output_pin fan0",
            "output_pin fan1",
            "output_pin fan2",
            "output_pin extruder_fan",
            "output_pin LED",
            "output_pin power",
            "output_pin ptc_power",
            "toolhead",
            "gcode_move",
            # Creality/CFS
            "filament_rack",
            "box",
        ]:
            add_flat(obj_name)

        return rows

    async def handle_print_state(self, pool: asyncpg.Pool) -> None:
        ps = self.state.get("print_stats", {})
        cur_state = ps.get("state")
        if cur_state == self.last_print_state:
            return

        prev = self.last_print_state
        self.last_print_state = cur_state

        # Start a new job_id when a print begins.
        if cur_state == "printing" and prev != "printing":
            self.current_job_id = uuid.uuid4()
            await self.insert_job_start(pool, self.current_job_id, ps.get("filename"))

        payload = {
            "prev": prev,
            "current": cur_state,
            "filename": ps.get("filename"),
            "message": ps.get("message"),
            "print_duration": ps.get("print_duration"),
            "total_duration": ps.get("total_duration"),
            "filament_used": ps.get("filament_used"),
        }
        await self.insert_events(
            pool,
            [(
                utcnow(),
                self.printer,
                self.current_job_id,
                "print_state_changed",
                json.dumps(payload, separators=(",", ":")),
            )],
        )

        # Update job end metadata for terminal states.
        if cur_state in {"complete", "cancelled", "error"} and self.current_job_id is not None:
            await self.update_job_end(pool, self.current_job_id, cur_state, payload)
            self.current_job_id = None

    async def run_once(self) -> None:
        print(f"[collector] connecting websocket {self.ws_url}")

        pool = await asyncpg.create_pool(self.db_url, min_size=1, max_size=5)
        await self.ensure_jobs_schema(pool)

        async def snapshot_payload() -> dict:
            # Keep snapshots focused: enough for ML/labels, not a full firehose.
            return {
                "print_stats": self.state.get("print_stats"),
                "pause_resume": self.state.get("pause_resume"),
                "virtual_sdcard": self.state.get("virtual_sdcard"),
                "filament_switch_sensor": self.state.get(
                    "filament_switch_sensor filament_sensor"
                ),
                "mcu_temp": self.state.get("temperature_sensor mcu_temp"),
                # CFS/Creality specifics
                "filament_rack": self.state.get("filament_rack"),
                "box": self.state.get("box"),
            }

        async def sampler_loop(stop: asyncio.Event) -> None:
            last_snapshot_t = 0.0
            loop = asyncio.get_running_loop()

            while not stop.is_set():
                try:
                    metrics = self.extract_metrics()
                    await self.insert_metrics(pool, metrics)

                    now_t = loop.time()
                    if self.snapshot_interval > 0 and (now_t - last_snapshot_t) >= self.snapshot_interval:
                        last_snapshot_t = now_t
                        await self.insert_events(
                            pool,
                            [(
                                utcnow(),
                                self.printer,
                                self.current_job_id,
                                "state_snapshot",
                                json.dumps(await snapshot_payload(), separators=(",", ":")),
                            )],
                        )

                except Exception as e:
                    print(f"[collector] sampler error: {e!r}")

                await asyncio.sleep(self.sample_interval)

        stop = asyncio.Event()
        sampler_task: Optional[asyncio.Task] = None

        try:
            async with websockets.connect(
                self.ws_url,
                ping_interval=20,
                ping_timeout=20,
                close_timeout=5,
                max_size=2**23,
            ) as ws:
                # Subscribe to objects
                req_id = 1
                await ws.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "method": "printer.objects.subscribe",
                            "params": {"objects": self.subscribe_objects},
                            "id": req_id,
                        },
                        separators=(",", ":"),
                    )
                )

                sampler_task = asyncio.create_task(sampler_loop(stop))

                async for msg in ws:
                    data = json.loads(msg)

                    # Initial subscribe response includes full status
                    if data.get("id") == req_id and isinstance(data.get("result"), dict):
                        status = data["result"].get("status") or {}
                        if isinstance(status, dict):
                            deep_merge(self.state, status)
                        await self.handle_print_state(pool)
                        continue

                    method = data.get("method")
                    params = data.get("params")

                    if method == "notify_status_update" and isinstance(params, list) and len(params) >= 1:
                        status_update = params[0]
                        if isinstance(status_update, dict):
                            deep_merge(self.state, status_update)
                        await self.handle_print_state(pool)
                    elif method:
                        # Store other notifications as events (low volume).
                        try:
                            await self.insert_events(
                                pool,
                                [(
                                    utcnow(),
                                    self.printer,
                                    self.current_job_id,
                                    method,
                                    json.dumps({"params": params}, separators=(",", ":")),
                                )],
                            )
                        except Exception as e:
                            print(f"[collector] event insert error: {e!r}")

        finally:
            stop.set()
            if sampler_task is not None:
                sampler_task.cancel()
                try:
                    await sampler_task
                except asyncio.CancelledError:
                    pass
            await pool.close()

    async def run_forever(self) -> None:
        backoff = 1
        while True:
            try:
                await self.run_once()
                backoff = 1
            except Exception as e:
                print(f"[collector] connection error: {e!r}; retry in {backoff}s")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)


async def main() -> None:
    c = Collector()
    await c.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
