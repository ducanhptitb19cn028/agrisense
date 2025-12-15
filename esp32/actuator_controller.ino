/*
 * AgriSense ESP32 Actuator Controller
 * Controls relays for irrigation, ventilation, lighting, etc.
 * Receives commands from Node-RED via MQTT
 * 
 * Hardware:
 * - ESP32 DevKit
 * - 4-Channel Relay Module (or individual relays)
 * - Status LEDs (optional)
 * 
 * Relay Connections:
 * - Relay 1 (Irrigation):  GPIO 16
 * - Relay 2 (Ventilation): GPIO 17
 * - Relay 3 (Lighting):    GPIO 18
 * - Relay 4 (Heater):      GPIO 19
 * 
 * Libraries Required:
 * - WiFi (built-in)
 * - PubSubClient (MQTT)
 * - ArduinoJson
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

// ============== Configuration ==============
// WiFi Settings - UPDATE THESE
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// MQTT Settings - Raspberry Pi running Node-RED
const char* MQTT_SERVER = "192.168.1.100";  // Raspberry Pi IP
const int MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASSWORD = "";

// Controller Identity
const char* CONTROLLER_ID = "ACTUATOR-001";
const char* CONTROLLER_NAME = "Greenhouse Actuator Hub";

// Pin Definitions - Relay Module
#define RELAY_IRRIGATION  16
#define RELAY_VENTILATION 17
#define RELAY_LIGHTING    18
#define RELAY_HEATER      19

#define LED_STATUS        2   // Built-in LED

// Relay logic (some modules are active LOW)
#define RELAY_ON   LOW    // Change to HIGH if your relay is active HIGH
#define RELAY_OFF  HIGH   // Change to LOW if your relay is active HIGH

// ============== MQTT Topics ==============
#define TOPIC_ACTUATOR_CMD    "agrisense/actuators/cmd"
#define TOPIC_ACTUATOR_STATUS "agrisense/actuators/status"
#define TOPIC_NODE_CMD        "agrisense/nodes/cmd"

// ============== Global Objects ==============
WiFiClient espClient;
PubSubClient mqtt(espClient);

// Actuator states
struct Actuator {
    const char* name;
    uint8_t pin;
    bool isActive;
    uint8_t powerLevel;
    unsigned long lastChanged;
};

Actuator actuators[] = {
    {"irrigation",  RELAY_IRRIGATION,  false, 0, 0},
    {"ventilation", RELAY_VENTILATION, false, 0, 0},
    {"lighting",    RELAY_LIGHTING,    false, 0, 0},
    {"heater",      RELAY_HEATER,      false, 0, 0}
};
const int NUM_ACTUATORS = sizeof(actuators) / sizeof(actuators[0]);

// Timing
unsigned long lastStatusReport = 0;
const unsigned long STATUS_INTERVAL = 60000;  // Report status every 60 seconds
unsigned long lastReconnectAttempt = 0;

// ============== Setup ==============
void setup() {
    Serial.begin(115200);
    delay(100);
    
    printHeader();
    
    // Initialize relay pins
    initRelays();
    
    // Initialize status LED
    pinMode(LED_STATUS, OUTPUT);
    
    // Connect to WiFi
    setupWiFi();
    
    // Setup MQTT
    mqtt.setServer(MQTT_SERVER, MQTT_PORT);
    mqtt.setCallback(mqttCallback);
    mqtt.setBufferSize(512);
    
    // Initial connection
    connectMQTT();
    
    Serial.println("✓ Setup complete!\n");
    
    // Report initial status
    reportAllStatus();
}

// ============== Main Loop ==============
void loop() {
    // Maintain WiFi connection
    if (WiFi.status() != WL_CONNECTED) {
        setupWiFi();
        return;
    }
    
    // Maintain MQTT connection
    if (!mqtt.connected()) {
        unsigned long now = millis();
        if (now - lastReconnectAttempt > 5000) {
            lastReconnectAttempt = now;
            connectMQTT();
        }
    } else {
        mqtt.loop();
    }
    
    // Periodic status report
    unsigned long now = millis();
    if (now - lastStatusReport > STATUS_INTERVAL) {
        lastStatusReport = now;
        reportAllStatus();
    }
    
    // Update status LED
    updateStatusLED();
}

// ============== Initialization ==============
void printHeader() {
    Serial.println("\n╔════════════════════════════════════════╗");
    Serial.println("║    AgriSense Actuator Controller       ║");
    Serial.println("║         4-Channel Relay Control        ║");
    Serial.println("╚════════════════════════════════════════╝");
    Serial.printf("  Controller: %s\n", CONTROLLER_ID);
    Serial.printf("  Name:       %s\n", CONTROLLER_NAME);
    Serial.println("──────────────────────────────────────────\n");
}

void initRelays() {
    Serial.println("Initializing relays...");
    
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        pinMode(actuators[i].pin, OUTPUT);
        digitalWrite(actuators[i].pin, RELAY_OFF);  // Start with all relays OFF
        Serial.printf("  %s (GPIO %d): OFF\n", actuators[i].name, actuators[i].pin);
    }
    
    Serial.println("✓ Relays initialized\n");
}

// ============== WiFi ==============
void setupWiFi() {
    Serial.printf("Connecting to WiFi: %s ", WIFI_SSID);
    
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
        digitalWrite(LED_STATUS, !digitalRead(LED_STATUS));
    }
    
    if (WiFi.status() == WL_CONNECTED) {
        Serial.println(" ✓ Connected!");
        Serial.printf("  IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println(" ✗ Failed!");
    }
}

// ============== MQTT ==============
bool connectMQTT() {
    Serial.print("Connecting to MQTT... ");
    
    String clientId = String(CONTROLLER_ID) + "-" + String(random(0xffff), HEX);
    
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
        publishControllerStatus("online");
        
        return true;
    } else {
        Serial.printf("✗ Failed (rc=%d)\n", mqtt.state());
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
    
    Serial.printf("\n📥 [%s]: %s\n", topic, message.c_str());
    
    // Parse JSON
    StaticJsonDocument<384> doc;
    DeserializationError error = deserializeJson(doc, message);
    
    if (error) {
        Serial.println("  ✗ Invalid JSON");
        return;
    }
    
    // Handle actuator commands
    if (String(topic) == TOPIC_ACTUATOR_CMD) {
        handleActuatorCommand(doc);
    }
    // Handle node commands
    else if (String(topic) == TOPIC_NODE_CMD) {
        handleNodeCommand(doc);
    }
}

void handleActuatorCommand(JsonDocument& doc) {
    const char* actuatorName = doc["actuator"];
    const char* action = doc["action"];
    int powerLevel = doc["power_level"] | 100;
    const char* reason = doc["reason"] | "Manual command";
    
    if (!actuatorName || !action) {
        Serial.println("  ✗ Missing actuator or action");
        return;
    }
    
    // Find actuator
    Actuator* actuator = findActuator(actuatorName);
    if (!actuator) {
        Serial.printf("  ✗ Unknown actuator: %s\n", actuatorName);
        return;
    }
    
    // Execute action
    bool turnOn = (strcmp(action, "ON") == 0);
    
    if (turnOn) {
        actuator->isActive = true;
        actuator->powerLevel = powerLevel;
        digitalWrite(actuator->pin, RELAY_ON);
        Serial.printf("  ✓ %s: ON (%d%%)\n", actuatorName, powerLevel);
    } else {
        actuator->isActive = false;
        actuator->powerLevel = 0;
        digitalWrite(actuator->pin, RELAY_OFF);
        Serial.printf("  ✓ %s: OFF\n", actuatorName);
    }
    
    actuator->lastChanged = millis();
    
    // Report status change
    reportActuatorStatus(actuator, reason);
    
    // Visual feedback
    blinkLED(turnOn ? 2 : 1);
}

void handleNodeCommand(JsonDocument& doc) {
    const char* targetId = doc["controller_id"];
    const char* command = doc["command"];
    
    // Check if command is for us
    if (targetId && strcmp(targetId, CONTROLLER_ID) != 0 && strcmp(targetId, "*") != 0) {
        return;
    }
    
    if (!command) return;
    
    Serial.printf("  Command: %s\n", command);
    
    if (strcmp(command, "restart") == 0) {
        Serial.println("  Restarting...");
        delay(1000);
        ESP.restart();
    }
    else if (strcmp(command, "status") == 0) {
        reportAllStatus();
    }
    else if (strcmp(command, "all_off") == 0) {
        allActuatorsOff();
    }
}

// ============== Actuator Functions ==============
Actuator* findActuator(const char* name) {
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        if (strcmp(actuators[i].name, name) == 0) {
            return &actuators[i];
        }
    }
    return nullptr;
}

void allActuatorsOff() {
    Serial.println("  Turning all actuators OFF");
    
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        actuators[i].isActive = false;
        actuators[i].powerLevel = 0;
        digitalWrite(actuators[i].pin, RELAY_OFF);
        reportActuatorStatus(&actuators[i], "Emergency stop");
    }
}

// ============== Status Reporting ==============
void reportActuatorStatus(Actuator* actuator, const char* reason) {
    StaticJsonDocument<256> doc;
    
    doc["controller_id"] = CONTROLLER_ID;
    doc["actuator_id"] = String(CONTROLLER_ID) + "-" + actuator->name;
    doc["actuator"] = actuator->name;
    doc["is_active"] = actuator->isActive;
    doc["power_level"] = actuator->powerLevel;
    doc["reason"] = reason;
    doc["timestamp"] = millis();
    
    String payload;
    serializeJson(doc, payload);
    
    mqtt.publish(TOPIC_ACTUATOR_STATUS, payload.c_str());
}

void reportAllStatus() {
    Serial.println("\n📤 Reporting all actuator status...");
    
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        reportActuatorStatus(&actuators[i], "Status report");
        delay(100);  // Small delay between messages
    }
}

void publishControllerStatus(const char* status) {
    StaticJsonDocument<256> doc;
    
    doc["controller_id"] = CONTROLLER_ID;
    doc["name"] = CONTROLLER_NAME;
    doc["status"] = status;
    doc["ip"] = WiFi.localIP().toString();
    doc["rssi"] = WiFi.RSSI();
    doc["actuator_count"] = NUM_ACTUATORS;
    
    JsonArray actuatorList = doc.createNestedArray("actuators");
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        actuatorList.add(actuators[i].name);
    }
    
    String payload;
    serializeJson(doc, payload);
    
    // Publish with retain so Node-RED knows status on startup
    mqtt.publish("agrisense/controllers/status", payload.c_str(), true);
}

// ============== Utility Functions ==============
void blinkLED(int times) {
    for (int i = 0; i < times; i++) {
        digitalWrite(LED_STATUS, HIGH);
        delay(100);
        digitalWrite(LED_STATUS, LOW);
        delay(100);
    }
}

void updateStatusLED() {
    // Count active actuators
    int activeCount = 0;
    for (int i = 0; i < NUM_ACTUATORS; i++) {
        if (actuators[i].isActive) activeCount++;
    }
    
    // LED pattern based on status
    if (!mqtt.connected()) {
        // Fast blink when disconnected
        digitalWrite(LED_STATUS, (millis() / 200) % 2);
    } else if (activeCount > 0) {
        // Solid when actuators active
        digitalWrite(LED_STATUS, HIGH);
    } else {
        // Slow blink when connected but idle
        digitalWrite(LED_STATUS, (millis() / 1000) % 2);
    }
}
