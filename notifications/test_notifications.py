"""
Test script for notification system
"""
import asyncio
import os
import sys
from notifications import NotificationManager


async def main():
    """Test notification system"""
    print("🧪 K2 Plus Hub - Notification System Test\n")
    
    # Check for configuration
    has_telegram = bool(os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_IDS'))
    has_discord = bool(os.getenv('DISCORD_WEBHOOK_URLS'))
    has_pushover = bool(os.getenv('PUSHOVER_API_TOKEN') and os.getenv('PUSHOVER_USER_KEYS'))
    
    if not (has_telegram or has_discord or has_pushover):
        print("❌ No notification services configured!")
        print("\nAvailable services:")
        print("  • Telegram: Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_IDS")
        print("  • Discord: Set DISCORD_WEBHOOK_URLS")
        print("  • Pushover: Set PUSHOVER_API_TOKEN and PUSHOVER_USER_KEYS")
        sys.exit(1)
    
    print("Configured services:")
    if has_telegram:
        print("  ✅ Telegram")
    if has_discord:
        print("  ✅ Discord")
    if has_pushover:
        print("  ✅ Pushover")
    
    # Initialize notification manager
    manager = NotificationManager()
    
    # Run tests
    print("\n" + "="*50)
    success = await manager.test_notifications()
    print("="*50 + "\n")
    
    await manager.close()
    
    if success:
        print("✅ All tests passed!")
        sys.exit(0)
    else:
        print("⚠️  Some tests failed. Check configuration.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
