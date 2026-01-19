"""
Automatic Action System
Executes actions based on alerts and conditions
"""
import asyncio
from typing import Dict, List, Optional, Callable
from datetime import datetime, timedelta
from enum import Enum
from dataclasses import dataclass


class ActionType(Enum):
    """Types of automated actions"""
    PAUSE_PRINT = "pause_print"
    CANCEL_PRINT = "cancel_print"
    SET_TEMPERATURE = "set_temperature"
    ADJUST_SPEED = "adjust_speed"
    ADJUST_FLOW = "adjust_flow"
    TURN_OFF_HEATERS = "turn_off_heaters"
    SEND_NOTIFICATION = "send_notification"
    RUN_GCODE = "run_gcode"


@dataclass
class ActionRule:
    """Rule for automatic action"""
    name: str
    condition_type: str  # 'temperature', 'timing', 'detection', 'vibration'
    severity_threshold: str  # 'low', 'medium', 'high', 'critical'
    action: ActionType
    parameters: Dict
    enabled: bool = True
    cooldown_minutes: int = 5  # Minimum time between executions
    max_executions_per_hour: int = 10


class ActionEngine:
    """Engine for executing automatic actions"""
    
    def __init__(self, klipper_clients: Dict, notification_manager):
        self.klipper_clients = klipper_clients
        self.notification_manager = notification_manager
        self.rules: List[ActionRule] = []
        self.action_history: List[Dict] = []
        self.last_execution: Dict[str, datetime] = {}
        
        # Initialize default rules
        self._initialize_default_rules()
    
    def _initialize_default_rules(self):
        """Initialize default action rules"""
        # Critical temperature: Pause print and send notification
        self.rules.append(ActionRule(
            name="Critical Temperature Anomaly",
            condition_type="temperature",
            severity_threshold="critical",
            action=ActionType.PAUSE_PRINT,
            parameters={},
            cooldown_minutes=1
        ))
        
        # High vibration: Reduce speed
        self.rules.append(ActionRule(
            name="High Vibration Detected",
            condition_type="vibration",
            severity_threshold="high",
            action=ActionType.ADJUST_SPEED,
            parameters={"speed_multiplier": 0.8},  # Reduce to 80%
            cooldown_minutes=10
        ))
        
        # Critical detection: Cancel print
        self.rules.append(ActionRule(
            name="Critical Failure Detected",
            condition_type="detection",
            severity_threshold="critical",
            action=ActionType.CANCEL_PRINT,
            parameters={},
            cooldown_minutes=60
        ))
    
    async def process_alert(self, printer_id: str, alert) -> List[Dict]:
        """Process alert and execute matching actions"""
        executed_actions = []
        
        for rule in self.rules:
            if not rule.enabled:
                continue
            
            # Check if rule matches alert
            if not self._rule_matches(rule, alert):
                continue
            
            # Check cooldown
            rule_key = f"{printer_id}_{rule.name}"
            if not self._check_cooldown(rule_key, rule.cooldown_minutes):
                print(f"⏳ Action '{rule.name}' on cooldown for {printer_id}")
                continue
            
            # Check execution limit
            if not self._check_execution_limit(rule_key, rule.max_executions_per_hour):
                print(f"⛔ Action '{rule.name}' exceeded hourly limit for {printer_id}")
                continue
            
            # Execute action
            try:
                result = await self._execute_action(printer_id, rule, alert)
                executed_actions.append(result)
                
                # Update history
                self.last_execution[rule_key] = datetime.now()
                self.action_history.append(result)
                
                # Keep last 1000 actions
                if len(self.action_history) > 1000:
                    self.action_history = self.action_history[-1000:]
                
                print(f"✅ Executed action '{rule.name}' for {printer_id}")
                
            except Exception as e:
                print(f"❌ Failed to execute action '{rule.name}' for {printer_id}: {e}")
        
        return executed_actions
    
    def _rule_matches(self, rule: ActionRule, alert) -> bool:
        """Check if rule matches alert"""
        # Check condition type
        if rule.condition_type != alert.type:
            return False
        
        # Check severity threshold
        severity_levels = ['low', 'medium', 'high', 'critical']
        alert_level = severity_levels.index(alert.severity)
        threshold_level = severity_levels.index(rule.severity_threshold)
        
        return alert_level >= threshold_level
    
    def _check_cooldown(self, rule_key: str, cooldown_minutes: int) -> bool:
        """Check if action is off cooldown"""
        last_time = self.last_execution.get(rule_key)
        if not last_time:
            return True
        
        elapsed = (datetime.now() - last_time).total_seconds() / 60
        return elapsed >= cooldown_minutes
    
    def _check_execution_limit(self, rule_key: str, max_per_hour: int) -> bool:
        """Check if execution limit is not exceeded"""
        one_hour_ago = datetime.now() - timedelta(hours=1)
        recent_executions = [
            action for action in self.action_history
            if action['rule_key'] == rule_key and action['timestamp'] > one_hour_ago
        ]
        return len(recent_executions) < max_per_hour
    
    async def _execute_action(self, printer_id: str, rule: ActionRule, alert) -> Dict:
        """Execute a specific action"""
        action_result = {
            'timestamp': datetime.now(),
            'printer_id': printer_id,
            'rule_name': rule.name,
            'rule_key': f"{printer_id}_{rule.name}",
            'action_type': rule.action.value,
            'alert': {
                'type': alert.type,
                'severity': alert.severity,
                'message': alert.message
            },
            'success': False,
            'details': ''
        }
        
        try:
            client = self.klipper_clients.get(printer_id)
            if not client:
                raise Exception(f"Klipper client not found for {printer_id}")
            
            # Execute action based on type
            if rule.action == ActionType.PAUSE_PRINT:
                await client.send_gcode('PAUSE')
                action_result['success'] = True
                action_result['details'] = 'Print paused'
                
                # Send notification
                if self.notification_manager:
                    await self.notification_manager.send_alert(
                        alert_type="Auto-Pause",
                        severity=alert.severity,
                        printer_id=printer_id,
                        message=f"Print automatically paused due to: {alert.message}"
                    )
            
            elif rule.action == ActionType.CANCEL_PRINT:
                await client.send_gcode('CANCEL_PRINT')
                action_result['success'] = True
                action_result['details'] = 'Print cancelled'
                
                # Send notification
                if self.notification_manager:
                    await self.notification_manager.send_alert(
                        alert_type="Auto-Cancel",
                        severity=alert.severity,
                        printer_id=printer_id,
                        message=f"Print automatically cancelled due to: {alert.message}"
                    )
            
            elif rule.action == ActionType.ADJUST_SPEED:
                multiplier = rule.parameters.get('speed_multiplier', 1.0)
                speed_percent = int(multiplier * 100)
                await client.set_speed_multiplier(speed_percent)
                action_result['success'] = True
                action_result['details'] = f'Speed adjusted to {speed_percent}%'
            
            elif rule.action == ActionType.ADJUST_FLOW:
                multiplier = rule.parameters.get('flow_multiplier', 1.0)
                flow_percent = int(multiplier * 100)
                await client.set_flow_multiplier(flow_percent)
                action_result['success'] = True
                action_result['details'] = f'Flow adjusted to {flow_percent}%'
            
            elif rule.action == ActionType.TURN_OFF_HEATERS:
                await client.send_gcode('TURN_OFF_HEATERS')
                action_result['success'] = True
                action_result['details'] = 'Heaters turned off'
            
            elif rule.action == ActionType.RUN_GCODE:
                gcode = rule.parameters.get('gcode', '')
                if gcode:
                    await client.send_gcode(gcode)
                    action_result['success'] = True
                    action_result['details'] = f'Executed G-code: {gcode}'
            
        except Exception as e:
            action_result['details'] = f'Error: {str(e)}'
        
        return action_result
    
    def add_rule(self, rule: ActionRule):
        """Add a custom rule"""
        self.rules.append(rule)
    
    def remove_rule(self, rule_name: str):
        """Remove a rule by name"""
        self.rules = [r for r in self.rules if r.name != rule_name]
    
    def enable_rule(self, rule_name: str):
        """Enable a rule"""
        for rule in self.rules:
            if rule.name == rule_name:
                rule.enabled = True
                return True
        return False
    
    def disable_rule(self, rule_name: str):
        """Disable a rule"""
        for rule in self.rules:
            if rule.name == rule_name:
                rule.enabled = False
                return True
        return False
    
    def get_rules(self) -> List[Dict]:
        """Get all rules"""
        return [
            {
                'name': rule.name,
                'condition_type': rule.condition_type,
                'severity_threshold': rule.severity_threshold,
                'action': rule.action.value,
                'parameters': rule.parameters,
                'enabled': rule.enabled,
                'cooldown_minutes': rule.cooldown_minutes
            }
            for rule in self.rules
        ]
    
    def get_action_history(self, hours: int = 24) -> List[Dict]:
        """Get action history"""
        cutoff = datetime.now() - timedelta(hours=hours)
        return [
            action for action in self.action_history
            if action['timestamp'] > cutoff
        ]
