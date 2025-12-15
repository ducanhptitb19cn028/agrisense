from django.contrib import admin
from .models import SensorNode, SensorReading, Actuator, AutomationRule, Alert, SystemConfig


@admin.register(SensorNode)
class SensorNodeAdmin(admin.ModelAdmin):
    list_display = ['name', 'node_id', 'sensor_type', 'location', 'is_active', 'last_seen']
    list_filter = ['sensor_type', 'is_active']
    search_fields = ['name', 'node_id', 'location']


@admin.register(SensorReading)
class SensorReadingAdmin(admin.ModelAdmin):
    list_display = ['sensor', 'timestamp', 'temperature', 'humidity', 'soil_moisture', 'air_quality', 'light_intensity']
    list_filter = ['sensor', 'timestamp']
    date_hierarchy = 'timestamp'


@admin.register(Actuator)
class ActuatorAdmin(admin.ModelAdmin):
    list_display = ['name', 'actuator_id', 'actuator_type', 'is_active', 'mode', 'power_level']
    list_filter = ['actuator_type', 'is_active', 'mode']
    search_fields = ['name', 'actuator_id']


@admin.register(AutomationRule)
class AutomationRuleAdmin(admin.ModelAdmin):
    list_display = ['name', 'metric', 'operator', 'threshold', 'actuator', 'action_turn_on', 'is_enabled']
    list_filter = ['metric', 'is_enabled']


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ['title', 'alert_type', 'severity', 'is_acknowledged', 'created_at']
    list_filter = ['alert_type', 'severity', 'is_acknowledged']
    date_hierarchy = 'created_at'


@admin.register(SystemConfig)
class SystemConfigAdmin(admin.ModelAdmin):
    list_display = ['key', 'value', 'updated_at']
    search_fields = ['key']
