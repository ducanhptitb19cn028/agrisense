# Node-RED Rule Engine Setup for AgriSense

This guide explains how to set up Node-RED as the rule engine on your Raspberry Pi for the AgriSense smart agriculture system.

## Architecture Overview

```
┌─────────────┐      MQTT       ┌─────────────┐      HTTP      ┌─────────────┐
│   ESP32     │ ───────────────▶│  Node-RED   │───────────────▶│   Django    │
│  Sensors    │                 │ Rule Engine │                │  Dashboard  │
└─────────────┘                 └─────────────┘                └─────────────┘
                                      │
                                      │ MQTT
                                      ▼
                                ┌─────────────┐
                                │  Actuators  │
                                │ (ESP32/GPIO)│
                                └─────────────┘
```

## Prerequisites

- Raspberry Pi 4 (2GB+ RAM recommended)
- Raspberry Pi OS (Bullseye or newer)
- Node.js 18+ and npm

## Installation

### 1. Install Node-RED

```bash
# Update system
sudo apt update && sudo apt upgrade -y

# Install Node-RED using the official script
bash <(curl -sL https://raw.githubusercontent.com/node-red/linux-installers/master/deb/update-nodejs-and-nodered)

# Enable Node-RED to start on boot
sudo systemctl enable nodered.service

# Start Node-RED
sudo systemctl start nodered.service
```

### 2. Install Mosquitto MQTT Broker

```bash
# Install Mosquitto
sudo apt install -y mosquitto mosquitto-clients

# Enable and start Mosquitto
sudo systemctl enable mosquitto
sudo systemctl start mosquitto

# Test MQTT (in two terminals)
# Terminal 1 - Subscribe:
mosquitto_sub -t "test/topic" -v

# Terminal 2 - Publish:
mosquitto_pub -t "test/topic" -m "Hello MQTT"
```

### 3. Configure Mosquitto (Optional - for remote access)

Edit `/etc/mosquitto/mosquitto.conf`:

```conf
# Allow connections from any IP
listener 1883 0.0.0.0

# Allow anonymous connections (for development)
allow_anonymous true

# Or use password authentication
# password_file /etc/mosquitto/passwd
```

Restart Mosquitto:
```bash
sudo systemctl restart mosquitto
```

### 4. Install Required Node-RED Nodes

Access Node-RED at `http://<raspberry-pi-ip>:1880`

Install via Palette Manager (Menu → Manage Palette → Install):
- `node-red-contrib-mqtt-broker` (if not already included)
- `node-red-dashboard` (optional - for local dashboard)

Or via command line:
```bash
cd ~/.node-red
npm install node-red-dashboard
sudo systemctl restart nodered
```

## Import AgriSense Flows

### Method 1: Import via UI

1. Open Node-RED: `http://<raspberry-pi-ip>:1880`
2. Click Menu (☰) → Import
3. Copy contents of `nodered/flows.json`
4. Paste and click Import
5. Click Deploy

### Method 2: Direct File Copy

```bash
# Copy flows to Node-RED
cp agrisense/nodered/flows.json ~/.node-red/flows.json

# Restart Node-RED
sudo systemctl restart nodered
```

## Flow Description

### Sensor Data Processing
```
MQTT In (sensors/data) → Parse & Validate → Rule Evaluation → Actions
```

### Rule Nodes

| Rule | Trigger | Action |
|------|---------|--------|
| 🌡️ Temperature High | > 30°C | Turn ON ventilation |
| 🌡️ Temperature Low | < 15°C | Turn ON heater |
| 💧 Humidity High | > 85% | Turn ON ventilation |
| 🌱 Soil Dry | < 30% | Turn ON irrigation |
| 🌱 Soil Wet | > 70% | Turn OFF irrigation |

### Configurable Thresholds

Default thresholds are set on Node-RED startup. To change:

1. Find the "Set Thresholds" inject node
2. Edit the JSON payload:
```json
{
    "temp_high": 30,
    "temp_low": 15,
    "humidity_high": 85,
    "humidity_low": 40,
    "soil_low": 30,
    "soil_high": 70
}
```
3. Deploy and click the inject button

## MQTT Topic Structure

### Sensor Topics (ESP32 → Node-RED)

**Topic:** `agrisense/sensors/data`
```json
{
    "node_id": "ESP32-001",
    "node_name": "Greenhouse Sensor 1",
    "location": "Zone A",
    "data": {
        "temperature": 25.5,
        "humidity": 65.0,
        "soil_moisture": 45.0
    },
    "meta": {
        "rssi": -45,
        "ip": "192.168.1.50",
        "uptime": 3600
    }
}
```

