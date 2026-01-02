# K2 Plus Hub - Neue Features (2026-01-02)

## 🎉 Übersicht

Das K2 Plus Hub System wurde um drei leistungsstarke Features erweitert:

1. **REST API** - Programmatischer Zugriff auf alle Funktionen
2. **Automatische Timelapse-Generierung** - Videos werden bei Job-Ende automatisch erstellt
3. **Multi-Printer Support** - Mehrere Drucker gleichzeitig überwachen

---

## 1️⃣ REST API

### Features
- FastAPI-basierte REST API auf Port 8000
- Vollständige CRUD-Operationen für Drucker, Jobs, Metriken, Snapshots
- Automatische OpenAPI-Dokumentation (Swagger UI)
- CORS-Support für Frontend-Integrationen

### Endpoints

#### Drucker-Management
```
GET  /api/v1/printers                           # Liste aller Drucker
GET  /api/v1/printers/{printer}/status          # Aktueller Drucker-Status
```

#### Jobs & Historie
```
GET  /api/v1/printers/{printer}/jobs            # Job-Historie (mit Filtern)
GET  /api/v1/printers/{printer}/jobs/{job_id}   # Einzelner Job
```

#### Metriken & Telemetrie
```
GET  /api/v1/printers/{printer}/metrics         # Metriken (mit Filtern)
```

#### Snapshots & Timelapses
```
GET  /api/v1/printers/{printer}/snapshots       # Liste der Snapshots
GET  /api/v1/snapshots/{printer}/{filename}     # Snapshot herunterladen
GET  /api/v1/printers/{printer}/timelapses      # Timelapse-Videos
GET  /api/v1/timelapses/{printer}/{job_id}      # Timelapse herunterladen
POST /api/v1/printers/{printer}/timelapse/{job_id}  # Manuell generieren
```

### Verwendung

#### Swagger UI
```
http://localhost:8000/docs
```

#### Beispiel: Drucker-Status abrufen
```bash
curl http://localhost:8000/api/v1/printers/k2plus/status
```

#### Beispiel: Jobs mit Status-Filter
```bash
curl "http://localhost:8000/api/v1/printers/k2plus/jobs?status=complete&limit=10"
```

#### Beispiel: Timelapse herunterladen
```bash
curl -O http://localhost:8000/api/v1/timelapses/k2plus/{job_id}
```

### Integration in eigene Anwendungen

**Python:**
```python
import requests

response = requests.get("http://localhost:8000/api/v1/printers/k2plus/status")
data = response.json()
print(f"Current state: {data['current_state']}")
print(f"Temperature: {data['temperatures']['extruder']}°C")
```

**JavaScript:**
```javascript
fetch('http://localhost:8000/api/v1/printers/k2plus/status')
  .then(response => response.json())
  .then(data => {
    console.log(`State: ${data.current_state}`);
    console.log(`Progress: ${data.progress}%`);
  });
```

---

## 2️⃣ Automatische Timelapse-Generierung

### Features
- Automatische MP4-Generierung bei Job-Ende (complete, cancelled, error)
- ffmpeg-basierte Konvertierung mit H.264-Codec
- 30 FPS, optimiert für Streaming (faststart)
- Tracking in Datenbank (timelapse_videos Tabelle)
- Fehlerbehandlung und Status-Reporting

### Wie es funktioniert

1. **Snapshot-Erfassung während des Drucks**
   - Camera-Service speichert alle 30s Snapshots in job-spezifische Ordner
   - Pfad: `/snapshots/timelapse/{job_id}/`

2. **Automatische Generierung**
   - Camera-Service überwacht die Jobs-Tabelle alle 30 Sekunden
   - Bei beendeten Jobs (≥10 Frames) wird automatisch ein Timelapse generiert
   - Video wird als `timelapse.mp4` im Job-Ordner gespeichert

3. **Manuelle Generierung**
   - Via REST API: `POST /api/v1/printers/{printer}/timelapse/{job_id}`
   - Oder direkter Aufruf des Timelapse-Generator-Scripts

