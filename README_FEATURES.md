# K2 Plus Hub - Feature Overview

## 🚀 Latest Updates (v1.1.0)

### 🔔 Multi-Channel Notification System
Erhalte Benachrichtigungen über verschiedene Kanäle:

- **Telegram**: Instant Notifications direkt aufs Smartphone
- **Discord**: Webhooks für Team-Channels
- **Pushover**: Mobile Push-Benachrichtigungen mit Prioritäten

**Konfiguration:**
```env
# Telegram
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_IDS=chat_id1,chat_id2

# Discord
DISCORD_WEBHOOK_URLS=webhook_url1,webhook_url2

# Pushover
PUSHOVER_API_TOKEN=your_api_token
PUSHOVER_USER_KEYS=user_key1,user_key2
```

**Benachrichtigungen werden automatisch gesendet bei:**
- Kritischen Temperatur-Anomalien
- Print-Abschluss/Fehler
- System-Alerts (hoch/kritisch)
- Automatischen Aktionen

---

### 🤖 Automatisches Aktions-System
Intelligente Reaktion auf Probleme ohne manuelles Eingreifen:

**Standard-Aktionen:**
1. **Critical Temperature**: Auto-Pause bei kritischen Temperaturabweichungen
2. **High Vibration**: Automatische Geschwindigkeitsreduktion auf 80%
3. **Critical Failure Detection**: Auto-Cancel bei schwerwiegenden Fehlern

**Features:**
- ✅ Cooldown-Perioden verhindern Spam-Aktionen
- ✅ Execution Limits (max. X Aktionen pro Stunde)
- ✅ Regel-basierte Engine - komplett anpassbar
- ✅ Action History für Audit-Trail

**Verfügbare Aktionen:**
- `PAUSE_PRINT` - Druck pausieren
- `CANCEL_PRINT` - Druck abbrechen
- `SET_TEMPERATURE` - Temperatur anpassen
- `ADJUST_SPEED` - Geschwindigkeit ändern (%)
- `ADJUST_FLOW` - Flow-Rate ändern (%)
- `TURN_OFF_HEATERS` - Heizungen abschalten
- `RUN_GCODE` - Beliebigen G-Code ausführen

---

### 📊 Print Statistics & Analytics
Umfassende Statistiken und Analysen:

**Printer-Statistiken:**
- Erfolgs-/Fehlerrate
- Gesamte Druckzeit
- Durchschnittliche Druckdauer
- Meist gedrucktes File
- Häufigste Fehlerursachen

**Globale Statistiken:**
- Multi-Printer Übersicht
- Stündliche Verteilung
- Vergleiche zwischen Druckern
- Material-Verbrauch

**Fehler-Analyse:**
- Fehler nach Typ und Severity
- Fehler pro Drucker
- Zeitliche Verteilung
- Trend-Erkennung

**API Endpoints:**
```
GET /statistics/printer/{printer_id}?days=30
GET /statistics/global?days=30
GET /statistics/failures?days=30
```

---

### 🧠 Intelligentes Monitoring (v1.0.0)

**Temperatur-Anomalie-Erkennung:**
- Z-Score basierte Erkennung
- Adaptive Baseline (rolling window)
- 4 Severity-Levels (low/medium/high/critical)
- Separate Überwachung für Extruder/Bed/Chamber

**Druckzeit-Vorhersage:**
- Echtzeit-Abweichungserkennung
- Mindest-Fortschritt für verlässliche Vorhersagen (10%)
- Progress-Clamping für Stabilität

**ML-basierte Fehler-Erkennung:**
- Isolation Forest Algorithmus
- 10 Features (Temps, Position, Speed, Flow)
- Automatisches Training mit letzten 1000 Samples
- Konsistente Feature-Dimensionen

**Vibrations-Analyse:**
- Beschleunigungs-Magnitude Tracking
- Robuste Baseline mit Median & Outlier-Removal
- Früherkennung mechanischer Probleme

---

### 🔧 Erweiterte Klipper-Integration

