import os
import subprocess
from datetime import datetime
from pathlib import Path

import psycopg2
from flask import Flask, render_template, jsonify, send_from_directory
from psycopg2.extras import RealDictCursor

app = Flask(__name__)

# Database connection
DB_URL = os.environ.get("DATABASE_URL", "postgresql://k2hub:k2hub@timescaledb:5432/k2hub")
SNAPSHOT_DIR = Path(os.environ.get("SNAPSHOT_DIR", "/snapshots"))


def get_db_connection():
    """Get database connection."""
    return psycopg2.connect(DB_URL)


def get_docker_stats():
    """Get Docker container statistics."""
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            capture_output=True,
            text=True,
            cwd="/app"  # Assuming we mount the project root
        )
        
        if result.returncode == 0 and result.stdout:
            import json
            containers = []
            for line in result.stdout.strip().split('\n'):
                if line:
                    containers.append(json.loads(line))
            return containers
        return []
    except Exception as e:
        print(f"Error getting Docker stats: {e}")
        return []


@app.route("/")
def index():
    """Main dashboard page."""
    return render_template("index.html")


@app.route("/api/status")
def api_status():
    """Get system status."""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get print status
        cur.execute("""
            SELECT 
                payload->>'state' as state,
                time
            FROM events
            WHERE event_type = 'print_state_changed'
            ORDER BY time DESC
            LIMIT 1
        """)
        print_status = cur.fetchone()
        
        # Get current job
        cur.execute("""
            SELECT 
                job_id,
                filename,
                start_time,
                status
            FROM jobs
            WHERE end_time IS NULL
            ORDER BY start_time DESC
            LIMIT 1
        """)
        current_job = cur.fetchone()
        
        # Get latest metrics
        cur.execute("""
            SELECT DISTINCT ON (metric)
                metric,
                value,
                time
            FROM metrics
            WHERE metric IN (
                'extruder.temperature',
                'heater_bed.temperature',
                'print_stats.progress'
            )
            ORDER BY metric, time DESC
        """)
        metrics = {row['metric']: row['value'] for row in cur.fetchall()}
        
        # Get database stats
        cur.execute("""
            SELECT 
                (SELECT COUNT(*) FROM jobs) as total_jobs,
                (SELECT COUNT(*) FROM metrics) as total_metrics,
                (SELECT COUNT(*) FROM events) as total_events
        """)
        db_stats = cur.fetchone()
        
        cur.close()
        conn.close()
        
        return jsonify({
            "print_status": print_status['state'] if print_status else "unknown",
            "current_job": {
                "filename": current_job['filename'] if current_job else None,
                "started": current_job['start_time'].isoformat() if current_job else None
            },
            "temperatures": {
                "extruder": metrics.get('extruder.temperature'),
                "bed": metrics.get('heater_bed.temperature')
            },
            "progress": metrics.get('print_stats.progress'),
            "database": dict(db_stats) if db_stats else {},
            "containers": get_docker_stats()
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/snapshots")
def api_snapshots():
    """Get list of recent snapshots."""
    try:
        snapshots = []
        
        # Get general snapshots
        for snapshot in sorted(SNAPSHOT_DIR.glob("snapshot_*.jpg"), reverse=True)[:20]:
            snapshots.append({
                "filename": snapshot.name,
                "timestamp": datetime.fromtimestamp(snapshot.stat().st_mtime).isoformat(),
                "size": snapshot.stat().st_size,
                "url": f"/snapshots/{snapshot.name}"
            })
        
        return jsonify(snapshots)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/snapshots/<path:filename>")
def serve_snapshot(filename):
    """Serve snapshot image."""
    return send_from_directory(SNAPSHOT_DIR, filename)


@app.route("/api/jobs")
def api_jobs():
    """Get recent print jobs."""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute("""
            SELECT 
                job_id,
                filename,
                start_time,
                end_time,
                status,
                EXTRACT(EPOCH FROM (COALESCE(end_time, NOW()) - start_time)) as duration
            FROM jobs
            ORDER BY start_time DESC
            LIMIT 50
        """)
        
        jobs = []
        for row in cur.fetchall():
            job = dict(row)
            job['start_time'] = job['start_time'].isoformat() if job['start_time'] else None
            job['end_time'] = job['end_time'].isoformat() if job['end_time'] else None
            jobs.append(job)
        
        cur.close()
        conn.close()
        
        return jsonify(jobs)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
