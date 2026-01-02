#!/bin/bash
# Add a new printer to the K2 Plus Hub
# Usage: ./scripts/add_printer.sh <printer_name> <moonraker_host> [moonraker_port] [camera_host] [camera_port]

set -e

PRINTER_NAME="${1:?Printer name required}"
MOONRAKER_HOST="${2:?Moonraker host required}"
MOONRAKER_PORT="${3:-7125}"
CAMERA_HOST="${4:-$MOONRAKER_HOST}"
CAMERA_PORT="${5:-8000}"

# Load database credentials from .env
if [ ! -f .env ]; then
    echo "Error: .env file not found. Run from project root."
    exit 1
fi

source .env

echo "Adding printer: $PRINTER_NAME"
echo "  Moonraker: $MOONRAKER_HOST:$MOONRAKER_PORT"
echo "  Camera: $CAMERA_HOST:$CAMERA_PORT"
echo ""

# Insert into database
docker compose exec -T timescaledb psql -U "${POSTGRES_USER:-k2hub}" -d "${POSTGRES_DB:-k2hub}" <<EOF
INSERT INTO printers (printer_name, moonraker_host, moonraker_port, camera_host, camera_port, enabled)
VALUES ('$PRINTER_NAME', '$MOONRAKER_HOST', $MOONRAKER_PORT, '$CAMERA_HOST', $CAMERA_PORT, true)
ON CONFLICT (printer_name) 
DO UPDATE SET 
    moonraker_host = EXCLUDED.moonraker_host,
    moonraker_port = EXCLUDED.moonraker_port,
    camera_host = EXCLUDED.camera_host,
    camera_port = EXCLUDED.camera_port,
    enabled = EXCLUDED.enabled;

SELECT * FROM printers WHERE printer_name = '$PRINTER_NAME';
EOF

echo ""
echo "✅ Printer '$PRINTER_NAME' registered successfully!"
echo ""
echo "To activate this printer, add to your .env file:"
echo ""
echo "  PRINTER2_NAME=$PRINTER_NAME"
echo "  PRINTER2_MOONRAKER_HOST=$MOONRAKER_HOST"
echo "  PRINTER2_MOONRAKER_PORT=$MOONRAKER_PORT"
echo "  PRINTER2_CAMERA_HOST=$CAMERA_HOST"
echo "  PRINTER2_CAMERA_PORT=$CAMERA_PORT"
echo ""
echo "Then restart with profile:"
echo "  docker compose --profile printer2 up -d"
