"""
Print Statistics and Analytics Service
Tracks and analyzes print history, success rates, material usage
"""
import asyncpg
from typing import Dict, List, Optional
from datetime import datetime, timedelta
from dataclasses import dataclass


@dataclass
class PrintStatistics:
    """Print statistics for a printer or time period"""
    total_prints: int
    successful_prints: int
    failed_prints: int
    cancelled_prints: int
    total_print_time_hours: float
    total_filament_meters: float
    average_print_time_hours: float
    success_rate: float
    most_printed_file: Optional[str]
    total_failures: int
    common_failure_reasons: List[Dict]


class StatisticsService:
    """Service for tracking and analyzing print statistics"""
    
    def __init__(self, db_pool: asyncpg.Pool):
        self.db_pool = db_pool
    
    async def get_printer_statistics(self, printer_id: str, 
                                     days: int = 30) -> PrintStatistics:
        """Get statistics for a specific printer"""
        cutoff = datetime.now() - timedelta(days=days)
        
        async with self.db_pool.acquire() as conn:
            # Get print counts by status
            status_counts = await conn.fetch('''
                SELECT 
                    status,
                    COUNT(*) as count,
                    SUM(EXTRACT(EPOCH FROM (end_time - start_time))/3600) as total_hours,
                    SUM(COALESCE((metadata->>'filament_used')::float, 0)/1000) as total_filament_m
                FROM jobs
                WHERE printer = $1
                  AND start_time >= $2
                  AND end_time IS NOT NULL
                GROUP BY status
            ''', printer_id, cutoff)
            
            # Initialize counters
            total_prints = 0
            successful = 0
            failed = 0
            cancelled = 0
            total_time = 0.0
            total_filament = 0.0
            
            for row in status_counts:
                total_prints += row['count']
                total_time += row['total_hours'] or 0
                total_filament += row['total_filament_m'] or 0
                
                if row['status'] == 'completed':
                    successful = row['count']
                elif row['status'] == 'failed':
                    failed = row['count']
                elif row['status'] == 'cancelled':
                    cancelled = row['count']
            
            # Most printed file
            most_printed = await conn.fetchrow('''
                SELECT filename, COUNT(*) as count
                FROM jobs
                WHERE printer = $1
                  AND start_time >= $2
                  AND filename IS NOT NULL
                GROUP BY filename
                ORDER BY count DESC
                LIMIT 1
            ''', printer_id, cutoff)
            
            # Get common failure reasons from alerts
            failure_reasons = await conn.fetch('''
                SELECT 
                    type,
                    COUNT(*) as count
                FROM anomaly_alerts
                WHERE printer_id = $1
                  AND timestamp >= $2
                  AND severity IN ('high', 'critical')
                GROUP BY type
                ORDER BY count DESC
                LIMIT 5
            ''', printer_id, cutoff)
            
            # Calculate metrics
            success_rate = (successful / total_prints * 100) if total_prints > 0 else 0
            avg_time = (total_time / total_prints) if total_prints > 0 else 0
            
            return PrintStatistics(
                total_prints=total_prints,
                successful_prints=successful,
                failed_prints=failed,
                cancelled_prints=cancelled,
                total_print_time_hours=total_time,
                total_filament_meters=total_filament,
                average_print_time_hours=avg_time,
                success_rate=success_rate,
                most_printed_file=most_printed['filename'] if most_printed else None,
                total_failures=failed + cancelled,
                common_failure_reasons=[
                    {'type': r['type'], 'count': r['count']}
                    for r in failure_reasons
                ]
            )
    
    async def get_global_statistics(self, days: int = 30) -> Dict:
        """Get statistics across all printers"""
        cutoff = datetime.now() - timedelta(days=days)
        
        async with self.db_pool.acquire() as conn:
            # Get global counts
            global_stats = await conn.fetchrow('''
                SELECT 
                    COUNT(*) as total_prints,
                    COUNT(CASE WHEN status = 'completed' THEN 1 END) as successful,
                    COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed,
                    COUNT(CASE WHEN status = 'cancelled' THEN 1 END) as cancelled,
                    SUM(EXTRACT(EPOCH FROM (end_time - start_time))/3600) as total_hours,
                    SUM(COALESCE((metadata->>'filament_used')::float, 0)/1000) as total_filament_m
                FROM jobs
                WHERE start_time >= $1
                  AND end_time IS NOT NULL
            ''', cutoff)
            
            # Get per-printer breakdown
            printer_stats = await conn.fetch('''
                SELECT 
                    printer,
                    COUNT(*) as prints,
                    COUNT(CASE WHEN status = 'completed' THEN 1 END) as successful
                FROM jobs
                WHERE start_time >= $1
                  AND end_time IS NOT NULL
                GROUP BY printer
                ORDER BY prints DESC
            ''', cutoff)
            
            # Get hourly distribution
            hourly_dist = await conn.fetch('''
                SELECT 
                    EXTRACT(HOUR FROM start_time) as hour,
                    COUNT(*) as prints
                FROM jobs
                WHERE start_time >= $1
                GROUP BY hour
                ORDER BY hour
            ''', cutoff)
            
            success_rate = 0
            if global_stats['total_prints'] > 0:
                success_rate = (global_stats['successful'] / global_stats['total_prints'] * 100)
            
            return {
                'total_prints': global_stats['total_prints'] or 0,
                'successful_prints': global_stats['successful'] or 0,
                'failed_prints': global_stats['failed'] or 0,
                'cancelled_prints': global_stats['cancelled'] or 0,
                'success_rate': success_rate,
                'total_print_time_hours': global_stats['total_hours'] or 0,
                'total_filament_meters': global_stats['total_filament_m'] or 0,
                'printers': [
                    {
                        'printer': r['printer'],
                        'prints': r['prints'],
                        'successful': r['successful'],
                        'success_rate': (r['successful'] / r['prints'] * 100) if r['prints'] > 0 else 0
                    }
                    for r in printer_stats
                ],
                'hourly_distribution': [
                    {'hour': int(r['hour']), 'prints': r['prints']}
                    for r in hourly_dist
                ]
            }
    
    async def get_material_usage(self, days: int = 30) -> Dict:
        """Get material usage statistics"""
        cutoff = datetime.now() - timedelta(days=days)
        
        async with self.db_pool.acquire() as conn:
            # Total filament by printer
            usage = await conn.fetch('''
                SELECT 
                    printer,
                    SUM(COALESCE((metadata->>'filament_used')::float, 0)/1000) as filament_m,
                    COUNT(*) as prints
                FROM jobs
                WHERE start_time >= $1
                  AND end_time IS NOT NULL
                  AND status = 'completed'
                GROUP BY printer
                ORDER BY filament_m DESC
            ''', cutoff)
            
            # Daily usage trend
            daily_usage = await conn.fetch('''
                SELECT 
                    DATE(start_time) as date,
                    SUM(COALESCE((metadata->>'filament_used')::float, 0)/1000) as filament_m
                FROM jobs
                WHERE start_time >= $1
                  AND end_time IS NOT NULL
                  AND status = 'completed'
                GROUP BY date
                ORDER BY date
            ''', cutoff)
            
            total_filament = sum(r['filament_m'] for r in usage)
            
            # Estimate cost (assuming $20/kg, 1.75mm PLA density ~1.24g/cm³)
            # 1 meter of 1.75mm filament ≈ 2.4g
            total_kg = (total_filament * 2.4) / 1000
            estimated_cost = total_kg * 20
            
            return {
                'total_filament_meters': total_filament,
                'total_filament_kg': total_kg,
                'estimated_cost_usd': estimated_cost,
                'by_printer': [
                    {
                        'printer': r['printer'],
                        'filament_m': r['filament_m'],
                        'prints': r['prints'],
                        'avg_per_print_m': r['filament_m'] / r['prints'] if r['prints'] > 0 else 0
                    }
                    for r in usage
                ],
                'daily_trend': [
                    {
                        'date': r['date'].isoformat(),
                        'filament_m': r['filament_m']
                    }
                    for r in daily_usage
                ]
            }
    
    async def get_failure_analysis(self, days: int = 30) -> Dict:
        """Analyze print failures"""
        cutoff = datetime.now() - timedelta(days=days)
        
        async with self.db_pool.acquire() as conn:
            # Failures by type
            failure_types = await conn.fetch('''
                SELECT 
                    type,
                    severity,
                    COUNT(*) as count
                FROM anomaly_alerts
                WHERE timestamp >= $1
                  AND severity IN ('high', 'critical')
                GROUP BY type, severity
                ORDER BY count DESC
            ''', cutoff)
            
            # Failures by printer
            failures_by_printer = await conn.fetch('''
                SELECT 
                    printer_id,
                    COUNT(*) as failure_count
                FROM anomaly_alerts
                WHERE timestamp >= $1
                  AND severity IN ('high', 'critical')
                GROUP BY printer_id
                ORDER BY failure_count DESC
            ''', cutoff)
            
            # Failure time distribution
            failure_hours = await conn.fetch('''
                SELECT 
                    EXTRACT(HOUR FROM timestamp) as hour,
                    COUNT(*) as count
                FROM anomaly_alerts
                WHERE timestamp >= $1
                  AND severity IN ('high', 'critical')
                GROUP BY hour
                ORDER BY hour
            ''', cutoff)
            
            return {
                'total_failures': sum(r['count'] for r in failure_types),
                'failure_types': [
                    {
                        'type': r['type'],
                        'severity': r['severity'],
                        'count': r['count']
                    }
                    for r in failure_types
                ],
                'by_printer': [
                    {
                        'printer_id': r['printer_id'],
                        'failure_count': r['failure_count']
                    }
                    for r in failures_by_printer
                ],
                'hourly_distribution': [
                    {'hour': int(r['hour']), 'count': r['count']}
                    for r in failure_hours
                ]
            }
