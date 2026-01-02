#!/usr/bin/env bash
set -e

# K2 Plus Hub Setup Script
# This script helps with initial setup and configuration

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "========================================="
echo "   K2 Plus Hub - Setup"
echo "========================================="
echo ""

# Check if Docker is running
if ! docker info >/dev/null 2>&1; then
    echo "❌ Error: Docker is not running!"
    echo "   Please start Docker Desktop and try again."
    exit 1
fi
echo "✅ Docker is running"

# Check if .env exists
if [ ! -f ".env" ]; then
    echo ""
    echo "📝 Creating .env file..."
    cp .env.example .env
    echo "✅ .env file created"
    echo ""
    echo "⚠️  Please edit .env and set at least:"
    echo "   - MOONRAKER_HOST (your printer IP)"
    echo "   - POSTGRES_PASSWORD (secure password)"
    echo "   - GRAFANA_ADMIN_PASSWORD (secure password)"
    echo ""
    read -p "Press Enter to continue after editing .env..."
else
    echo "✅ .env file exists"
fi

# Validate .env
echo ""
echo "🔍 Validating configuration..."

if grep -q "POSTGRES_PASSWORD=change-me" .env 2>/dev/null; then
    echo "⚠️  Warning: POSTGRES_PASSWORD is still set to default!"
fi

if grep -q "GRAFANA_ADMIN_PASSWORD=change-me" .env 2>/dev/null; then
    echo "⚠️  Warning: GRAFANA_ADMIN_PASSWORD is still set to default!"
fi

# Start services
echo ""
echo "🚀 Starting Docker Compose stack..."
docker compose up -d --build

# Wait for services to be healthy
echo ""
echo "⏳ Waiting for services to be ready..."
sleep 5

# Check service status
echo ""
echo "📊 Service Status:"
docker compose ps

# Show logs
echo ""
echo "📜 Recent logs:"
docker compose logs --tail=10 k2-collector

echo ""
echo "========================================="
echo "   Setup Complete!"
echo "========================================="
echo ""
echo "🌐 Access URLs:"
echo "   Fluidd:  http://localhost:8080"
echo "   Grafana: http://localhost:3000"
echo "            Login: admin / <your-password>"
echo ""
echo "📊 Dashboards in Grafana:"
echo "   - Overview (recommended start)"
echo "   - Temperatures"
echo "   - Print Progress"
echo "   - System & Fans"
echo "   - Events"
echo ""
echo "📝 Next steps:"
echo "   1. Configure Fluidd to use: http://localhost:8080/moonraker"
echo "   2. Check if collector connects: docker compose logs -f k2-collector"
echo "   3. Enable retention policies (optional): see README.md"
echo ""
echo "❓ Troubleshooting:"
echo "   - View logs: docker compose logs -f"
echo "   - Restart:   docker compose restart"
echo "   - Stop:      docker compose down"
echo ""
