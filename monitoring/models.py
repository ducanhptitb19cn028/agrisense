from django.db import models
from django.utils import timezone


class SensorNode(models.Model):
    """Represents a physical sensor node in the field"""
    SENSOR_TYPES = [
        ('TEMP_HUM', 'Temperature & Humidity'),
        ('SOIL', 'Soil Moisture'),
        ('AIR', 'Air Quality (VOC/CO2)'),
        ('LIGHT', 'Light Intensity'),
    ]
    
    node_id = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    sensor_type = models.CharField(max_length=20, choices=SENSOR_TYPES)
    location = models.CharField(max_length=200, help_text="Physical placement description")
    is_active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.name} ({self.node_id})"
    
    class Meta:
        ordering = ['name']


class SensorReading(models.Model):
    """Stores individual sensor readings"""
    sensor = models.ForeignKey(SensorNode, on_delete=models.CASCADE, related_name='readings')
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    
    # Environmental readings
    temperature = models.FloatField(null=True, blank=True, help_text="Temperature in °C")
    humidity = models.FloatField(null=True, blank=True, help_text="Relative humidity %")
    soil_moisture = models.FloatField(null=True, blank=True, help_text="Soil moisture %")
    air_quality = models.FloatField(null=True, blank=True, help_text="VOC/eCO2 index")
    light_intensity = models.FloatField(null=True, blank=True, help_text="Light in lux")
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['sensor', '-timestamp']),
        ]
    
    def __str__(self):
        return f"{self.sensor.name} @ {self.timestamp}"


class Actuator(models.Model):
    """Represents controllable actuators in the system"""
    ACTUATOR_TYPES = [
        ('IRRIGATION', 'Irrigation Valve/Pump'),
        ('VENTILATION', 'Ventilation Fan'),
        ('LIGHTING', 'Grow Lights'),
        ('SHADE', 'Shade Screen'),
        ('NUTRIENT', 'Nutrient Dispenser'),
        ('HEATER', 'Heater'),
    ]
    
    MODES = [
        ('MANUAL', 'Manual Control'),
        ('AUTO', 'Automatic (Rule-based)'),
        ('SCHEDULE', 'Scheduled'),
    ]
    
    actuator_id = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    actuator_type = models.CharField(max_length=20, choices=ACTUATOR_TYPES)
    location = models.CharField(max_length=200)
    is_active = models.BooleanField(default=False, help_text="Current ON/OFF state")
    mode = models.CharField(max_length=20, choices=MODES, default='AUTO')
    power_level = models.IntegerField(default=100, help_text="Power level 0-100%")
    last_triggered = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.name} ({'ON' if self.is_active else 'OFF'})"


class AutomationRule(models.Model):
    """Rules for automatic actuator control based on sensor readings"""
    OPERATORS = [
        ('GT', 'Greater than'),
        ('LT', 'Less than'),
        ('GTE', 'Greater than or equal'),
        ('LTE', 'Less than or equal'),
        ('EQ', 'Equal to'),
    ]
    
    METRICS = [
        ('temperature', 'Temperature'),
        ('humidity', 'Humidity'),
        ('soil_moisture', 'Soil Moisture'),
        ('air_quality', 'Air Quality'),
        ('light_intensity', 'Light Intensity'),
    ]
    
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_enabled = models.BooleanField(default=True)
    
    # Condition
    metric = models.CharField(max_length=20, choices=METRICS)
    operator = models.CharField(max_length=10, choices=OPERATORS)
    threshold = models.FloatField()
    
    # Action
    actuator = models.ForeignKey(Actuator, on_delete=models.CASCADE, related_name='rules')
    action_turn_on = models.BooleanField(default=True, help_text="True=Turn ON, False=Turn OFF")
    power_level = models.IntegerField(default=100)
    
    # Timing
    cooldown_minutes = models.IntegerField(default=5, help_text="Minimum minutes between triggers")
    last_triggered = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        action = "ON" if self.action_turn_on else "OFF"
        return f"{self.name}: {self.metric} {self.operator} {self.threshold} → {self.actuator.name} {action}"
    
    class Meta:
        ordering = ['name']


class Alert(models.Model):
    """System alerts for threshold violations and anomalies"""
    SEVERITY_LEVELS = [
        ('INFO', 'Information'),
        ('WARNING', 'Warning'),
        ('CRITICAL', 'Critical'),
    ]
    
    ALERT_TYPES = [
        ('THRESHOLD', 'Threshold Exceeded'),
        ('SENSOR_OFFLINE', 'Sensor Offline'),
        ('ACTUATOR_FAULT', 'Actuator Fault'),
        ('SYSTEM', 'System Alert'),
    ]
    
    alert_type = models.CharField(max_length=20, choices=ALERT_TYPES)
    severity = models.CharField(max_length=20, choices=SEVERITY_LEVELS)
    title = models.CharField(max_length=200)
    message = models.TextField()
    sensor = models.ForeignKey(SensorNode, on_delete=models.SET_NULL, null=True, blank=True)
    actuator = models.ForeignKey(Actuator, on_delete=models.SET_NULL, null=True, blank=True)
    is_acknowledged = models.BooleanField(default=False)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"[{self.severity}] {self.title}"
    
    class Meta:
        ordering = ['-created_at']


class SystemConfig(models.Model):
    """System-wide configuration and thresholds"""
    key = models.CharField(max_length=100, unique=True)
    value = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.key}: {self.value}"
    
    @classmethod
    def get_value(cls, key, default=None):
        try:
            return cls.objects.get(key=key).value
        except cls.DoesNotExist:
            return default