### Video-Spezifikationen
- **Codec:** H.264 (libx264)
- **Framerate:** 30 FPS
- **Preset:** Medium (Balance zwischen Qualität und Geschwindigkeit)
- **CRF:** 23 (gute Qualität)
- **Format:** MP4 mit FastStart-Flag

### Zugriff auf Timelapses

**Via REST API:**
```bash
# Liste aller Timelapses
curl http://localhost:8000/api/v1/printers/k2plus/timelapses

# Video herunterladen
curl -O http://localhost:8000/api/v1/timelapses/k2plus/{job_id}
```

**Direkter Dateizugriff:**
```
/snapshots/timelapse/{job_id}/timelapse.mp4
```

### Datenbank-Tracking
```sql
SELECT * FROM timelapse_videos WHERE printer = 'k2plus';
```

Felder:
- `status`: generating, completed, failed
- `frame_count`: Anzahl der Bilder
- `duration_sec`: Video-Länge
- `file_size_bytes`: Dateigröße
- `error_message`: Bei Fehlern

---

## 3️⃣ Multi-Printer Support

### Features
- Beliebig viele Drucker gleichzeitig überwachen
- Docker Compose Profile-basierte Aktivierung
- Separate Collector- und Camera-Services pro Drucker
- Gemeinsame Datenbank für alle Drucker
- Drucker-Verwaltung via Datenbank und Script

### Architektur

**Dienste pro Drucker:**
- `k2-collector` + `camera` (Drucker 1, immer aktiv)
- `k2-collector-printer2` + `camera-printer2` (Drucker 2, via Profile)
- `k2-collector-printer3` + `camera-printer3` (Drucker 3, via Profile)

### Setup: Zweiten Drucker hinzufügen

#### 1. Drucker registrieren
```bash
./scripts/add_printer.sh k2plus-2 192.168.178.84 7125 192.168.178.84 8000
```

#### 2. .env konfigurieren
```bash
# .env erweitern
PRINTER2_NAME=k2plus-2
PRINTER2_MOONRAKER_HOST=192.168.178.84
PRINTER2_MOONRAKER_PORT=7125
PRINTER2_CAMERA_HOST=192.168.178.84
PRINTER2_CAMERA_PORT=8000
```

#### 3. Mit Profile starten
```bash
docker compose --profile printer2 up -d
```

### Setup: Dritten Drucker hinzufügen

```bash
# Registrieren
./scripts/add_printer.sh k2plus-3 192.168.178.85

# .env
PRINTER3_NAME=k2plus-3
PRINTER3_MOONRAKER_HOST=192.168.178.85
PRINTER3_MOONRAKER_PORT=7125

# Starten (mit printer2 und printer3)
docker compose --profile printer2 --profile printer3 up -d
```

### Verwaltung

**Alle Drucker anzeigen:**
```bash
curl http://localhost:8000/api/v1/printers
```

**Drucker-spezifische Daten:**
```bash
# Status
curl http://localhost:8000/api/v1/printers/k2plus-2/status

# Jobs
curl http://localhost:8000/api/v1/printers/k2plus-2/jobs

# Timelapses
curl http://localhost:8000/api/v1/printers/k2plus-2/timelapses
```

**Services verwalten:**
```bash
# Nur Drucker 2 neustarten
docker compose restart k2-collector-printer2 camera-printer2

# Logs von Drucker 2
docker compose logs -f k2-collector-printer2

# Drucker 2 stoppen (nur die Profile-Services)
docker compose --profile printer2 down
```

### Datenmodell

**printers Tabelle:**
```sql
CREATE TABLE printers (
  printer_name     TEXT PRIMARY KEY,
  moonraker_host   TEXT NOT NULL,
  moonraker_port   INT  NOT NULL DEFAULT 7125,
  camera_host      TEXT NULL,
  camera_port      INT  NULL DEFAULT 8000,
  enabled          BOOLEAN NOT NULL DEFAULT true,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  metadata         JSONB NOT NULL DEFAULT '{}'::jsonb
);
```

Alle anderen Tabellen (jobs, metrics, events, timelapse_videos) haben eine `printer` Spalte für Multi-Printer-Zuordnung.

---

## 🚀 Migration & Upgrade

### Von Single-Printer zu Multi-Printer

Keine Breaking Changes! Das System ist vollständig rückwärtskompatibel.

