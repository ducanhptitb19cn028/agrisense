# AgriSense - Smart Agriculture System

<div align="center">

![AgriSense Logo](https://img.shields.io/badge/🌱-AgriSense-green?style=for-the-badge)

**IoT-based Smart Agriculture Monitoring & Control System**

[![Django](https://img.shields.io/badge/Django-6.0-green?style=flat-square&logo=django)](https://djangoproject.com)
[![Node-RED](https://img.shields.io/badge/Node--RED-Rule%20Engine-red?style=flat-square&logo=nodered)](https://nodered.org)
[![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-Compatible-red?style=flat-square&logo=raspberrypi)](https://raspberrypi.org)
[![MQTT](https://img.shields.io/badge/MQTT-Enabled-purple?style=flat-square)](https://mqtt.org)

</div>

---

## 📖 Overview

AgriSense is an innovative IoT-based smart agriculture system designed to monitor and manage environmental conditions to optimize plant growth. The system utilizes:

- **ESP32 sensor nodes** with AHT20 sensors for accurate temperature/humidity readings
- **Node-RED** as the rule engine for real-time automation
- **Django** web dashboard for monitoring and manual control
- **MQTT** for lightweight IoT communication

### Monitored Parameters
- 🌡️ **Temperature & Humidity** (AHT20 sensor)
- 💧 **Soil Moisture** (Capacitive sensor)
- 🌬️ **Air Quality (VOC/CO₂)** (Optional)
- ☀️ **Light Intensity** (Optional)

## 🏗️ System Architecture

```
┌─────────────────┐                    ┌─────────────────┐
│   ESP32 Nodes   │                    │   ESP32 Nodes   │
│  (AHT20 Sensor) │                    │   (Actuators)   │
└────────┬────────┘                    └────────▲────────┘
         │ MQTT                                 │ MQTT
         ▼                                      │
┌────────────────────────────────────────────────────────┐
│                    Raspberry Pi                         │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────┐ │
│  │  Mosquitto   │◄──►│   Node-RED   │◄──►│  Django  │ │
│  │ MQTT Broker  │    │ Rule Engine  │    │Dashboard │ │
│  └──────────────┘    └──────────────┘    └──────────┘ │
└────────────────────────────────────────────────────────┘
                              │
                              │ HTTP/WebSocket
                              ▼
                    ┌─────────────────┐
                    │  Mobile/Web UI  │
                    └─────────────────┘
```

## ✨ Features

### Node-RED Rule Engine
- **Real-time automation** based on sensor thresholds
- **Configurable rules** for temperature, humidity, soil moisture
- **Rate limiting** to prevent rapid actuator cycling
- **Visual flow editor** for easy customization

### Django Dashboard
- Real-time sensor data visualization
- Interactive charts with historical trends
- Manual actuator control
- Alert management

### ESP32 Sensor Nodes
- **AHT20** I2C temperature/humidity sensor (±0.3°C accuracy)
- Capacitive soil moisture sensing
- Low power WiFi communication
- OTA update support

### Automation Rules (Node-RED)

| Trigger | Condition | Action |
|---------|-----------|--------|
| High Temperature | > 30°C | Turn ON ventilation |
| Low Temperature | < 15°C | Turn ON heater |
| High Humidity | > 85% | Turn ON ventilation |
| Low Soil Moisture | < 30% | Turn ON irrigation |
| Adequate Moisture | > 70% | Turn OFF irrigation |

## 🚀 Quick Start

### Prerequisites

- Raspberry Pi 4 (2GB+ RAM)
- Python 3.10+
- Node.js 18+ (for Node-RED)
- ESP32 DevKit + AHT20 sensor

### 1. Clone Repository

```bash
git clone https://github.com/yourusername/agrisense.git
cd agrisense
```

### 2. Setup Raspberry Pi

```bash
# Install Mosquitto MQTT Broker
sudo apt install -y mosquitto mosquitto-clients
sudo systemctl enable mosquitto

# Install Node-RED
bash <(curl -sL https://raw.githubusercontent.com/node-red/linux-installers/master/deb/update-nodejs-and-nodered)
sudo systemctl enable nodered

# Install Python dependencies
python -m venv venv
source venv/bin/activate
pip install django djangorestframework paho-mqtt
```

### 3. Setup Django

```bash
python manage.py migrate
python manage.py setup_demo  # Optional: creates demo data
python manage.py runserver 0.0.0.0:8000
```

### 4. Import Node-RED Flows

1. Open Node-RED: `http://<raspberry-pi-ip>:1880`
2. Menu → Import → Select `nodered/flows.json`
3. Click Deploy

### 5. Flash ESP32

1. Open `esp32/sensor_node_aht20.ino` in Arduino IDE
2. Install libraries: `Adafruit AHTX0`, `PubSubClient`, `ArduinoJson`
3. Update WiFi and MQTT settings
4. Flash to ESP32

## 📁 Project Structure

```
agrisense/
├── agrisense/               # Django project settings
├── monitoring/              # Django app
│   ├── models.py           # Database models
│   ├── views.py            # API endpoints
│   ├── templates/          # Dashboard templates
│   └── mqtt_service.py     # MQTT client (optional)
├── esp32/                   # ESP32 Arduino code
│   ├── sensor_node_aht20.ino    # Sensor node (AHT20)
│   └── actuator_controller.ino  # Relay controller
├── nodered/                 # Node-RED configuration
│   ├── flows.json          # Automation flows
│   └── README.md           # Node-RED setup guide
├── manage.py
└── README.md
```

## 🔌 Hardware Setup

### ESP32 Sensor Node Wiring

| Component | ESP32 Pin |
|-----------|-----------|
| AHT20 SDA | GPIO 21 |
| AHT20 SCL | GPIO 22 |
| AHT20 VCC | 3.3V |
| AHT20 GND | GND |
| Soil Moisture | GPIO 34 (ADC) |

### ESP32 Actuator Controller Wiring

| Relay | ESP32 Pin | Function |
|-------|-----------|----------|
| Relay 1 | GPIO 16 | Irrigation |
| Relay 2 | GPIO 17 | Ventilation |
| Relay 3 | GPIO 18 | Lighting |
| Relay 4 | GPIO 19 | Heater |

## 📡 MQTT Topics

| Topic | Direction | Description |
|-------|-----------|-------------|
| `agrisense/sensors/data` | ESP32 → Pi | Sensor readings |
| `agrisense/sensors/status` | ESP32 → Pi | Node online/offline |
| `agrisense/actuators/cmd` | Pi → ESP32 | Control commands |
| `agrisense/actuators/status` | ESP32 → Pi | Actuator feedback |

## 🔧 Configuration

### Node-RED Thresholds

Edit in Node-RED "Set Thresholds" node:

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

### ESP32 Configuration

Edit in Arduino sketch:

```cpp
const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASSWORD = "YOUR_PASSWORD";
const char* MQTT_SERVER = "192.168.1.100";  // Raspberry Pi IP
```

## 📚 Documentation

- [Node-RED Setup Guide](nodered/README.md)
- [API Documentation](#api-endpoints)
- [Hardware Assembly Guide](#hardware-setup)

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## 📄 License

This project is licensed under the MIT License.

---

<div align="center">
Made with 💚 for sustainable agriculture
</div>
