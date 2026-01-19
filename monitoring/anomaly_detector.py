"""
Anomaly Detection System for 3D Printer Monitoring
Detects temperature anomalies, print time deviations, and potential failures
"""
import numpy as np
from scipy import stats
from sklearn.ensemble import IsolationForest
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
import asyncio


@dataclass
class AnomalyAlert:
    """Alert for detected anomaly"""
    timestamp: datetime
    printer_id: str
    severity: str  # 'low', 'medium', 'high', 'critical'
    type: str  # 'temperature', 'timing', 'detection', 'vibration'
    message: str
    value: float
    expected_range: Tuple[float, float]
    confidence: float


class TemperatureAnomalyDetector:
    """Detects abnormal temperature patterns"""
    
    def __init__(self, window_size: int = 50, std_threshold: float = 3.0):
        self.window_size = window_size
        self.std_threshold = std_threshold
        self.history: Dict[str, List[float]] = {}
        
    def add_reading(self, sensor: str, temperature: float):
        """Add temperature reading to history"""
        if sensor not in self.history:
            self.history[sensor] = []
        
        self.history[sensor].append(temperature)
        
        # Keep only recent readings
        if len(self.history[sensor]) > self.window_size:
            self.history[sensor] = self.history[sensor][-self.window_size:]
    
    def check_anomaly(self, sensor: str, current_temp: float) -> Optional[AnomalyAlert]:
        """Check if current temperature is anomalous"""
        if sensor not in self.history or len(self.history[sensor]) < 10:
            return None
        
        readings = np.array(self.history[sensor])
        mean = np.mean(readings)
        std = np.std(readings)
        
        # Z-score anomaly detection
        if std > 0:
            z_score = abs((current_temp - mean) / std)
            
            if z_score > self.std_threshold:
                severity = self._calculate_severity(z_score)
                
                return AnomalyAlert(
                    timestamp=datetime.now(),
                    printer_id="unknown",  # Will be set by caller
                    severity=severity,
                    type="temperature",
                    message=f"Temperature anomaly detected on {sensor}: {current_temp:.1f}°C (expected {mean:.1f}°C ± {std:.1f}°C)",
                    value=current_temp,
                    expected_range=(mean - 2*std, mean + 2*std),
                    confidence=min(z_score / 10.0, 1.0)
                )
        
        return None
    
    def _calculate_severity(self, z_score: float) -> str:
        """Calculate alert severity based on z-score"""
        if z_score > 5:
            return 'critical'
        elif z_score > 4:
            return 'high'
        elif z_score > 3.5:
            return 'medium'
        else:
            return 'low'


class PrintTimePredictor:
    """Predicts print time and detects deviations"""
    
    def __init__(self):
        self.historical_data: List[Dict] = []
        self.model = None
        
    def add_print_completion(self, estimated_time: int, actual_time: int, 
                           filament_used: float, layer_count: int):
        """Add completed print data for learning"""
        self.historical_data.append({
            'estimated': estimated_time,
            'actual': actual_time,
            'filament': filament_used,
            'layers': layer_count,
            'deviation': (actual_time - estimated_time) / estimated_time
        })
        
        # Retrain model if enough data
        if len(self.historical_data) >= 10:
            self._train_model()
    
    def predict_deviation(self, estimated_time: int, progress: float, 
                         elapsed_time: int) -> Optional[AnomalyAlert]:
        """Predict if print will deviate significantly from estimate"""
        if progress < 0.1:  # Need at least 10% progress
            return None
        
        # Calculate current rate
        expected_elapsed = estimated_time * progress
        time_deviation = (elapsed_time - expected_elapsed) / expected_elapsed
        
        # Project final deviation
        if abs(time_deviation) > 0.15:  # More than 15% deviation
            projected_total = elapsed_time / progress
            projected_deviation = projected_total - estimated_time
            
            severity = 'medium' if abs(time_deviation) < 0.25 else 'high'
            
            return AnomalyAlert(
                timestamp=datetime.now(),
                printer_id="unknown",
                severity=severity,
                type="timing",
                message=f"Print time deviation detected: {time_deviation*100:.1f}% slower than expected. Projected completion: {projected_total/60:.0f}min (est: {estimated_time/60:.0f}min)",
                value=projected_total,
                expected_range=(estimated_time * 0.9, estimated_time * 1.1),
                confidence=min(progress, 0.9)
            )
        
        return None
    
    def _train_model(self):
        """Train ML model on historical data"""
        # Could use more sophisticated ML here
        pass


