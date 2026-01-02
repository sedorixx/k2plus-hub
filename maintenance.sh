#!/usr/bin/env bash
set -e

# K2 Plus Hub Maintenance Script
# Common maintenance tasks

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

show_help() {
    echo "K2 Plus Hub - Maintenance Script"
    echo ""
    echo "Usage: ./maintenance.sh <command>"
    echo ""
    echo "Commands:"
    echo "  status              Show container status"
    echo "  logs [service]      Show logs (optionally for specific service)"
    echo "  restart [service]   Restart all or specific service"
    echo "  stop                Stop all services"
    echo "  start               Start all services"
    echo "  update              Pull latest images and restart"
    echo "  backup              Backup database"
    echo "  compression         Enable TimescaleDB compression policies"
    echo "  db-stats            Show database statistics"
    echo "  clean               Remove old Docker images"
    echo ""
    echo "Examples:"
    echo "  ./maintenance.sh status"
    echo "  ./maintenance.sh logs k2-collector"
    echo "  ./maintenance.sh restart grafana"
}

case "${1:-}" in
    status)
        echo "📊 Container Status:"
        docker compose ps
        ;;
    
    logs)
        if [ -n "$2" ]; then
            echo "📜 Logs for $2:"
            docker compose logs -f "$2"
        else
            echo "📜 All logs:"
            docker compose logs -f
        fi
        ;;
    
    restart)
        if [ -n "$2" ]; then
            echo "🔄 Restarting $2..."
            docker compose restart "$2"
        else
            echo "🔄 Restarting all services..."
            docker compose restart
        fi
        echo "✅ Done"
        ;;
    
    stop)
        echo "🛑 Stopping all services..."
        docker compose down
        echo "✅ Stopped"
        ;;
    
    start)
        echo "🚀 Starting all services..."
        docker compose up -d
        echo "✅ Started"
        ;;
    
    update)
        echo "📥 Pulling latest images..."
        docker compose pull
        echo "🔨 Rebuilding and restarting..."
        docker compose up -d --build
        echo "✅ Updated"
        ;;
    
    backup)
        BACKUP_FILE="backup_$(date +%Y%m%d_%H%M%S).sql"
        echo "💾 Creating database backup: $BACKUP_FILE"
        docker compose exec -T timescaledb pg_dump -U k2hub k2hub > "$BACKUP_FILE"
        echo "✅ Backup created: $BACKUP_FILE"
        ;;
    
    compression)
        echo "🗜️ Enabling compression policies..."
        docker compose exec -T timescaledb psql -U k2hub -d k2hub < db/retention_policies.sql
        echo "✅ Compression policies enabled"
        ;;
    
    db-stats)
        echo "📊 Database Statistics:"
        echo ""
        echo "=== Table Sizes ==="
        docker compose exec timescaledb psql -U k2hub -d k2hub -c "
            SELECT 
                schemaname,
                tablename,
                pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size
            FROM pg_tables
            WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'timescaledb_information')
            ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC;
        "
        echo ""
        echo "=== Row Counts ==="
        docker compose exec timescaledb psql -U k2hub -d k2hub -c "
            SELECT 'jobs' as table, COUNT(*) as rows FROM jobs
            UNION ALL
            SELECT 'metrics', COUNT(*) FROM metrics
            UNION ALL
            SELECT 'events', COUNT(*) FROM events;
        "
        echo ""
        echo "=== Compression Status ==="
        docker compose exec timescaledb psql -U k2hub -d k2hub -c "
            SELECT * FROM timescaledb_information.compression_settings;
        " 2>/dev/null || echo "Compression not enabled. Run: ./maintenance.sh compression"
        ;;
    
    clean)
        echo "🧹 Cleaning up old Docker images..."
        docker image prune -f
        echo "✅ Cleaned"
        ;;
    
    help|--help|-h|"")
        show_help
        ;;
    
    *)
        echo "❌ Unknown command: $1"
        echo ""
        show_help
        exit 1
        ;;
esac
