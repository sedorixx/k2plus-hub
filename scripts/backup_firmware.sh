#!/usr/bin/env bash
set -e

# K2 Plus Hub - Firmware Backup Script
# Backs up Klipper configuration and printer firmware via SSH

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

show_help() {
    echo "K2 Plus Hub - Firmware Backup Script"
    echo ""
    echo "Usage: ./backup_firmware.sh [options] <printer_host>"
    echo ""
    echo "Options:"
    echo "  -u, --user USER      SSH user (default: root)"
    echo "  -p, --port PORT      SSH port (default: 22)"
    echo "  -o, --output DIR     Output directory (default: ./firmware_backups)"
    echo "  -h, --help           Show this help"
    echo ""
    echo "What gets backed up:"
    echo "  - Klipper configuration (printer.cfg, macros, etc.)"
    echo "  - Moonraker configuration"
    echo "  - System logs"
    echo "  - Installed packages list"
    echo ""
    echo "Prerequisites:"
    echo "  - SSH access to printer (usually root@<printer_ip>)"
    echo "  - SSH key or password authentication"
    echo ""
    echo "Examples:"
    echo "  ./backup_firmware.sh 192.168.178.83"
    echo "  ./backup_firmware.sh 192.168.178.83 -u mks -p 2222"
    echo ""
    echo "Note: You may need to enable SSH on your K2 Plus first."
    echo "      Check Creality's documentation for SSH access."
}

# Default settings
SSH_USER="root"
SSH_PORT="22"
OUTPUT_DIR="./firmware_backups"
PRINTER_HOST=""

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -u|--user)
            SSH_USER="$2"
            shift 2
            ;;
        -p|--port)
            SSH_PORT="$2"
            shift 2
            ;;
        -o|--output)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            PRINTER_HOST="$1"
            shift
            ;;
    esac
done

# Check if printer host provided
if [ -z "$PRINTER_HOST" ]; then
    echo "Error: Please provide printer host/IP"
    echo ""
    show_help
    exit 1
fi

# Create output directory with timestamp
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$OUTPUT_DIR/${PRINTER_HOST}_$TIMESTAMP"
mkdir -p "$BACKUP_DIR"

echo "========================================="
echo "   K2 Plus Firmware Backup"
echo "========================================="
echo ""
echo "Printer: $PRINTER_HOST"
echo "SSH User: $SSH_USER"
echo "SSH Port: $SSH_PORT"
echo "Output: $BACKUP_DIR"
echo ""

# Test SSH connection
echo "🔐 Testing SSH connection..."
if ! ssh -p "$SSH_PORT" -o ConnectTimeout=5 -o BatchMode=yes "$SSH_USER@$PRINTER_HOST" "echo 'SSH OK'" 2>/dev/null; then
    echo "❌ SSH connection failed!"
    echo ""
    echo "Please ensure:"
    echo "  1. SSH is enabled on your printer"
    echo "  2. You have SSH key authentication set up, or:"
    echo "  3. Run without BatchMode and enter password when prompted"
    echo ""
    echo "Try manually: ssh -p $SSH_PORT $SSH_USER@$PRINTER_HOST"
    exit 1
fi
echo "✅ SSH connection successful"
echo ""

# Backup Klipper configuration
echo "📁 Backing up Klipper configuration..."
mkdir -p "$BACKUP_DIR/klipper_config"
scp -P "$SSH_PORT" -r "$SSH_USER@$PRINTER_HOST:/home/*/klipper_config/*" "$BACKUP_DIR/klipper_config/" 2>/dev/null || \
scp -P "$SSH_PORT" -r "$SSH_USER@$PRINTER_HOST:/root/klipper_config/*" "$BACKUP_DIR/klipper_config/" 2>/dev/null || \
scp -P "$SSH_PORT" -r "$SSH_USER@$PRINTER_HOST:/etc/klipper/*" "$BACKUP_DIR/klipper_config/" 2>/dev/null || \
echo "⚠️  Could not find klipper_config directory"

# Backup printer.cfg
echo "📝 Backing up printer.cfg..."
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/home/*/printer_data/config/printer.cfg" "$BACKUP_DIR/" 2>/dev/null || \
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/root/printer_data/config/printer.cfg" "$BACKUP_DIR/" 2>/dev/null || \
echo "⚠️  Could not find printer.cfg"

# Backup Moonraker configuration
echo "🌙 Backing up Moonraker configuration..."
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/home/*/printer_data/config/moonraker.conf" "$BACKUP_DIR/" 2>/dev/null || \
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/root/printer_data/config/moonraker.conf" "$BACKUP_DIR/" 2>/dev/null || \
echo "⚠️  Could not find moonraker.conf"

# Get system info
echo "💻 Collecting system information..."
ssh -p "$SSH_PORT" "$SSH_USER@$PRINTER_HOST" "uname -a" > "$BACKUP_DIR/system_info.txt" 2>/dev/null || true
ssh -p "$SSH_PORT" "$SSH_USER@$PRINTER_HOST" "cat /etc/os-release" >> "$BACKUP_DIR/system_info.txt" 2>/dev/null || true

# Get installed packages
echo "📦 Getting installed packages list..."
ssh -p "$SSH_PORT" "$SSH_USER@$PRINTER_HOST" "dpkg -l" > "$BACKUP_DIR/packages.txt" 2>/dev/null || \
ssh -p "$SSH_PORT" "$SSH_USER@$PRINTER_HOST" "opkg list-installed" > "$BACKUP_DIR/packages.txt" 2>/dev/null || \
echo "⚠️  Could not retrieve package list"

# Backup logs
echo "📋 Backing up logs..."
mkdir -p "$BACKUP_DIR/logs"
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/tmp/klippy.log" "$BACKUP_DIR/logs/" 2>/dev/null || \
scp -P "$SSH_PORT" "$SSH_USER@$PRINTER_HOST:/home/*/printer_data/logs/klippy.log" "$BACKUP_DIR/logs/" 2>/dev/null || \
echo "⚠️  Could not backup klippy.log"

# Create backup archive
echo ""
echo "📦 Creating backup archive..."
cd "$OUTPUT_DIR"
tar -czf "${PRINTER_HOST}_${TIMESTAMP}.tar.gz" "$(basename "$BACKUP_DIR")"
ARCHIVE_SIZE=$(du -h "${PRINTER_HOST}_${TIMESTAMP}.tar.gz" | cut -f1)

echo ""
echo "========================================="
echo "   Backup Complete!"
echo "========================================="
echo ""
echo "📁 Backup directory: $BACKUP_DIR"
echo "📦 Archive: ${PRINTER_HOST}_${TIMESTAMP}.tar.gz ($ARCHIVE_SIZE)"
echo ""
echo "To restore:"
echo "  1. Extract the archive"
echo "  2. Copy files back to printer via SCP"
echo "  3. Restart Klipper and Moonraker"
echo ""