class FailureDetector:
    """Detects potential print failures from sensor patterns"""
    
    def __init__(self):
        self.isolation_forest = IsolationForest(
            contamination=0.1,
            random_state=42
        )
        self.trained = False
        self.feature_history: List[np.ndarray] = []
        
    def extract_features(self, printer_data: Dict) -> np.ndarray:
        """Extract features from printer data - IMMER 10 Features!"""
        # WICHTIG: Konsistente Feature-Dimensionen für IsolationForest
        features = []
        
        # Temperature features (4)
        extruder = printer_data.get('extruder', {})
        features.append(extruder.get('temperature', 0))
        features.append(extruder.get('target', 0))
        
        bed = printer_data.get('bed', {})
        features.append(bed.get('temperature', 0))
        features.append(bed.get('target', 0))
        
        # Print features (3)
        stats = printer_data.get('print_stats', {})
        features.append(stats.get('print_duration', 0))
        features.append(stats.get('filament_used', 0))
        features.append(stats.get('progress', 0))
            
        # Motion features (3)
        toolhead = printer_data.get('toolhead', {})
        position = toolhead.get('position', [0, 0, 0, 0])
        features.extend(position[:3])  # X, Y, Z
        
        return np.array(features)
    
    def add_sample(self, features: np.ndarray):
        """Add sample for training"""
        self.feature_history.append(features)
        
        # Keep last 1000 samples
        if len(self.feature_history) > 1000:
            self.feature_history = self.feature_history[-1000:]
        
        # Retrain periodically
        if len(self.feature_history) >= 100 and len(self.feature_history) % 50 == 0:
            self._train()
    
    def detect_anomaly(self, features: np.ndarray) -> Optional[AnomalyAlert]:
        """Detect if current state is anomalous"""
        if not self.trained or len(self.feature_history) < 50:
            return None
        
        # Predict anomaly score
        score = self.isolation_forest.score_samples([features])[0]
        
        # Negative scores indicate anomalies
        if score < -0.5:
            return AnomalyAlert(
                timestamp=datetime.now(),
                printer_id="unknown",
                severity='high' if score < -0.7 else 'medium',
                type="detection",
                message=f"Unusual printer behavior detected (anomaly score: {score:.2f})",
                value=score,
                expected_range=(-0.3, 0.3),
                confidence=min(abs(score), 1.0)
            )
        
        return None
    
    def _train(self):
        """Train the isolation forest model"""
        if len(self.feature_history) < 50:
            return
        
        X = np.array(self.feature_history)
        self.isolation_forest.fit(X)
        self.trained = True


class VibrationalAnalyzer:
    """Analyzes vibration patterns from accelerometer data"""
    
    def __init__(self):
        self.baseline_vibration: Optional[float] = None
        self.history: List[float] = []
        
    def add_reading(self, accel_data: Dict):
        """Add accelerometer reading"""
        # Calculate magnitude of acceleration
        x = accel_data.get('x', 0)
        y = accel_data.get('y', 0)
        z = accel_data.get('z', 0)
        
        magnitude = np.sqrt(x**2 + y**2 + z**2)
        self.history.append(magnitude)
        
        if len(self.history) > 100:
            self.history = self.history[-100:]
        
        # Set baseline from first readings - MEDIAN und Outlier-Entfernung
        if self.baseline_vibration is None and len(self.history) >= 20:
            baseline_data = np.array(self.history[:20])
            # IQR-Methode zur Outlier-Entfernung
            q1, q3 = np.percentile(baseline_data, [25, 75])
            iqr = q3 - q1
            lower = q1 - 1.5 * iqr
            upper = q3 + 1.5 * iqr
            clean_data = baseline_data[(baseline_data >= lower) & (baseline_data <= upper)]
            
            self.baseline_vibration = np.median(clean_data) if len(clean_data) > 5 else np.median(baseline_data)
    
    def check_excessive_vibration(self) -> Optional[AnomalyAlert]:
        """Check for excessive vibrations"""
        if self.baseline_vibration is None or len(self.history) < 20:
            return None
        
        recent_avg = np.mean(self.history[-10:])
        
        # Check if significantly above baseline
        if recent_avg > self.baseline_vibration * 2:
            return AnomalyAlert(
                timestamp=datetime.now(),
                printer_id="unknown",
                severity='high',
                type="vibration",
                message=f"Excessive vibration detected: {recent_avg:.2f} (baseline: {self.baseline_vibration:.2f})",
                value=recent_avg,
                expected_range=(0, self.baseline_vibration * 1.5),
                confidence=0.8
            )
        
        return None


