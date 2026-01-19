"""
Multi-Channel Notification System
Supports Telegram, Discord, Pushover for alert notifications
"""
import os
import asyncio
import httpx
from typing import Dict, List, Optional
from datetime import datetime
from enum import Enum


class NotificationChannel(Enum):
    """Supported notification channels"""
    TELEGRAM = "telegram"
    DISCORD = "discord"
    PUSHOVER = "pushover"


class NotificationPriority(Enum):
    """Notification priority levels"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    EMERGENCY = "emergency"


class NotificationService:
    """Base notification service"""
    
    def __init__(self):
        self.enabled = False
        self.client = httpx.AsyncClient(timeout=10.0)
    
    async def close(self):
        """Close HTTP client"""
        await self.client.aclose()
    
    async def send(self, title: str, message: str, 
                   priority: NotificationPriority = NotificationPriority.NORMAL,
                   **kwargs) -> bool:
        """Send notification - must be implemented by subclass"""
        raise NotImplementedError()


class TelegramNotifier(NotificationService):
    """Telegram notification service"""
    
    def __init__(self):
        super().__init__()
        self.bot_token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
        self.chat_ids = [
            id.strip() for id in os.getenv('TELEGRAM_CHAT_IDS', '').split(',')
            if id.strip()
        ]
        self.enabled = bool(self.bot_token and self.chat_ids)
        
        if self.enabled:
            print(f"✅ Telegram notifications enabled for {len(self.chat_ids)} chat(s)")
    
    async def send(self, title: str, message: str, 
                   priority: NotificationPriority = NotificationPriority.NORMAL,
                   **kwargs) -> bool:
        """Send Telegram message"""
        if not self.enabled:
            return False
        
        # Format message
        emoji = self._get_emoji(priority)
        text = f"{emoji} <b>{title}</b>\n\n{message}"
        
        # Add timestamp
        timestamp = datetime.now().strftime("%H:%M:%S")
        text += f"\n\n<i>🕒 {timestamp}</i>"
        
        success = True
        for chat_id in self.chat_ids:
            try:
                url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
                data = {
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True
                }
                
                response = await self.client.post(url, json=data)
                response.raise_for_status()
                
            except Exception as e:
                print(f"❌ Telegram notification failed for chat {chat_id}: {e}")
                success = False
        
        return success
    
    def _get_emoji(self, priority: NotificationPriority) -> str:
        """Get emoji for priority level"""
        emoji_map = {
            NotificationPriority.LOW: "ℹ️",
            NotificationPriority.NORMAL: "⚠️",
            NotificationPriority.HIGH: "🚨",
            NotificationPriority.EMERGENCY: "🆘"
        }
        return emoji_map.get(priority, "📢")


class DiscordNotifier(NotificationService):
    """Discord webhook notification service"""
    
    def __init__(self):
        super().__init__()
        self.webhook_urls = [
            url.strip() for url in os.getenv('DISCORD_WEBHOOK_URLS', '').split(',')
            if url.strip()
        ]
        self.enabled = bool(self.webhook_urls)
        
        if self.enabled:
            print(f"✅ Discord notifications enabled for {len(self.webhook_urls)} webhook(s)")
    
    async def send(self, title: str, message: str,
                   priority: NotificationPriority = NotificationPriority.NORMAL,
                   **kwargs) -> bool:
        """Send Discord webhook message"""
        if not self.enabled:
            return False
        
        # Map priority to color
        color = self._get_color(priority)
        
        # Create embed
        embed = {
            "title": title,
            "description": message,
            "color": color,
            "timestamp": datetime.utcnow().isoformat(),
            "footer": {
                "text": "K2 Plus Hub"
            }
        }
        
        # Add fields from kwargs
        if 'printer_id' in kwargs:
            embed.setdefault('fields', []).append({
                "name": "Printer",
                "value": kwargs['printer_id'],
                "inline": True
            })
        
        if 'severity' in kwargs:
            embed.setdefault('fields', []).append({
                "name": "Severity",
                "value": kwargs['severity'].upper(),
                "inline": True
            })
        
        payload = {"embeds": [embed]}
        
        success = True
        for webhook_url in self.webhook_urls:
            try:
                response = await self.client.post(webhook_url, json=payload)
                response.raise_for_status()
            except Exception as e:
                print(f"❌ Discord notification failed: {e}")
                success = False
        
        return success
    
    def _get_color(self, priority: NotificationPriority) -> int:
        """Get Discord embed color for priority"""
        color_map = {
            NotificationPriority.LOW: 0x3498db,      # Blue
            NotificationPriority.NORMAL: 0xf39c12,   # Orange
            NotificationPriority.HIGH: 0xe74c3c,     # Red
            NotificationPriority.EMERGENCY: 0x992d22 # Dark Red
        }
        return color_map.get(priority, 0x95a5a6)


class PushoverNotifier(NotificationService):
    """Pushover notification service"""
    
    def __init__(self):
        super().__init__()
        self.api_token = os.getenv('PUSHOVER_API_TOKEN', '').strip()
        self.user_keys = [
            key.strip() for key in os.getenv('PUSHOVER_USER_KEYS', '').split(',')
            if key.strip()
        ]
        self.enabled = bool(self.api_token and self.user_keys)
        
        if self.enabled:
            print(f"✅ Pushover notifications enabled for {len(self.user_keys)} user(s)")
    
    async def send(self, title: str, message: str,
                   priority: NotificationPriority = NotificationPriority.NORMAL,
                   **kwargs) -> bool:
        """Send Pushover notification"""
        if not self.enabled:
            return False
        
        # Map priority
        pushover_priority = self._map_priority(priority)
        
        success = True
        for user_key in self.user_keys:
            try:
                url = "https://api.pushover.net/1/messages.json"
                data = {
                    "token": self.api_token,
                    "user": user_key,
                    "title": title,
                    "message": message,
                    "priority": pushover_priority,
                    "sound": self._get_sound(priority),
                    "timestamp": int(datetime.now().timestamp())
                }
                
                # Emergency priority requires retry and expire
                if priority == NotificationPriority.EMERGENCY:
                    data["retry"] = 60
                    data["expire"] = 3600
                
                response = await self.client.post(url, data=data)
                response.raise_for_status()
                
            except Exception as e:
                print(f"❌ Pushover notification failed for user {user_key[:8]}...: {e}")
                success = False
        
        return success
    
    def _map_priority(self, priority: NotificationPriority) -> int:
        """Map to Pushover priority (-2 to 2)"""
        priority_map = {
            NotificationPriority.LOW: -1,
            NotificationPriority.NORMAL: 0,
            NotificationPriority.HIGH: 1,
            NotificationPriority.EMERGENCY: 2
        }
        return priority_map.get(priority, 0)
    
    def _get_sound(self, priority: NotificationPriority) -> str:
        """Get sound for priority"""
        sound_map = {
            NotificationPriority.LOW: "none",
            NotificationPriority.NORMAL: "pushover",
            NotificationPriority.HIGH: "siren",
            NotificationPriority.EMERGENCY: "alien"
        }
        return sound_map.get(priority, "pushover")


class NotificationManager:
    """Manages all notification channels"""
    
    def __init__(self):
        self.services: List[NotificationService] = []
        
        # Initialize all available services
        self.telegram = TelegramNotifier()
        self.discord = DiscordNotifier()
        self.pushover = PushoverNotifier()
        
        # Add enabled services
        if self.telegram.enabled:
            self.services.append(self.telegram)
        if self.discord.enabled:
            self.services.append(self.discord)
        if self.pushover.enabled:
            self.services.append(self.pushover)
        
        if not self.services:
            print("⚠️  No notification services configured")
    
    async def close(self):
        """Close all notification services"""
        for service in self.services:
            await service.close()
    
    async def send_alert(self, alert_type: str, severity: str, 
                        printer_id: str, message: str) -> Dict[str, bool]:
        """Send alert to all configured channels"""
        # Map severity to priority
        priority_map = {
            'low': NotificationPriority.LOW,
            'medium': NotificationPriority.NORMAL,
            'high': NotificationPriority.HIGH,
            'critical': NotificationPriority.EMERGENCY
        }
        priority = priority_map.get(severity.lower(), NotificationPriority.NORMAL)
        
        # Create title
        title = f"🖨️ {printer_id}: {alert_type.upper()}"
        
        # Send to all services
        results = {}
        tasks = []
        
        for service in self.services:
            task = service.send(
                title=title,
                message=message,
                priority=priority,
                printer_id=printer_id,
                severity=severity
            )
            tasks.append((service.__class__.__name__, task))
        
        for service_name, task in tasks:
            try:
                success = await task
                results[service_name] = success
            except Exception as e:
                print(f"❌ {service_name} failed: {e}")
                results[service_name] = False
        
        return results
    
    async def send_print_complete(self, printer_id: str, filename: str,
                                 duration: float, filament_used: float):
        """Send print completion notification"""
        hours = int(duration // 3600)
        minutes = int((duration % 3600) // 60)
        
        message = (
            f"✅ Print completed successfully!\n\n"
            f"📄 File: {filename}\n"
            f"⏱️ Duration: {hours}h {minutes}m\n"
            f"🧵 Filament: {filament_used:.1f}mm"
        )
        
        return await self.send_alert(
            alert_type="Print Complete",
            severity="low",
            printer_id=printer_id,
            message=message
        )
    
    async def send_print_failed(self, printer_id: str, filename: str,
                               reason: str, progress: float):
        """Send print failure notification"""
        message = (
            f"❌ Print failed!\n\n"
            f"📄 File: {filename}\n"
            f"📊 Progress: {progress:.1%}\n"
            f"⚠️ Reason: {reason}"
        )
        
        return await self.send_alert(
            alert_type="Print Failed",
            severity="high",
            printer_id=printer_id,
            message=message
        )
    
    async def test_notifications(self):
        """Test all configured notification channels"""
        print("\n🧪 Testing notification channels...\n")
        
        results = await self.send_alert(
            alert_type="Test",
            severity="low",
            printer_id="Test Printer",
            message="This is a test notification from K2 Plus Hub"
        )
        
        print("\n📊 Test Results:")
        for service, success in results.items():
            status = "✅ SUCCESS" if success else "❌ FAILED"
            print(f"  {service}: {status}")
        
        return all(results.values())
