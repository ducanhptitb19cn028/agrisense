from rest_framework import serializers
from .models import SensorNode, SensorReading, Actuator, AutomationRule, Alert


class SensorNodeSerializer(serializers.ModelSerializer):
    latest_reading = serializers.SerializerMethodField()
    
    class Meta:
        model = SensorNode
        fields = ['id', 'node_id', 'name', 'sensor_type', 'location', 
                  'is_active', 'last_seen', 'created_at', 'latest_reading']
    
    def get_latest_reading(self, obj):
        reading = obj.readings.first()
        if reading:
            return SensorReadingSerializer(reading).data
        return None


class SensorReadingSerializer(serializers.ModelSerializer):
    sensor_name = serializers.CharField(source='sensor.name', read_only=True)
    
    class Meta:
        model = SensorReading
        fields = ['id', 'sensor', 'sensor_name', 'timestamp', 
                  'temperature', 'humidity', 'soil_moisture', 
                  'air_quality', 'light_intensity']


class SensorReadingCreateSerializer(serializers.Serializer):
    """Serializer for ingesting sensor data from ESP32/MQTT"""
    node_id = serializers.CharField(max_length=50)
    temperature = serializers.FloatField(required=False, allow_null=True)
    humidity = serializers.FloatField(required=False, allow_null=True)
    soil_moisture = serializers.FloatField(required=False, allow_null=True)
    air_quality = serializers.FloatField(required=False, allow_null=True)
    light_intensity = serializers.FloatField(required=False, allow_null=True)
    timestamp = serializers.DateTimeField(required=False)


class ActuatorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Actuator
        fields = ['id', 'actuator_id', 'name', 'actuator_type', 'location',
                  'is_active', 'mode', 'power_level', 'last_triggered', 'created_at']


class ActuatorControlSerializer(serializers.Serializer):
    """Serializer for controlling actuators"""
    action = serializers.ChoiceField(choices=['ON', 'OFF', 'TOGGLE'])
    power_level = serializers.IntegerField(min_value=0, max_value=100, required=False)
    mode = serializers.ChoiceField(choices=['MANUAL', 'AUTO', 'SCHEDULE'], required=False)


class AutomationRuleSerializer(serializers.ModelSerializer):
    actuator_name = serializers.CharField(source='actuator.name', read_only=True)
    
    class Meta:
        model = AutomationRule
        fields = ['id', 'name', 'description', 'is_enabled', 'metric', 
                  'operator', 'threshold', 'actuator', 'actuator_name',
                  'action_turn_on', 'power_level', 'cooldown_minutes', 
                  'last_triggered', 'created_at']


class AlertSerializer(serializers.ModelSerializer):
    sensor_name = serializers.CharField(source='sensor.name', read_only=True)
    actuator_name = serializers.CharField(source='actuator.name', read_only=True)
    
    class Meta:
        model = Alert
        fields = ['id', 'alert_type', 'severity', 'title', 'message',
                  'sensor', 'sensor_name', 'actuator', 'actuator_name',
                  'is_acknowledged', 'acknowledged_at', 'created_at']


class DashboardStatsSerializer(serializers.Serializer):
    """Serializer for dashboard statistics"""
    total_sensors = serializers.IntegerField()
    active_sensors = serializers.IntegerField()
    total_actuators = serializers.IntegerField()
    active_actuators = serializers.IntegerField()
    unacknowledged_alerts = serializers.IntegerField()
    readings_today = serializers.IntegerField()
    latest_readings = serializers.DictField()
