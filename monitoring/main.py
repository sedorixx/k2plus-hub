"""
Main Monitoring Service
Collects data from Klipper, detects anomalies, and stores results
"""
import asyncio
import asyncpg
import os
import json
from datetime import datetime
from typing import Dict, List, Optional
from dotenv import load_dotenv

from klipper_client import KlipperClient, KlipperStatus
from anomaly_detector import MonitoringSystem, AnomalyAlert

load_dotenv()


class MonitoringService:
    """Main monitoring service"""
    
    def __init__(self):
        self.db_pool: Optional[asyncpg.Pool] = None
        self.monitoring_system = MonitoringSystem()
        self.klipper_clients: Dict[str, KlipperClient] = {}
        self.running = False
        
    async def init_db(self):
        """Initialize database connection"""
        self.db_pool = await asyncpg.create_pool(
            host=os.getenv('POSTGRES_HOST', 'db'),
            port=int(os.getenv('POSTGRES_PORT', 5432)),
            user=os.getenv('POSTGRES_USER', 'postgres'),
            password=os.getenv('POSTGRES_PASSWORD', 'postgres'),
            database=os.getenv('POSTGRES_DB', 'k2plus_hub')
        )
        
        # Create alerts table
        async with self.db_pool.acquire() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS anomaly_alerts (
                    id SERIAL PRIMARY KEY,
                    timestamp TIMESTAMPTZ NOT NULL,
                    printer_id TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    value FLOAT NOT NULL,
                    expected_min FLOAT NOT NULL,
                    expected_max FLOAT NOT NULL,
                    confidence FLOAT NOT NULL,
                    acknowledged BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
                
                CREATE INDEX IF NOT EXISTS idx_alerts_timestamp 
                ON anomaly_alerts(timestamp DESC);
                
                CREATE INDEX IF NOT EXISTS idx_alerts_printer 
                ON anomaly_alerts(printer_id, timestamp DESC);
                
                CREATE INDEX IF NOT EXISTS idx_alerts_severity 
                ON anomaly_alerts(severity, timestamp DESC);
                
                -- Enhanced printer status table
                CREATE TABLE IF NOT EXISTS enhanced_printer_status (
                    id SERIAL PRIMARY KEY,
                    printer_id TEXT NOT NULL,
                    timestamp TIMESTAMPTZ NOT NULL,
                    state TEXT NOT NULL,
                    cpu_temp FLOAT,
                    
                    extruder_temp FLOAT NOT NULL,
                    extruder_target FLOAT NOT NULL,
                    bed_temp FLOAT NOT NULL,
                    bed_target FLOAT NOT NULL,
                    
                    filename TEXT,
                    print_duration FLOAT,
                    filament_used FLOAT,
                    progress FLOAT,
                    layer INTEGER,
                    
                    position_x FLOAT,
                    position_y FLOAT,
                    position_z FLOAT,
                    
                    print_speed INTEGER,
                    flow_rate INTEGER,
                    part_fan INTEGER,
                    
                    max_velocity FLOAT,
                    max_accel FLOAT,
                    
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
                
                CREATE INDEX IF NOT EXISTS idx_enhanced_status_printer_time
                ON enhanced_printer_status(printer_id, timestamp DESC);
            ''')
    
    async def close_db(self):
        """Close database connection"""
        if self.db_pool:
            await self.db_pool.close()
    
    async def add_printer(self, printer_id: str, moonraker_url: str, 
                         api_key: Optional[str] = None):
        """Add a printer to monitor"""
        client = KlipperClient(moonraker_url, api_key)
        self.klipper_clients[printer_id] = client
        print(f"Added printer {printer_id} at {moonraker_url}")
    
    async def store_alert(self, alert: AnomalyAlert):
        """Store alert in database"""
        if not self.db_pool:
            print("Warning: Database pool not initialized, skipping alert storage")
            return
        
        async with self.db_pool.acquire() as conn:
            await conn.execute('''
                INSERT INTO anomaly_alerts 
                (timestamp, printer_id, severity, type, message, value, 
                 expected_min, expected_max, confidence)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ''', alert.timestamp, alert.printer_id, alert.severity, 
                alert.type, alert.message, alert.value,
                alert.expected_range[0], alert.expected_range[1], 
                alert.confidence)
    
    async def store_status(self, printer_id: str, status: KlipperStatus):
        """Store enhanced printer status"""
        if not self.db_pool:
            print("Warning: Database pool not initialized, skipping status storage")
            return
        
        async with self.db_pool.acquire() as conn:
            await conn.execute('''
                INSERT INTO enhanced_printer_status
                (printer_id, timestamp, state, cpu_temp,
                 extruder_temp, extruder_target, bed_temp, bed_target,
                 filename, print_duration, filament_used, progress, layer,
                 position_x, position_y, position_z,
                 print_speed, flow_rate, part_fan,
                 max_velocity, max_accel)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13,
                        $14, $15, $16, $17, $18, $19, $20, $21)
            ''', printer_id, status.timestamp, status.state, status.cpu_temp,
                status.extruder_temp, status.extruder_target,
                status.bed_temp, status.bed_target,
                status.filename, status.print_duration, 
                status.filament_used, status.progress, status.layer,
                status.position_x, status.position_y, status.position_z,
                status.print_speed, status.flow_rate, status.part_fan,
                status.max_velocity, status.max_accel)
    
    async def monitor_printer(self, printer_id: str, client: KlipperClient):
        """Monitor single printer"""
        consecutive_errors = 0
        max_errors = 10
        
        while self.running:
            try:
                # Get printer status
                status = await client.get_status()
                consecutive_errors = 0  # Reset bei Erfolg
                
                # Store status
                await self.store_status(printer_id, status)
                
                # Get metadata für estimated_time wenn verfügbar
                estimated_time = status.estimated_time
                if status.filename and estimated_time == 0:
                    try:
                        metadata = await client.get_file_metadata(status.filename)
                        estimated_time = metadata.get('estimated_time', 0)
                    except:
                        pass  # Metadata nicht verfügbar, kein Problem
                
                # Convert to dict for anomaly detection
                printer_data = {
                    'extruder': {
                        'temperature': status.extruder_temp,
                        'target': status.extruder_target
                    },
                    'bed': {
                        'temperature': status.bed_temp,
                        'target': status.bed_target
                    },
                    'print_stats': {
                        'state': status.state,
                        'estimated_time': status.estimated_time,
                        'progress': status.progress,
                        'print_duration': status.print_duration,
                        'filament_used': status.filament_used
                    },
                    'toolhead': {
                        'position': [status.position_x, status.position_y, 
                                   status.position_z, 0]
                    }
                }
                
                # Detect anomalies
                alerts = await self.monitoring_system.process_printer_data(
                    printer_id, printer_data
                )
                
                # Store alerts
                for alert in alerts:
                    await self.store_alert(alert)
                    print(f"🚨 Alert [{alert.severity}]: {alert.message}")
                
                # Wait before next check
                await asyncio.sleep(5)
                
            except Exception as e:
                consecutive_errors += 1
                wait_time = min(10 * (2 ** consecutive_errors), 300)  # Exponential backoff, max 5min
                
                if consecutive_errors >= max_errors:
                    print(f"❌ {printer_id}: Too many errors ({max_errors}), stopping monitoring")
                    break
                
                print(f"⚠️ Error monitoring {printer_id} (#{consecutive_errors}): {e}")
                print(f"   Waiting {wait_time}s before retry...")
                await asyncio.sleep(wait_time)
    
    async def run(self):
        """Run monitoring service"""
        print("🔍 Starting Monitoring Service...")
        
        # Initialize database
        await self.init_db()
        print("✅ Database initialized")
        
        # Add printers from environment
        printers_config = os.getenv('PRINTERS_CONFIG', '').strip()
        if printers_config:
            try:
                printers = json.loads(printers_config)
                for printer in printers:
                    await self.add_printer(
                        printer['id'],
                        printer['moonraker_url'],
                        printer.get('api_key')
                    )
            except json.JSONDecodeError as e:
                print(f"Error parsing PRINTERS_CONFIG: {e}")
        
        # Fallback to single printer config
        if not self.klipper_clients:
            moonraker_url = os.getenv('MOONRAKER_URL', 'http://192.168.1.200:7125')
            printer_id = os.getenv('PRINTER_ID', 'K2Plus_1')
            api_key = os.getenv('MOONRAKER_API_KEY')
            
            await self.add_printer(printer_id, moonraker_url, api_key)
        
        # Start monitoring tasks
        self.running = True
        tasks = []
        
        for printer_id, client in self.klipper_clients.items():
            task = asyncio.create_task(self.monitor_printer(printer_id, client))
            tasks.append(task)
            print(f"📊 Started monitoring {printer_id}")
        
        # Wait for all tasks
        try:
            await asyncio.gather(*tasks)
        except KeyboardInterrupt:
            print("\n🛑 Shutting down...")
            self.running = False
            
            # Close all clients
            for client in self.klipper_clients.values():
                await client.close()
            
            await self.close_db()
            print("✅ Monitoring service stopped")


async def main():
    """Main entry point"""
    service = MonitoringService()
    await service.run()


if __name__ == "__main__":
    asyncio.run(main())
