"""
Enhanced Klipper Integration
Provides comprehensive Klipper API interactions with advanced features
"""
import asyncio
import httpx
import json
from typing import Dict, List, Optional, Any
from datetime import datetime
from dataclasses import dataclass, asdict


@dataclass
class KlipperStatus:
    """Complete Klipper status"""
    state: str
    state_message: str
    hostname: str
    software_version: str
    cpu_temp: Optional[float]
    
    # Temperatures
    extruder_temp: float
    extruder_target: float
    bed_temp: float
    bed_target: float
    chamber_temp: Optional[float] = None
    
    # Print stats
    filename: Optional[str] = None
    print_duration: float = 0
    filament_used: float = 0
    progress: float = 0
    estimated_time: int = 0
    layer: Optional[int] = None
    total_layers: Optional[int] = None
    
    # Position
    position_x: float = 0
    position_y: float = 0
    position_z: float = 0
    
    # Speeds & Flows
    print_speed: int = 100
    flow_rate: int = 100
    
    # Fan speeds
    part_fan: int = 0
    hotend_fan: int = 0
    
    # Motion system
    homed_axes: str = ""
    max_velocity: float = 0
    max_accel: float = 0
    square_corner_velocity: float = 0
    
    timestamp: datetime = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()


class KlipperClient:
    """Enhanced Klipper API client"""
    
    def __init__(self, base_url: str, api_key: Optional[str] = None):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.client = httpx.AsyncClient(timeout=10.0)
        
    async def close(self):
        """Close HTTP client"""
        await self.client.aclose()
    
    async def _request(self, method: str, endpoint: str, 
                      data: Optional[Dict] = None) -> Dict:
        """Make HTTP request to Klipper"""
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = {}
        
        if self.api_key:
            headers['X-Api-Key'] = self.api_key
        
        try:
            if method == 'GET':
                response = await self.client.get(url, headers=headers)
            elif method == 'POST':
                response = await self.client.post(url, json=data, headers=headers)
            else:
                raise ValueError(f"Unsupported method: {method}")
            
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            raise Exception(f"Klipper API error: {e}")
    
    async def get_status(self) -> KlipperStatus:
        """Get comprehensive printer status"""
        # Get printer objects
        objects = await self._request('GET', '/printer/objects/query?' + 
            'extruder=temperature,target&' +
            'heater_bed=temperature,target&' +
            'print_stats&' +
            'toolhead&' +
            'gcode_move&' +
            'fan&' +
            'system_stats&' +
            'motion_report'
        )
        
        result = objects.get('result', {}).get('status', {})
        
        # Get server info
        server_info = await self._request('GET', '/server/info')
        
        # Extract data
        extruder = result.get('extruder', {})
        bed = result.get('heater_bed', {})
        print_stats = result.get('print_stats', {})
        toolhead = result.get('toolhead', {})
        gcode_move = result.get('gcode_move', {})
        fan = result.get('fan', {})
        system = result.get('system_stats', {})
        
        # Build status object
        status = KlipperStatus(
            state=print_stats.get('state', 'unknown'),
            state_message=print_stats.get('message', ''),
            hostname=server_info.get('result', {}).get('hostname', 'unknown'),
            software_version=server_info.get('result', {}).get('klippy_version', 'unknown'),
            cpu_temp=system.get('cputemp'),
            
            extruder_temp=extruder.get('temperature', 0),
            extruder_target=extruder.get('target', 0),
            bed_temp=bed.get('temperature', 0),
            bed_target=bed.get('target', 0),
            
            filename=print_stats.get('filename'),
            print_duration=print_stats.get('print_duration', 0),
            filament_used=print_stats.get('filament_used', 0),
            
            position_x=toolhead.get('position', [0,0,0,0])[0],
            position_y=toolhead.get('position', [0,0,0,0])[1],
            position_z=toolhead.get('position', [0,0,0,0])[2],
            
            print_speed=int(gcode_move.get('speed_factor', 1.0) * 100),
            flow_rate=int(gcode_move.get('extrude_factor', 1.0) * 100),
            
            part_fan=int(fan.get('speed', 0) * 100),
            
            homed_axes=toolhead.get('homed_axes', ''),
            max_velocity=toolhead.get('max_velocity', 0),
            max_accel=toolhead.get('max_accel', 0),
            square_corner_velocity=toolhead.get('square_corner_velocity', 0),
        )
        
        # Try to get layer info if available
        try:
            display_status = await self._request('GET', '/printer/objects/query?display_status')
            display = display_status.get('result', {}).get('status', {}).get('display_status', {})
            status.progress = display.get('progress', 0)
        except:
            pass
        
        return status
    
    async def get_file_metadata(self, filename: str) -> Dict:
        """Get metadata for a G-code file"""
        try:
            result = await self._request('GET', f'/server/files/metadata?filename={filename}')
            return result.get('result', {})
        except:
            return {}
    
    async def send_gcode(self, gcode: str) -> Dict:
        """Send G-code command"""
        return await self._request('POST', '/printer/gcode/script', 
                                  {'script': gcode})
    
    async def emergency_stop(self) -> Dict:
        """Emergency stop"""
        return await self._request('POST', '/printer/emergency_stop')
    
    async def restart(self) -> Dict:
        """Restart Klipper"""
        return await self._request('POST', '/printer/restart')
    
    async def firmware_restart(self) -> Dict:
        """Firmware restart"""
        return await self._request('POST', '/printer/firmware_restart')
    
    async def pause_print(self) -> Dict:
        """Pause current print"""
        return await self.send_gcode('PAUSE')
    
    async def resume_print(self) -> Dict:
        """Resume paused print"""
        return await self.send_gcode('RESUME')
    
    async def cancel_print(self) -> Dict:
        """Cancel current print"""
        return await self.send_gcode('CANCEL_PRINT')
    
    async def set_temperature(self, heater: str, temp: float) -> Dict:
        """Set heater temperature"""
        if heater == 'extruder':
            return await self.send_gcode(f'SET_HEATER_TEMPERATURE HEATER=extruder TARGET={temp}')
        elif heater == 'bed':
            return await self.send_gcode(f'SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET={temp}')
        else:
            raise ValueError(f"Unknown heater: {heater}")
    
    async def set_fan_speed(self, speed: int) -> Dict:
        """Set fan speed (0-100)"""
        speed_fraction = max(0, min(100, speed)) / 100.0
        return await self.send_gcode(f'M106 S{int(speed_fraction * 255)}')
    
    async def set_speed_factor(self, percent: int) -> Dict:
        """Set print speed factor (0-200)"""
        return await self.send_gcode(f'M220 S{percent}')
    
    async def set_flow_rate(self, percent: int) -> Dict:
        """Set extrusion flow rate (0-200)"""
        return await self.send_gcode(f'M221 S{percent}')
    
    async def home(self, axes: Optional[List[str]] = None) -> Dict:
        """Home axes"""
        if axes is None:
            return await self.send_gcode('G28')
        else:
            axes_str = ' '.join(axes)
            return await self.send_gcode(f'G28 {axes_str}')
    
    async def move(self, x: Optional[float] = None, y: Optional[float] = None,
                  z: Optional[float] = None, feedrate: Optional[int] = None) -> Dict:
        """Move toolhead"""
        cmd = 'G0'
        if x is not None:
            cmd += f' X{x}'
        if y is not None:
            cmd += f' Y{y}'
        if z is not None:
            cmd += f' Z{z}'
        if feedrate is not None:
            cmd += f' F{feedrate}'
        
        return await self.send_gcode(cmd)
    
    async def start_print(self, filename: str) -> Dict:
        """Start printing a file"""
        return await self._request('POST', '/printer/print/start', 
                                  {'filename': filename})
    
    async def get_print_history(self, limit: int = 50) -> List[Dict]:
        """Get print job history"""
        try:
            result = await self._request('GET', f'/server/history/list?limit={limit}')
            return result.get('result', {}).get('jobs', [])
        except:
            return []
    
    async def get_available_files(self) -> List[Dict]:
        """Get list of available G-code files"""
        try:
            result = await self._request('GET', '/server/files/list')
            return result.get('result', [])
        except:
            return []
    
    async def upload_file(self, filename: str, content: bytes) -> Dict:
        """Upload a G-code file"""
        # Note: This requires multipart/form-data which httpx handles differently
        files = {'file': (filename, content, 'application/octet-stream')}
        url = f"{self.base_url}/server/files/upload"
        
        response = await self.client.post(url, files=files)
        response.raise_for_status()
        return response.json()
    
    async def delete_file(self, filename: str) -> Dict:
        """Delete a G-code file"""
        return await self._request('POST', '/server/files/delete', 
                                  {'path': filename})
    
    async def get_gcode_store(self, count: int = 100) -> List[str]:
        """Get recent G-code commands"""
        try:
            result = await self._request('GET', f'/server/gcode_store?count={count}')
            return result.get('result', {}).get('gcode_store', [])
        except:
            return []
    
    async def get_sensors(self) -> Dict[str, float]:
        """Get all sensor readings"""
        try:
            result = await self._request('GET', '/printer/objects/list')
            objects = result.get('result', {}).get('objects', [])
            
            # Filter for temperature sensors
            sensors = {}
            for obj in objects:
                if any(x in obj for x in ['temperature_sensor', 'heater_', 'extruder']):
                    try:
                        query = await self._request('GET', 
                            f'/printer/objects/query?{obj}=temperature')
                        temp = query.get('result', {}).get('status', {}).get(obj, {}).get('temperature')
                        if temp is not None:
                            sensors[obj] = temp
                    except:
                        pass
            
            return sensors
        except:
            return {}
    
    async def bed_mesh_calibrate(self) -> Dict:
        """Run bed mesh calibration"""
        return await self.send_gcode('BED_MESH_CALIBRATE')
    
    async def z_tilt_adjust(self) -> Dict:
        """Run Z-tilt adjustment"""
        return await self.send_gcode('Z_TILT_ADJUST')
    
    async def pid_calibrate(self, heater: str, temp: float) -> Dict:
        """Run PID calibration"""
        if heater == 'extruder':
            return await self.send_gcode(f'PID_CALIBRATE HEATER=extruder TARGET={temp}')
        elif heater == 'bed':
            return await self.send_gcode(f'PID_CALIBRATE HEATER=heater_bed TARGET={temp}')
        else:
            raise ValueError(f"Unknown heater: {heater}")
    
    async def save_config(self) -> Dict:
        """Save configuration"""
        return await self.send_gcode('SAVE_CONFIG')
    
    async def get_system_info(self) -> Dict:
        """Get system information"""
        try:
            return await self._request('GET', '/machine/system_info')
        except:
            return {}
    
    async def get_moonraker_stats(self) -> Dict:
        """Get Moonraker statistics"""
        try:
            return await self._request('GET', '/server/stats')
        except:
            return {}
    
    async def get_file_metadata(self, filename: str) -> Dict:
        """Get metadata for a G-code file"""
        try:
            # Remove 'gcodes/' prefix if present
            if filename.startswith('gcodes/'):
                filename = filename[7:]
            return await self._request('GET', f'/server/files/metadata?filename={filename}')
        except:
            return {}
