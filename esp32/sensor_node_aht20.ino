/*
 * AgriSense ESP32 Sensor Node
 * AHT20 Temperature & Humidity Sensor with MQTT
 * 
 * Hardware:
 * - ESP32 DevKit
 * - AHT20 Temperature/Humidity Sensor (I2C)
 * - Capacitive Soil Moisture Sensor (GPIO 34 - ADC)
 * - BH1750 Light Sensor (I2C) - Optional
 * - CCS811 Air Quality Sensor (I2C) - Optional
 * 
 * I2C Addresses:
 * - AHT20: 0x38
 * - BH1750: 0x23
 * - CCS811: 0x5A
 * 
 * Libraries Required (Install via Arduino Library Manager):
 * - WiFi (built-in)
 * - PubSubClient (MQTT)
 * - Adafruit AHTX0
 * - ArduinoJson
 * - BH1750 (optional)
 * - Adafruit CCS811 (optional)
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <Adafruit_AHTX0.h>
#include <ArduinoJson.h>

// ============== Configuration ==============
// WiFi Settings - UPDATE THESE
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// MQTT Settings - Raspberry Pi running Node-RED
const char* MQTT_SERVER = "192.168.1.100";  // Change to your Raspberry Pi IP
const int MQTT_PORT = 1883;
const char* MQTT_USER = "";      // Leave empty if no auth
const char* MQTT_PASSWORD = "";  // Leave empty if no auth

// Sensor Node Identity - CHANGE FOR EACH NODE
const char* NODE_ID = "ESP32-001";
const char* NODE_NAME = "Greenhouse Sensor 1";
const char* NODE_LOCATION = "Zone A";

// Pin Definitions
#define I2C_SDA 21
#define I2C_SCL 22
#define SOIL_MOISTURE_PIN 34  // ADC pin
#define LED_PIN 2             // Built-in LED

// Soil Moisture Calibration (adjust based on your sensor)
#define SOIL_DRY_VALUE 3500    // ADC value when dry
#define SOIL_WET_VALUE 1500    // ADC value when wet

// Timing Configuration
const unsigned long READING_INTERVAL = 30000;      // 30 seconds between readings
const unsigned long MQTT_RECONNECT_INTERVAL = 5000; // 5 seconds between reconnect attempts
const unsigned long WIFI_RECONNECT_INTERVAL = 10000;

// ============== MQTT Topics ==============
// These topics are designed to work with Node-RED
// Node-RED will subscribe to sensor data and publish actuator commands
#define TOPIC_SENSOR_DATA    "agrisense/sensors/data"           // Publish sensor readings
#define TOPIC_SENSOR_STATUS  "agrisense/sensors/status"         // Publish online/offline
#define TOPIC_ACTUATOR_CMD   "agrisense/actuators/cmd"          // Subscribe for commands
#define TOPIC_NODE_CMD       "agrisense/nodes/cmd"              // Subscribe for node commands

// ============== Global Objects ==============
WiFiClient espClient;
PubSubClient mqtt(espClient);
Adafruit_AHTX0 aht;

// State variables
bool ahtFound = false;
unsigned long lastReadingTime = 0;
unsigned long lastReconnectAttempt = 0;
unsigned long lastWifiCheck = 0;

// ============== Setup ==============
void setup() {
    Serial.begin(115200);
    delay(100);
    
    printHeader();
    
    // Initialize pins
    pinMode(LED_PIN, OUTPUT);
    pinMode(SOIL_MOISTURE_PIN, INPUT);
    
    // Initialize I2C
    Wire.begin(I2C_SDA, I2C_SCL);
    
    // Initialize AHT20 sensor
    initAHT20();
    
    // Connect to WiFi
    setupWiFi();
    
    // Setup MQTT
    mqtt.setServer(MQTT_SERVER, MQTT_PORT);
    mqtt.setCallback(mqttCallback);
    mqtt.setBufferSize(512);  // Increase buffer for JSON messages
    
    // Initial MQTT connection
    connectMQTT();
    
    Serial.println("✓ Setup complete!\n");
}

// ============== Main Loop ==============
void loop() {
    // Check WiFi connection
    if (WiFi.status() != WL_CONNECTED) {
        unsigned long now = millis();
        if (now - lastWifiCheck > WIFI_RECONNECT_INTERVAL) {
            lastWifiCheck = now;
            Serial.println("WiFi disconnected. Reconnecting...");
            setupWiFi();
        }
        return;
    }
    
    // Maintain MQTT connection
    if (!mqtt.connected()) {
        unsigned long now = millis();
        if (now - lastReconnectAttempt > MQTT_RECONNECT_INTERVAL) {
            lastReconnectAttempt = now;
            connectMQTT();
        }
    } else {
        mqtt.loop();
    }
    
    // Read and publish sensor data at intervals
    unsigned long now = millis();
    if (now - lastReadingTime >= READING_INTERVAL) {
        lastReadingTime = now;
        readAndPublishSensors();
    }
    
    // Status LED - blink when connected, solid when disconnected
    updateStatusLED();
}

// ============== Initialization Functions ==============
void printHeader() {
    Serial.println("\n╔════════════════════════════════════════╗");
    Serial.println("║     AgriSense ESP32 Sensor Node        ║");
    Serial.println("║         AHT20 + Soil Moisture          ║");
    Serial.println("╚════════════════════════════════════════╝");
    Serial.printf("  Node ID:   %s\n", NODE_ID);
    Serial.printf("  Name:      %s\n", NODE_NAME);
    Serial.printf("  Location:  %s\n", NODE_LOCATION);
    Serial.println("──────────────────────────────────────────\n");
}

void initAHT20() {
    Serial.print("Initializing AHT20 sensor... ");
    
    if (aht.begin()) {
        ahtFound = true;
        Serial.println("✓ Found!");
    } else {
        ahtFound = false;
        Serial.println("✗ Not found! Check wiring.");
        Serial.println("  SDA -> GPIO 21");
        Serial.println("  SCL -> GPIO 22");
        Serial.println("  VCC -> 3.3V");
        Serial.println("  GND -> GND");
    }
}

// ============== WiFi Functions ==============
void setupWiFi() {
    Serial.printf("Connecting to WiFi: %s ", WIFI_SSID);
    
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
        digitalWrite(LED_PIN, !digitalRead(LED_PIN));  // Blink while connecting
    }
    
    if (WiFi.status() == WL_CONNECTED) {
        Serial.println(" ✓ Connected!");
        Serial.printf("  IP Address: %s\n", WiFi.localIP().toString().c_str());
        Serial.printf("  Signal:     %d dBm\n", WiFi.RSSI());
    } else {
        Serial.println(" ✗ Failed!");
        Serial.println("  Will retry in 10 seconds...");
    }
}

// ============== MQTT Functions ==============
bool connectMQTT() {
    Serial.print("Connecting to MQTT broker... ");
    
    // Create unique client ID
    String clientId = String(NODE_ID) + "-" + String(random(0xffff), HEX);
    
    bool connected;
    if (strlen(MQTT_USER) > 0) {
        connected = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASSWORD);
    } else {
        connected = mqtt.connect(clientId.c_str());
    }
    
    if (connected) {
        Serial.println("✓ Connected!");
        
        // Subscribe to command topics
        mqtt.subscribe(TOPIC_ACTUATOR_CMD);
        mqtt.subscribe(TOPIC_NODE_CMD);
        Serial.println("  Subscribed to command topics");
        
        // Publish online status
        publishStatus("online");
        
        return true;
    } else {
        Serial.printf("✗ Failed (rc=%d)\n", mqtt.state());
        printMQTTError(mqtt.state());
        return false;
    }
}

void printMQTTError(int rc) {
    switch(rc) {
        case -4: Serial.println("  Error: Connection timeout"); break;
        case -3: Serial.println("  Error: Connection lost"); break;
        case -2: Serial.println("  Error: Connect failed"); break;
        case -1: Serial.println("  Error: Disconnected"); break;
        case 1:  Serial.println("  Error: Bad protocol"); break;
        case 2:  Serial.println("  Error: Bad client ID"); break;
        case 3:  Serial.println("  Error: Unavailable"); break;
        case 4:  Serial.println("  Error: Bad credentials"); break;
        case 5:  Serial.println("  Error: Unauthorized"); break;
    }
}

// ============== MQTT Callback ==============
void mqttCallback(char* topic, byte* payload, unsigned int length) {
    // Convert payload to string
    String message;
    for (unsigned int i = 0; i < length; i++) {
        message += (char)payload[i];
    }
    
    Serial.printf("\n📥 MQTT Message [%s]: %s\n", topic, message.c_str());
    
    // Parse JSON
    StaticJsonDocument<256> doc;
    DeserializationError error = deserializeJson(doc, message);
    
    if (error) {
        Serial.println("  ✗ Failed to parse JSON");
        return;
    }
    
    // Check if message is for this node
    const char* targetNode = doc["node_id"];
    if (targetNode && strcmp(targetNode, NODE_ID) != 0 && strcmp(targetNode, "*") != 0) {
        return;  // Message not for us
    }
    
    // Handle commands
    const char* command = doc["command"];
    if (command) {
        handleCommand(command, doc);
    }
}

void handleCommand(const char* command, JsonDocument& doc) {
    Serial.printf("  Executing command: %s\n", command);
    
    if (strcmp(command, "restart") == 0) {
        Serial.println("  Restarting...");
        delay(1000);
        ESP.restart();
        
    } else if (strcmp(command, "status") == 0) {
        publishStatus("online");
        
    } else if (strcmp(command, "reading") == 0) {
        readAndPublishSensors();
        
    } else if (strcmp(command, "set_interval") == 0) {
        // Could implement dynamic interval setting here
        int interval = doc["interval"] | 30000;
        Serial.printf("  New interval: %d ms\n", interval);
        
    } else {
        Serial.printf("  Unknown command: %s\n", command);
    }
}

// ============== Sensor Reading ==============
void readAndPublishSensors() {
    Serial.println("\n📊 Reading sensors...");
    
    float temperature = NAN;
    float humidity = NAN;
    float soilMoisture = NAN;
    
    // Read AHT20
    if (ahtFound) {
        sensors_event_t humidityEvent, tempEvent;
        aht.getEvent(&humidityEvent, &tempEvent);
        
        temperature = tempEvent.temperature;
        humidity = humidityEvent.relative_humidity;
        
        Serial.printf("  Temperature: %.1f °C\n", temperature);
        Serial.printf("  Humidity:    %.1f %%\n", humidity);
    } else {
        Serial.println("  AHT20 not available");
    }
    
    // Read Soil Moisture
    int soilRaw = analogRead(SOIL_MOISTURE_PIN);
    soilMoisture = mapFloat(soilRaw, SOIL_DRY_VALUE, SOIL_WET_VALUE, 0.0, 100.0);
    soilMoisture = constrain(soilMoisture, 0.0, 100.0);
    
    Serial.printf("  Soil Raw:    %d\n", soilRaw);
    Serial.printf("  Soil:        %.1f %%\n", soilMoisture);
    
    // Build JSON payload for Node-RED
    StaticJsonDocument<384> doc;
    doc["node_id"] = NODE_ID;
    doc["node_name"] = NODE_NAME;
    doc["location"] = NODE_LOCATION;
    doc["timestamp"] = millis();
    
    // Sensor data object
    JsonObject data = doc.createNestedObject("data");
    
    if (!isnan(temperature)) {
        data["temperature"] = round(temperature * 10) / 10.0;
    }
    if (!isnan(humidity)) {
        data["humidity"] = round(humidity * 10) / 10.0;
    }
    if (!isnan(soilMoisture)) {
        data["soil_moisture"] = round(soilMoisture * 10) / 10.0;
    }
    
    // Add metadata
    JsonObject meta = doc.createNestedObject("meta");
    meta["rssi"] = WiFi.RSSI();
    meta["ip"] = WiFi.localIP().toString();
    meta["uptime"] = millis() / 1000;
    
    // Serialize and publish
    String payload;
    serializeJson(doc, payload);
    
    Serial.printf("  Publishing to: %s\n", TOPIC_SENSOR_DATA);
    
    if (mqtt.publish(TOPIC_SENSOR_DATA, payload.c_str())) {
        Serial.println("  ✓ Published successfully");
        blinkLED(2, 100);
    } else {
        Serial.println("  ✗ Publish failed");
        blinkLED(5, 50);
    }
}

// ============== Status Publishing ==============
void publishStatus(const char* status) {
    StaticJsonDocument<256> doc;
    doc["node_id"] = NODE_ID;
    doc["node_name"] = NODE_NAME;
    doc["location"] = NODE_LOCATION;
    doc["status"] = status;
    doc["ip"] = WiFi.localIP().toString();
    doc["rssi"] = WiFi.RSSI();
    doc["uptime"] = millis() / 1000;
    doc["aht20"] = ahtFound;
    
    String payload;
    serializeJson(doc, payload);
    
    // Publish with retain flag so Node-RED knows status on startup
    mqtt.publish(TOPIC_SENSOR_STATUS, payload.c_str(), true);
    Serial.printf("📤 Status: %s\n", status);
}

// ============== Utility Functions ==============
float mapFloat(float x, float in_min, float in_max, float out_min, float out_max) {
    return (x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min;
}

void blinkLED(int times, int delayMs) {
    for (int i = 0; i < times; i++) {
        digitalWrite(LED_PIN, HIGH);
        delay(delayMs);
        digitalWrite(LED_PIN, LOW);
        delay(delayMs);
    }
}

void updateStatusLED() {
    if (mqtt.connected()) {
        // Slow blink when connected
        digitalWrite(LED_PIN, (millis() / 1000) % 2);
    } else {
        // Fast blink when disconnected
        digitalWrite(LED_PIN, (millis() / 250) % 2);
    }
}