class MonitoringSystem:
    """Main monitoring system coordinating all detectors"""
    
    def __init__(self):
        self.temp_detector = TemperatureAnomalyDetector()
        self.time_predictor = PrintTimePredictor()
        self.failure_detector = FailureDetector()
        self.vibration_analyzer = VibrationalAnalyzer()
        self.alerts: List[AnomalyAlert] = []
        self.last_alert_time: Dict[str, datetime] = {}  # Alert-Deduplizierung
        self.alert_cooldown = 60  # Sekunden zwischen gleichen Alerts
        
    async def process_printer_data(self, printer_id: str, data: Dict) -> List[AnomalyAlert]:
        """Process printer data and detect anomalies"""
        alerts = []
        
        # Check temperature anomalies - WICHTIG: check_anomaly VOR add_reading!
        if 'extruder' in data:
            temp = data['extruder'].get('temperature')
            if temp:
                alert = self.temp_detector.check_anomaly(f"{printer_id}_extruder", temp)
                if alert:
                    alert.printer_id = printer_id
                    alerts.append(alert)
                self.temp_detector.add_reading(f"{printer_id}_extruder", temp)
        
        if 'bed' in data:
            temp = data['bed'].get('temperature')
            if temp:
                alert = self.temp_detector.check_anomaly(f"{printer_id}_bed", temp)
                if alert:
                    alert.printer_id = printer_id
                    alerts.append(alert)
                self.temp_detector.add_reading(f"{printer_id}_bed", temp)
        
        # Check print time deviation
        if 'print_stats' in data:
            stats = data['print_stats']
            if stats.get('state') == 'printing':
                estimated = stats.get('estimated_time', 0)
                progress = min(stats.get('progress', 0), 1.0)  # Clamp zu 1.0
                elapsed = stats.get('print_duration', 0)
                
                # Nur wenn genug Fortschritt für verlässliche Vorhersage (mind. 10%)
                if estimated > 0 and progress >= 0.1:
                    alert = self.time_predictor.predict_deviation(
                        estimated, progress, elapsed
                    )
                    if alert:
                        alert.printer_id = printer_id
                        alerts.append(alert)
        
        # Check for general anomalies
        features = self.failure_detector.extract_features(data)
        self.failure_detector.add_sample(features)
        alert = self.failure_detector.detect_anomaly(features)
        if alert:
            alert.printer_id = printer_id
            alerts.append(alert)
        
        # Check vibration (if accelerometer data available)
        if 'accelerometer' in data:
            self.vibration_analyzer.add_reading(data['accelerometer'])
            alert = self.vibration_analyzer.check_excessive_vibration()
            if alert:
                alert.printer_id = printer_id
                alerts.append(alert)
        
        # Alert-Deduplizierung: Filtere kürzlich gemeldete Alerts
        unique_alerts = []
        now = datetime.now()
        for alert in alerts:
            alert_key = f"{alert.printer_id}_{alert.type}_{alert.severity}"
            last_time = self.last_alert_time.get(alert_key)
            
            if not last_time or (now - last_time).total_seconds() > self.alert_cooldown:
                unique_alerts.append(alert)
                self.last_alert_time[alert_key] = now
        
        # Store alerts
        self.alerts.extend(unique_alerts)
        
        # Keep last 1000 alerts
        if len(self.alerts) > 1000:
            self.alerts = self.alerts[-1000:]
        
        return unique_alerts
    
    def get_recent_alerts(self, minutes: int = 60, 
                         severity: Optional[str] = None) -> List[AnomalyAlert]:
        """Get recent alerts"""
        cutoff = datetime.now() - timedelta(minutes=minutes)
        recent = [a for a in self.alerts if a.timestamp > cutoff]
        
        if severity:
            recent = [a for a in recent if a.severity == severity]
        
        return recent
    
    def get_alert_summary(self) -> Dict:
        """Get summary of alerts"""
        recent = self.get_recent_alerts(60)
        
        return {
            'total': len(recent),
            'critical': len([a for a in recent if a.severity == 'critical']),
            'high': len([a for a in recent if a.severity == 'high']),
            'medium': len([a for a in recent if a.severity == 'medium']),
            'low': len([a for a in recent if a.severity == 'low']),
            'by_type': {
                'temperature': len([a for a in recent if a.type == 'temperature']),
                'timing': len([a for a in recent if a.type == 'timing']),
                'detection': len([a for a in recent if a.type == 'detection']),
                'vibration': len([a for a in recent if a.type == 'vibration']),
            }
        }
