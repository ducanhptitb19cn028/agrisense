/*
 * AgriSense ESP32 Sensor Node
 * Temperature & Humidity Sensor with MQTT
 * 
 * Hardware:
 * - ESP32 DevKit
 * - DHT22 Temperature/Humidity Sensor (GPIO 4)
 * - Soil Moisture Sensor (GPIO 34 - ADC)
 * - BH1750 Light Sensor (I2C)
 * - CCS811 Air Quality Sensor (I2C)
 * 
 * Libraries Required:
 * - WiFi (built-in)
 * - PubSubClient (MQTT)
 * - DHT sensor library
 * - BH1750
 * - Adafruit CCS811
 * - ArduinoJson
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <ArduinoJson.h>
#include <Wire.h>

// ============== Configuration ==============
// WiFi Settings
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// MQTT Settings (Raspberry Pi address)
const char* MQTT_SERVER = "192.168.1.100";  // Change to your Raspberry Pi IP
const int MQTT_PORT = 1883;
const char* MQTT_USER = "";  // Leave empty if no auth
const char* MQTT_PASSWORD = "";

// Sensor Node Identity
const char* NODE_ID = "ESP32-TH-001";
const char* NODE_NAME = "Greenhouse Sensor 1";

// Pin Definitions
#define DHT_PIN 4
#define DHT_TYPE DHT22
#define SOIL_MOISTURE_PIN 34
#define LED_PIN 2  // Built-in LED

// Timing
const unsigned long READING_INTERVAL = 30000;  // 30 seconds
const unsigned long MQTT_RECONNECT_INTERVAL = 5000;

// ============== Global Objects ==============
WiFiClient espClient;
PubSubClient mqtt(espClient);
DHT dht(DHT_PIN, DHT_TYPE);

// Topics
String topicData;
String topicStatus;
String topicCmd;

// Timing variables
unsigned long lastReadingTime = 0;
unsigned long lastReconnectAttempt = 0;

// ============== Setup ==============
void setup() {
    Serial.begin(115200);
    delay(100);
    
    Serial.println("\n=================================");
    Serial.println("AgriSense Sensor Node");
    Serial.printf("Node ID: %s\n", NODE_ID);
    Serial.println("=================================\n");
    
    // Initialize pins
    pinMode(LED_PIN, OUTPUT);
    pinMode(SOIL_MOISTURE_PIN, INPUT);
    
    // Initialize DHT sensor
    dht.begin();
    
    // Build MQTT topics
    topicData = String("agrisense/sensors/") + NODE_ID + "/data";
    topicStatus = String("agrisense/sensors/") + NODE_ID + "/status";
    topicCmd = String("agrisense/sensors/") + NODE_ID + "/cmd";
    
    // Connect to WiFi
    setupWiFi();
    
    // Setup MQTT
    mqtt.setServer(MQTT_SERVER, MQTT_PORT);
    mqtt.setCallback(mqttCallback);
    
    // Initial connection
    connectMQTT();
    
    Serial.println("Setup complete!");
}

// ============== Main Loop ==============
void loop() {
    // Maintain MQTT connection
    if (!mqtt.connected()) {
        unsigned long now = millis();
        if (now - lastReconnectAttempt > MQTT_RECONNECT_INTERVAL) {
            lastReconnectAttempt = now;
            if (connectMQTT()) {
                lastReconnectAttempt = 0;
            }
        }
    } else {
        mqtt.loop();
    }
    
    // Read and publish sensor data
    unsigned long now = millis();
    if (now - lastReadingTime >= READING_INTERVAL) {
        lastReadingTime = now;
        readAndPublishSensors();
    }
    
    // Blink LED to show activity
    digitalWrite(LED_PIN, (millis() / 1000) % 2);
}

// ============== WiFi Setup ==============
void setupWiFi() {
    Serial.printf("Connecting to WiFi: %s", WIFI_SSID);
    
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
    }
    
    if (WiFi.status() == WL_CONNECTED) {
        Serial.println(" Connected!");
        Serial.printf("IP Address: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println(" Failed!");
        Serial.println("Restarting in 5 seconds...");
        delay(5000);
        ESP.restart();
    }
}

// ============== MQTT Connection ==============
bool connectMQTT() {
    Serial.print("Connecting to MQTT broker...");
    
    String clientId = String(NODE_ID) + "-" + String(random(0xffff), HEX);
    
    bool connected;
    if (strlen(MQTT_USER) > 0) {
        connected = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASSWORD);
    } else {
        connected = mqtt.connect(clientId.c_str());
    }
    
    if (connected) {
        Serial.println(" Connected!");
        
        // Subscribe to command topic
        mqtt.subscribe(topicCmd.c_str());
        
        // Publish online status
        publishStatus("online");
        
        return true;
    } else {
        Serial.printf(" Failed (rc=%d)\n", mqtt.state());
        return false;
    }
}

// ============== MQTT Callback ==============
void mqttCallback(char* topic, byte* payload, unsigned int length) {
    // Convert payload to string
    String message;
    for (unsigned int i = 0; i < length; i++) {
        message += (char)payload[i];
    }
    
    Serial.printf("Message received [%s]: %s\n", topic, message.c_str());
    
    // Parse JSON command
    StaticJsonDocument<256> doc;
    DeserializationError error = deserializeJson(doc, message);
    
    if (error) {
        Serial.println("Failed to parse command JSON");
        return;
    }
    
    // Handle commands
    const char* cmd = doc["command"];
    if (strcmp(cmd, "restart") == 0) {
        Serial.println("Restart command received");
        ESP.restart();
    } else if (strcmp(cmd, "status") == 0) {
        publishStatus("online");
    } else if (strcmp(cmd, "reading") == 0) {
        readAndPublishSensors();
    }
}

// ============== Sensor Reading ==============
void readAndPublishSensors() {
    Serial.println("Reading sensors...");
    
    // Read DHT22
    float temperature = dht.readTemperature();
    float humidity = dht.readHumidity();
    
    // Read soil moisture (analog)
    int soilRaw = analogRead(SOIL_MOISTURE_PIN);
    float soilMoisture = map(soilRaw, 4095, 0, 0, 100);  // Invert and scale to %
    
    // Validate readings
    bool validTemp = !isnan(temperature);
    bool validHumidity = !isnan(humidity);
    
    if (!validTemp || !validHumidity) {
        Serial.println("Warning: Invalid DHT reading");
    }
    
    // Build JSON payload
    StaticJsonDocument<256> doc;
    doc["node_id"] = NODE_ID;
    doc["timestamp"] = millis();
    
    if (validTemp) {
        doc["temperature"] = round(temperature * 10) / 10.0;
    }
    if (validHumidity) {
        doc["humidity"] = round(humidity * 10) / 10.0;
    }
    doc["soil_moisture"] = round(soilMoisture * 10) / 10.0;
    
    // Serialize and publish
    String payload;
    serializeJson(doc, payload);
    
    Serial.printf("Publishing: %s\n", payload.c_str());
    
    if (mqtt.publish(topicData.c_str(), payload.c_str())) {
        Serial.println("Published successfully");
        blinkLED(2);
    } else {
        Serial.println("Publish failed");
        blinkLED(5);
    }
}

// ============== Status Publishing ==============
void publishStatus(const char* status) {
    StaticJsonDocument<128> doc;
    doc["node_id"] = NODE_ID;
    doc["status"] = status;
    doc["ip"] = WiFi.localIP().toString();
    doc["rssi"] = WiFi.RSSI();
    
    String payload;
    serializeJson(doc, payload);
    
    mqtt.publish(topicStatus.c_str(), payload.c_str(), true);  // Retained message
}

// ============== Utility Functions ==============
void blinkLED(int times) {
    for (int i = 0; i < times; i++) {
        digitalWrite(LED_PIN, HIGH);
        delay(100);
        digitalWrite(LED_PIN, LOW);
        delay(100);
    }
}