**Vollständiger API-Client:**
- Status & Temperatures
- G-Code Execution
- Print Control (Start/Pause/Resume/Cancel)
- Speed & Flow Multipliers
- Fan Control
- Position & Homing
- Bed Leveling & Z-Tilt
- PID Calibration
- File Management
- Print History
- System Info

---

### 💾 Datenverwaltung

**TimescaleDB Integration:**
- Hochperformante Zeit-Serien Datenbank
- Automatische Daten-Retention
- Optimierte Indizes
- Zwei Haupt-Tabellen:
  - `anomaly_alerts` - Alle erkannten Anomalien
  - `enhanced_printer_status` - Detaillierter Printer-Status

**Alert-Deduplizierung:**
- 60 Sekunden Cooldown zwischen identischen Alerts
- Verhindert Benachrichtigungs-Spam
- Smart Grouping nach Typ/Severity

---

### 🛡️ Robustheit & Fehlerbehandlung

**Exponential Backoff:**
- Intelligente Retry-Strategie bei Offline-Druckern
- Max 10 Versuche, dann Stop
- Backoff: 10s → 20s → 40s → ... → max 5min

**Database Pool Management:**
- Connection Pooling
- Health Checks vor DB-Operationen
- Graceful Degradation

**Feature Consistency:**
- Immer exakt 10 Features für ML-Modell
- Defaults für fehlende Werte
- Robuste gegen Null-Werte

---

## 📦 Installation & Konfiguration

### Basis-Setup:
```bash
# 1. Repository klonen
git clone https://github.com/your-username/k2plus-hub.git
cd k2plus-hub

# 2. .env erstellen
cp .env.example .env

# 3. Mindest-Konfiguration in .env:
POSTGRES_PASSWORD=your_secure_password
GRAFANA_ADMIN_PASSWORD=admin_password
MOONRAKER_HOST=192.168.1.100

# 4. Optional: Benachrichtigungen aktivieren
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_IDS=...

# 5. Starten
docker compose up -d
```

### Erweiterte Features aktivieren:
```bash
# Monitoring mit Anomalie-Erkennung und Benachrichtigungen
docker compose --profile monitoring up -d

# Mehrere Drucker
docker compose --profile printer2 --profile printer3 up -d
```

---

## 🌐 Zugangspunkte

- **Fluidd UI**: http://localhost:8080
- **Grafana Dashboards**: http://localhost:3000 (admin/your_password)
- **REST API**: http://localhost:8000/docs
- **WebUI Dashboard**: http://localhost:5000

---

## 📈 Roadmap

### ✅ Implementiert:
- [x] Multi-Printer Support
- [x] TimescaleDB Integration
- [x] Grafana Dashboards
- [x] REST API
- [x] Anomalie-Erkennung (ML)
- [x] Benachrichtigungs-System
- [x] Automatische Aktionen
- [x] Print Statistics

### 🔄 In Arbeit:
- [ ] Erweiterte WebUI mit Live-Updates
- [ ] Filament-Management
- [ ] Computer Vision (Spaghetti Detection)
- [ ] Mobile App

### 📋 Geplant:
- [ ] Cloud-Backup
- [ ] Print Queue Management
- [ ] Remote OTA Updates
- [ ] Predictive Maintenance
- [ ] Multi-User Management

---

## 📚 Dokumentation

Für detaillierte Dokumentation siehe:
- [API Documentation](http://localhost:8000/docs)
- [Grafana Dashboard Guide](./docs/GRAFANA.md)
- [Notification Setup](./docs/NOTIFICATIONS.md)
- [Action Rules](./docs/ACTIONS.md)

---

## 🤝 Contributing

Beiträge sind willkommen! Siehe [CONTRIBUTING.md](./CONTRIBUTING.md) für Details.

---

## 📄 Lizenz

MIT License - siehe [LICENSE](./LICENSE)

---

## 💡 Support

- **Issues**: https://github.com/your-username/k2plus-hub/issues
- **Discussions**: https://github.com/your-username/k2plus-hub/discussions
- **Discord**: [Join our community](#)