**Topic:** `agrisense/sensors/status`
```json
{
    "node_id": "ESP32-001",
    "status": "online",
    "ip": "192.168.1.50",
    "rssi": -45
}
```

### Actuator Topics (Node-RED → ESP32/GPIO)

**Topic:** `agrisense/actuators/cmd`
```json
{
    "actuator": "irrigation",
    "action": "ON",
    "power_level": 100,
    "reason": "Soil moisture 25% below 30%",
    "triggered_by": "soil_moisture_rule"
}
```

**Topic:** `agrisense/actuators/status`
```json
{
    "actuator_id": "irrigation-001",
    "is_active": true,
    "power_level": 100,
    "timestamp": "2024-01-15T10:30:00Z"
}
```

## Actuator Control with GPIO

If controlling actuators directly from Raspberry Pi GPIO:

### Install GPIO Nodes
```bash
cd ~/.node-red
npm install node-red-node-pi-gpio
sudo systemctl restart nodered
```

### Example GPIO Flow

```
[MQTT actuator/cmd] → [Function: Map Actuator] → [GPIO Out]
```

Function to map actuator to GPIO:
```javascript
const actuatorPins = {
    'irrigation': 17,
    'ventilation': 27,
    'lighting': 22,
    'heater': 23
};

const pin = actuatorPins[msg.payload.actuator];
if (pin) {
    msg.payload = msg.payload.action === 'ON' ? 1 : 0;
    msg.topic = pin;
    return msg;
}
return null;
```

## Django Integration

Node-RED forwards all sensor data to Django for storage and dashboard display.

### Configure Django URL

In Node-RED, find the "Forward to Django" HTTP Request node and update the URL:

```
http://localhost:8000/api/ingest/
```

If Django runs on a different machine:
```
http://<django-ip>:8000/api/ingest/
```

### Test the Integration

```bash
# Publish test sensor data
mosquitto_pub -t "agrisense/sensors/data" -m '{
    "node_id": "ESP32-001",
    "data": {
        "temperature": 28.5,
        "humidity": 55.0,
        "soil_moisture": 35.0
    }
}'
```

Check:
1. Node-RED debug panel shows the message
2. Django dashboard shows the new reading
3. If soil_moisture < 30, check if irrigation command was sent

## Monitoring & Debugging

### View Node-RED Logs
```bash
# Live logs
journalctl -u nodered -f

# Recent logs
journalctl -u nodered --since "1 hour ago"
```

### Monitor MQTT Traffic
```bash
# Subscribe to all AgriSense topics
mosquitto_sub -t "agrisense/#" -v
```

### Check Node-RED Status
```bash
sudo systemctl status nodered
```

## Production Considerations

### 1. Secure MQTT

Edit `/etc/mosquitto/mosquitto.conf`:
```conf
# Disable anonymous access
allow_anonymous false

# Require password
password_file /etc/mosquitto/passwd

# Enable TLS (optional)
listener 8883
cafile /etc/mosquitto/ca.crt
certfile /etc/mosquitto/server.crt
keyfile /etc/mosquitto/server.key
```

Create password file:
```bash
sudo mosquitto_passwd -c /etc/mosquitto/passwd agrisense
sudo systemctl restart mosquitto
```

### 2. Secure Node-RED

Edit `~/.node-red/settings.js`:
```javascript
adminAuth: {
    type: "credentials",
    users: [{
        username: "admin",
        password: "$2b$08$...", // bcrypt hash
        permissions: "*"
    }]
}
```

Generate password hash:
```bash
node -e "console.log(require('bcryptjs').hashSync('your-password', 8));"
```

### 3. Enable HTTPS for Node-RED

```javascript
// In settings.js
https: {
    key: fs.readFileSync('/path/to/privkey.pem'),
    cert: fs.readFileSync('/path/to/cert.pem')
}
```

## Troubleshooting

### Node-RED won't start
```bash
# Check for errors
journalctl -u nodered -e

# Reset Node-RED
rm ~/.node-red/flows.json
sudo systemctl restart nodered
```

### MQTT connection failed
```bash
# Check Mosquitto is running
sudo systemctl status mosquitto

# Check port is open
netstat -tlnp | grep 1883

# Test local connection
mosquitto_pub -t "test" -m "hello" -d
```

### Django not receiving data
```bash
# Check Django is running
curl http://localhost:8000/api/stats/

# Check Node-RED HTTP node configuration
# Ensure URL matches Django's API endpoint
```

## Additional Resources

- [Node-RED Documentation](https://nodered.org/docs/)
- [Mosquitto Documentation](https://mosquitto.org/documentation/)
- [Raspberry Pi GPIO](https://www.raspberrypi.org/documentation/usage/gpio/)
