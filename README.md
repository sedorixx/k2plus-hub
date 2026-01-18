# K2 Plus Hub

Ein Data-Hub und Monitoring-System für den **Creality K2 Plus** 3D-Drucker. Sammelt Telemetrie-Daten von Moonraker, speichert sie in TimescaleDB und visualisiert sie mit Grafana.

## Features

- 🖨️ **Fluidd UI** hinter lokalem Gateway (keine CORS-Probleme)
- 📊 **TimescaleDB** für effiziente Zeitreihen-Speicherung
- 📈 **Grafana Dashboards** für Monitoring und Analyse
  - Temperaturen (Extruder, Bed, Chamber, MCU)
  - Print Progress (Status, Fortschritt, Filament)
  - System & Fans (PWM, Lüfter, Geschwindigkeit)
  - Event Log (Historie, State Changes)
- 🔄 **Automatische Datenkompression** (7 Tage) und Retention (90 Tage)
- 🌐 **Remote Access** via LogMeIn Hamachi (optional)
- 🐳 **Docker Compose** für einfache Bereitstellung

## Architektur

```
┌─────────────────┐
│  Creality K2+   │
│   Moonraker     │◄─────┐
└─────────────────┘      │
                         │
┌────────────────────────┴────────────────────┐
│              K2 Plus Hub                    │
│                                             │
│  ┌──────────┐  ┌────────────┐  ┌────────┐ │
│  │  Caddy   │─▶│   Fluidd   │  │Grafana │ │
│  │ Gateway  │  └────────────┘  └───┬────┘ │
│  └────┬─────┘                      │      │
│       │         ┌────────────┐     │      │
│       └────────▶│ Moonraker  │     │      │
│                 │  Collector │─────┤      │
│                 └─────┬──────┘     │      │
│                       │            │      │
│                 ┌─────▼────────────▼────┐ │
│                 │    TimescaleDB        │ │
│                 │  (Postgres + Time)    │ │
│                 └───────────────────────┘ │
└─────────────────────────────────────────────┘
```

## Voraussetzungen

- Docker & Docker Compose
- Creality K2 Plus mit aktiviertem Moonraker
- Drucker und Hub-Host im gleichen Netzwerk

## Setup

### Schnellstart (empfohlen)

Das Setup-Skript führt dich durch die Einrichtung:

```bash
./setup.sh
```

Das Skript:
1. Prüft ob Docker läuft
2. Erstellt `.env` aus `.env.example`
3. Startet alle Container
4. Zeigt Status und Zugriffs-URLs

### Manuelle Einrichtung

#### 1. Umgebungsvariablen konfigurieren

```bash
cp .env.example .env
```

Mindestens diese Werte anpassen:

```env
# Drucker IP-Adresse
MOONRAKER_HOST=192.168.178.83

# Sichere Passwörter setzen
POSTGRES_PASSWORD=dein-sicheres-passwort
GRAFANA_ADMIN_PASSWORD=dein-admin-passwort
```

#### 2. System starten

```bash
docker compose up -d
```

#### 3. Status prüfen

```bash
docker compose ps
docker compose logs -f k2-collector
```

## Zugriff

### Lokal

- **Fluidd**: http://localhost:8080
- **Grafana**: http://localhost:3000
  - Login: `admin` / (dein GRAFANA_ADMIN_PASSWORD)
- **TimescaleDB**: localhost:5432

### Remote (VPN / Tunnel)

Empfohlen (privat, ohne Port-Forwarding): **Tailscale** oder **ZeroTier** auf dem Host installieren.
Dann sind die Dienste über die VPN-IP erreichbar:

- Fluidd: `http://<vpn-ip>:8080`
- Grafana: `http://<vpn-ip>:3000`
- API: `http://<vpn-ip>:8000`
- Web-UI: `http://<vpn-ip>:5001`

Alternative (öffentliches HTTPS URL): **Cloudflare Tunnel** (mit Cloudflare Access absichern).

## Fluidd Konfiguration

Im Fluidd UI den Moonraker-Endpoint konfigurieren:

- **Moonraker URL**: `http://localhost:8080/moonraker`

Dies nutzt den Caddy Proxy und vermeidet CORS-Probleme.

## Grafana Dashboards

Nach dem Start sind folgende Dashboards verfügbar (im Ordner "K2 Plus"):

### 1. Overview (Empfohlen als Start)
- Printer Status auf einen Blick
- Progress Gauge
- Live Temperaturen (Extruder, Bed, Chamber)
- Aktueller Print (Dateiname, Dauer, Filament)
- Temperature Trends
- Letzte Print Jobs

### 2. Temperatures
- Extruder/Bed/Chamber/MCU Temperaturen
- Aktuelle und Ziel-Temperaturen
- 5s Refresh

### 3. Print Progress
- Print Status & Progress Gauge
- Aktueller Dateiname
- Druckdauer & Filamentverbrauch
- Liste der letzten Print Jobs

### 4. System & Fans
- PWM Outputs (Lüfter)
- Fan Speed (RPM)
- Motion/Velocity
- CPU/Memory Stats

### 5. Events
- Event Log (letzte 200 Events)
- Event Type Distribution
- Events Over Time

## Datenbank-Wartung

### Retention & Compression aktivieren

Nach dem ersten Start (wenn Daten vorhanden sind):

```bash
docker compose exec timescaledb psql -U k2hub -d k2hub -f /docker-entrypoint-initdb.d/retention_policies.sql
```

Oder manuell mit der Datei `db/retention_policies.sql`:

```bash
docker compose exec -T timescaledb psql -U k2hub -d k2hub < db/retention_policies.sql
```