**Bestehende Installation:**
```bash
# Alte ENV-Variablen funktionieren weiterhin
PRINTER_NAME=k2plus
MOONRAKER_HOST=192.168.178.83
```

**Optional: Auf neue Variablen umstellen:**
```bash
# Explizite Printer1-Konfiguration
PRINTER1_NAME=k2plus
PRINTER1_MOONRAKER_HOST=192.168.178.83
PRINTER1_MOONRAKER_PORT=7125
```

### Services neu bauen

```bash
# Nach Updates alle Services neu bauen
docker compose down
docker compose build --no-cache
docker compose up -d
```

---

## 📊 Monitoring & Debugging

### Logs

```bash
# API Service
docker compose logs -f api

# Camera Service (Timelapse-Generierung)
docker compose logs -f camera

# Collector (bestimmter Drucker)
docker compose logs -f k2-collector-printer2
```

### Datenbank-Abfragen

```bash
# In TimescaleDB einloggen
docker compose exec timescaledb psql -U k2hub -d k2hub

# Alle Drucker
SELECT * FROM printers;

# Timelapse-Status
SELECT printer, status, COUNT(*) 
FROM timelapse_videos 
GROUP BY printer, status;

# Jobs pro Drucker
SELECT printer, status, COUNT(*) 
FROM jobs 
GROUP BY printer, status;
```

### Health Checks

```bash
# API Health
curl http://localhost:8000/health

# Web-UI Health
curl http://localhost:5001/health
```

---

## 🔧 Troubleshooting

### Timelapse wird nicht generiert

**Problem:** Job beendet, aber kein Video
```bash
# Logs prüfen
docker compose logs camera | grep timelapse

# Frames prüfen
ls /var/lib/docker/volumes/k2plus-hub_snapshots_data/_data/timelapse/{job_id}/

# Manuell triggern
curl -X POST http://localhost:8000/api/v1/printers/k2plus/timelapse/{job_id}
```

### Multi-Printer Service startet nicht

**Problem:** Profile-Service wird nicht erkannt
```bash
# Profile explizit angeben
docker compose --profile printer2 up -d k2-collector-printer2 camera-printer2

# ENV-Variablen prüfen
docker compose --profile printer2 config | grep PRINTER2
```

### API gibt 404

**Problem:** Drucker nicht in Datenbank
```bash
# Drucker registrieren
./scripts/add_printer.sh k2plus 192.168.178.83

# Oder manuell in DB
docker compose exec timescaledb psql -U k2hub -d k2hub -c \
  "INSERT INTO printers (printer_name, moonraker_host, moonraker_port) \
   VALUES ('k2plus', '192.168.178.83', 7125)"
```

---

## 📝 Best Practices

### Snapshots & Speicherplatz
- Camera-Service löscht automatisch Snapshots älter als 7 Tage
- Timelapses bleiben erhalten
- Bei Platzmangel: Alte Timelapse-Ordner manuell löschen

### Performance bei vielen Druckern
- Max. 3-5 Drucker pro Mini-PC empfohlen
- SAMPLE_INTERVAL_SEC erhöhen (z.B. 5s statt 1s)
- SNAPSHOT_INTERVAL_SEC anpassen

### Backups
```bash
# Datenbank-Backup
docker compose exec timescaledb pg_dump -U k2hub k2hub > backup.sql

# Snapshots/Timelapses
tar -czf snapshots_backup.tar.gz /var/lib/docker/volumes/k2plus-hub_snapshots_data/
```

---

## 🎯 Nächste Schritte

1. **API testen:** http://localhost:8000/docs
2. **Zweiten Drucker hinzufügen:** `./scripts/add_printer.sh`
3. **Timelapses checken:** http://localhost:8000/api/v1/printers/k2plus/timelapses
4. **Grafana Multi-Printer Dashboard** (zukünftig)
5. **Home Assistant Integration** (zukünftig)

---

## 🙏 Support

Bei Fragen oder Problemen:
- Logs prüfen: `docker compose logs -f`
- Health-Check: `curl http://localhost:8000/health`
- Database: `docker compose exec timescaledb psql -U k2hub -d k2hub`
