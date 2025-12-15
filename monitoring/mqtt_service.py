"""
MQTT Service for AgriSense IoT Communication

This module handles MQTT communication between the Raspberry Pi edge gateway
and ESP32 sensor nodes. It provides:
- Subscription to sensor data topics
- Publishing actuator commands
- Connection management and reconnection logic

Usage:
    from monitoring.mqtt_service import MQTTService
    
    mqtt = MQTTService()
    mqtt.start()  # Start in background thread
"""

import json
import logging
import threading
from datetime import datetime

try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


# MQTT Configuration - can be overridden in Django settings
MQTT_CONFIG = {
    'BROKER_HOST': getattr(settings, 'MQTT_BROKER_HOST', 'localhost'),
    'BROKER_PORT': getattr(settings, 'MQTT_BROKER_PORT', 1883),
    'USERNAME': getattr(settings, 'MQTT_USERNAME', None),
    'PASSWORD': getattr(settings, 'MQTT_PASSWORD', None),
    'CLIENT_ID': getattr(settings, 'MQTT_CLIENT_ID', 'agrisense-gateway'),
    'KEEPALIVE': getattr(settings, 'MQTT_KEEPALIVE', 60),
}

# Topic Configuration
TOPICS = {
    'SENSOR_DATA': 'agrisense/sensors/+/data',      # Subscribe: sensor readings
    'SENSOR_STATUS': 'agrisense/sensors/+/status',  # Subscribe: sensor online/offline
    'ACTUATOR_CMD': 'agrisense/actuators/{}/cmd',   # Publish: actuator commands
    'ACTUATOR_STATUS': 'agrisense/actuators/+/status',  # Subscribe: actuator feedback
    'SYSTEM': 'agrisense/system/#',                  # System messages
}