Dies aktiviert:
- **Compression**: Daten älter als 7 Tage werden komprimiert
- **Retention**: Rohdaten älter als 90 Tage werden gelöscht

### Compression Stats anzeigen

```bash
docker compose exec timescaledb psql -U k2hub -d k2hub -c "SELECT * FROM timescaledb_information.compression_settings;"
```

## Troubleshooting

### Collector kann sich nicht verbinden

```
connection error: ConnectionRefusedError(111, "Connect call failed...")
```

**Lösung:**
1. Drucker eingeschaltet und im Netzwerk?
2. Moonraker-IP korrekt in `.env`?
3. Vom Hub-Host aus erreichbar? `ping <MOONRAKER_HOST>`

```bash
# IP in .env anpassen, dann Collector neu starten
docker compose restart k2-collector
```

### Grafana zeigt keine Daten

1. Collector läuft und sammelt Daten?
   ```bash
   docker compose logs -f k2-collector
   ```

2. Datenbank hat Daten?
   ```bash
   docker compose exec timescaledb psql -U k2hub -d k2hub -c "SELECT COUNT(*) FROM metrics;"
   ```

3. Datasource in Grafana korrekt?
   - Settings → Data Sources → "K2 Timescale"

### Dashboards nicht sichtbar

```bash
docker compose restart grafana
```

Dashboards sollten automatisch im Ordner "K2 Plus" erscheinen.

## Wartung

### Logs anzeigen

```bash
# Alle Container
docker compose logs -f

# Nur Collector
docker compose logs -f k2-collector

# Nur Grafana
docker compose logs -f grafana
```

### Container neu starten

```bash
# Alle
docker compose restart

# Einzelner Container
docker compose restart k2-collector
```

### System stoppen

```bash
docker compose down
```

### Alles löschen (inkl. Daten!)

```bash
docker compose down -v
```

## Projekt-Struktur

```
k2plus-hub/
├── compose.yaml              # Docker Compose Stack
├── .env                      # Konfiguration (nicht in Git!)
├── .env.example             # Konfigurationsvorlage
├── caddy/
│   └── Caddyfile            # Gateway/Proxy Config
├── collector/
│   ├── Dockerfile           # Collector Container
│   ├── main.py              # Python Collector
│   └── requirements.txt     # Python Dependencies
├── db/
│   ├── init.sql             # DB Schema (auto-run)
│   └── retention_policies.sql  # Optional: Compression/Retention
├── grafana/
│   └── provisioning/
│       ├── datasources/
│       │   └── datasource.yaml    # TimescaleDB Datasource
│       └── dashboards/
│           ├── provider.yaml      # Dashboard Provider
│           ├── temperatures.json  # Temperaturen Dashboard
│           ├── print-progress.json # Print Progress Dashboard
│           ├── system-fans.json    # System & Fans Dashboard
│           └── events.json         # Events Dashboard
├── NOTES.txt                # Projektnotizen (DE)
└── README.md               # Diese Datei
```

## Datenmodell

### Tabellen

**jobs** (Print Jobs)
- `job_id` (UUID): Eindeutige Job-ID
- `printer` (TEXT): Druckername
- `start_time` (TIMESTAMPTZ): Startzeit
- `end_time` (TIMESTAMPTZ): Endzeit (NULL wenn laufend)
- `status` (TEXT): printing, complete, cancelled, error
- `filename` (TEXT): G-Code Dateiname
- `metadata` (JSONB): Zusätzliche Metadaten

**metrics** (Hypertable, Zeitreihen)
- `time` (TIMESTAMPTZ): Zeitstempel
- `printer` (TEXT): Druckername
- `job_id` (UUID): Zugehöriger Job (optional)
- `metric` (TEXT): Metrik-Name (z.B. `extruder.temperature`)
- `value` (DOUBLE): Numerischer Wert
- `tags` (JSONB): Tags/Labels

**events** (Hypertable, Event-Log)
- `time` (TIMESTAMPTZ): Zeitstempel
- `printer` (TEXT): Druckername
- `job_id` (UUID): Zugehöriger Job (optional)
- `event_type` (TEXT): Event-Typ (z.B. `print_state_changed`)
- `payload` (JSONB): Event-Daten

## Collector-Konfiguration

Der Collector sammelt Daten von Moonraker WebSocket und schreibt sie in TimescaleDB.

**Umgebungsvariablen:**

- `PRINTER_NAME`: Name des Druckers (default: `k2plus`)
- `MOONRAKER_HOST`: Drucker IP/Hostname (erforderlich)
- `MOONRAKER_PORT`: Moonraker Port (default: `7125`)
- `SAMPLE_INTERVAL_SEC`: Metrik-Intervall (default: `1`)
- `SNAPSHOT_INTERVAL_SEC`: Snapshot-Intervall (default: `10`)
- `DATABASE_URL`: PostgreSQL Connection String (auto)

## Nächste Erweiterungen

- [ ] Kamera-Integration (WebRTC/Snapshots)
- [ ] Home Assistant Integration
- [ ] Node-RED für Automatisierung
- [ ] E-Mail/Push-Benachrichtigungen bei Fehlern
- [ ] Filament-Tracking mit CFS-Daten

## Lizenz

Dieses Projekt ist für den persönlichen Gebrauch. Siehe einzelne Komponenten für ihre jeweiligen Lizenzen.

## Credits

- [Fluidd](https://github.com/fluidd-core/fluidd) - Modern web interface for Klipper
- [Moonraker](https://github.com/Arksine/moonraker) - API Server for Klipper
- [TimescaleDB](https://www.timescale.com/) - Time-series database
- [Grafana](https://grafana.com/) - Analytics & monitoring platform
- [Caddy](https://caddyserver.com/) - Fast, modern web server