class MQTTService:
    """MQTT Service for AgriSense IoT communication"""
    
    def __init__(self):
        if not MQTT_AVAILABLE:
            logger.warning("paho-mqtt not installed. MQTT service disabled.")
            self.client = None
            return
            
        self.client = mqtt.Client(client_id=MQTT_CONFIG['CLIENT_ID'])
        self.connected = False
        self._thread = None
        
        # Set callbacks
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        
        # Set credentials if provided
        if MQTT_CONFIG['USERNAME']:
            self.client.username_pw_set(
                MQTT_CONFIG['USERNAME'],
                MQTT_CONFIG['PASSWORD']
            )
    
    def start(self):
        """Start MQTT service in background thread"""
        if not self.client:
            return
            
        try:
            self.client.connect(
                MQTT_CONFIG['BROKER_HOST'],
                MQTT_CONFIG['BROKER_PORT'],
                MQTT_CONFIG['KEEPALIVE']
            )
            self._thread = threading.Thread(target=self.client.loop_forever, daemon=True)
            self._thread.start()
            logger.info("MQTT service started")
        except Exception as e:
            logger.error(f"Failed to connect to MQTT broker: {e}")
    
    def stop(self):
        """Stop MQTT service"""
        if self.client:
            self.client.disconnect()
            logger.info("MQTT service stopped")
    
    def _on_connect(self, client, userdata, flags, rc):
        """Callback when connected to broker"""
        if rc == 0:
            self.connected = True
            logger.info("Connected to MQTT broker")
            
            # Subscribe to topics
            client.subscribe(TOPICS['SENSOR_DATA'])
            client.subscribe(TOPICS['SENSOR_STATUS'])
            client.subscribe(TOPICS['ACTUATOR_STATUS'])
            client.subscribe(TOPICS['SYSTEM'])
            
            logger.info("Subscribed to AgriSense topics")
        else:
            logger.error(f"MQTT connection failed with code {rc}")
    
    def _on_disconnect(self, client, userdata, rc):
        """Callback when disconnected from broker"""
        self.connected = False
        if rc != 0:
            logger.warning(f"Unexpected MQTT disconnect (code {rc}). Reconnecting...")
    
    def _on_message(self, client, userdata, msg):
        """Callback when message received"""
        try:
            topic = msg.topic
            payload = json.loads(msg.payload.decode())
            
            logger.debug(f"MQTT message: {topic} -> {payload}")
            
            # Route message based on topic
            if '/sensors/' in topic and '/data' in topic:
                self._handle_sensor_data(topic, payload)
            elif '/sensors/' in topic and '/status' in topic:
                self._handle_sensor_status(topic, payload)
            elif '/actuators/' in topic and '/status' in topic:
                self._handle_actuator_status(topic, payload)
                
        except json.JSONDecodeError:
            logger.error(f"Invalid JSON in MQTT message: {msg.payload}")
        except Exception as e:
            logger.error(f"Error processing MQTT message: {e}")
    
    def _handle_sensor_data(self, topic, payload):
        """Process incoming sensor data"""
        # Import here to avoid circular imports
        from monitoring.models import SensorNode, SensorReading
        from monitoring.views import evaluate_rules
        
        # Extract node_id from topic: agrisense/sensors/{node_id}/data
        parts = topic.split('/')
        node_id = parts[2] if len(parts) >= 4 else None
        
        if not node_id:
            return
        
        try:
            sensor = SensorNode.objects.get(node_id=node_id)
            
            # Create reading
            reading = SensorReading.objects.create(
                sensor=sensor,
                temperature=payload.get('temperature'),
                humidity=payload.get('humidity'),
                soil_moisture=payload.get('soil_moisture'),
                air_quality=payload.get('air_quality'),
                light_intensity=payload.get('light_intensity'),
                timestamp=timezone.now()
            )
            
            # Update sensor last_seen
            sensor.last_seen = timezone.now()
            sensor.save(update_fields=['last_seen'])
            
            # Evaluate automation rules
            evaluate_rules(reading)
            
            logger.info(f"Recorded reading from {node_id}")
            
        except SensorNode.DoesNotExist:
            logger.warning(f"Unknown sensor node: {node_id}")
    
    def _handle_sensor_status(self, topic, payload):
        """Process sensor status updates"""
        from monitoring.models import SensorNode, Alert
        
        parts = topic.split('/')
        node_id = parts[2] if len(parts) >= 4 else None
        
        if not node_id:
            return
        
        try:
            sensor = SensorNode.objects.get(node_id=node_id)
            status = payload.get('status', 'unknown')
            
            if status == 'online':
                sensor.is_active = True
                sensor.last_seen = timezone.now()
            elif status == 'offline':
                sensor.is_active = False
                # Create alert
                Alert.objects.create(
                    alert_type='SENSOR_OFFLINE',
                    severity='WARNING',
                    title=f'Sensor Offline: {sensor.name}',
                    message=f'Sensor {node_id} has gone offline.',
                    sensor=sensor
                )
            
            sensor.save()
            
        except SensorNode.DoesNotExist:
            pass
    
    def _handle_actuator_status(self, topic, payload):
        """Process actuator status feedback"""
        from monitoring.models import Actuator
        
        parts = topic.split('/')
        actuator_id = parts[2] if len(parts) >= 4 else None
        
        if not actuator_id:
            return
        
        try:
            actuator = Actuator.objects.get(actuator_id=actuator_id)
            
            if 'is_active' in payload:
                actuator.is_active = payload['is_active']
            if 'power_level' in payload:
                actuator.power_level = payload['power_level']
            
            actuator.save()
            
        except Actuator.DoesNotExist:
            pass
    
    def publish_actuator_command(self, actuator):
        """Publish command to actuator"""
        if not self.client or not self.connected:
            logger.warning("MQTT not connected, cannot publish actuator command")
            return False
        
        topic = TOPICS['ACTUATOR_CMD'].format(actuator.actuator_id)
        payload = {
            'action': 'ON' if actuator.is_active else 'OFF',
            'power_level': actuator.power_level,
            'timestamp': timezone.now().isoformat()
        }
        
        try:
            result = self.client.publish(topic, json.dumps(payload), qos=1)
            logger.info(f"Published command to {actuator.actuator_id}: {payload}")
            return result.rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as e:
            logger.error(f"Failed to publish actuator command: {e}")
            return False


# Singleton instance
_mqtt_service = None

def get_mqtt_service():
    """Get or create MQTT service singleton"""
    global _mqtt_service
    if _mqtt_service is None:
        _mqtt_service = MQTTService()
    return _mqtt_service


def publish_actuator_command(actuator):
    """Helper function to publish actuator command"""
    service = get_mqtt_service()
    return service.publish_actuator_command(actuator)
