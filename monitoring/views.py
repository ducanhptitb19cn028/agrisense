from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Avg, Max, Min, Count
from django.views.decorators.csrf import csrf_exempt
from rest_framework import viewsets, status
from rest_framework.decorators import api_view, action
from rest_framework.response import Response
from datetime import timedelta
import json

from .models import SensorNode, SensorReading, Actuator, AutomationRule, Alert, SystemConfig
from .serializers import (
    SensorNodeSerializer, SensorReadingSerializer, SensorReadingCreateSerializer,
    ActuatorSerializer, ActuatorControlSerializer, AutomationRuleSerializer,
    AlertSerializer, DashboardStatsSerializer
)


# ============== Dashboard Views ==============

def dashboard(request):
    """Main dashboard view"""
    context = get_dashboard_context()
    return render(request, 'monitoring/dashboard.html', context)


def sensors_view(request):
    """Sensors management view"""
    sensors = SensorNode.objects.all()
    return render(request, 'monitoring/sensors.html', {'sensors': sensors})


def actuators_view(request):
    """Actuators control view"""
    actuators = Actuator.objects.all()
    return render(request, 'monitoring/actuators.html', {'actuators': actuators})


def alerts_view(request):
    """Alerts view"""
    alerts = Alert.objects.all()[:50]
    return render(request, 'monitoring/alerts.html', {'alerts': alerts})


def analytics_view(request):
    """Analytics and charts view"""
    return render(request, 'monitoring/analytics.html')


def rules_view(request):
    """Automation rules view"""
    rules = AutomationRule.objects.select_related('actuator').all()
    return render(request, 'monitoring/rules.html', {'rules': rules})


def get_dashboard_context():
    """Build dashboard context with stats and latest readings"""
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    
    # Get latest readings for each metric
    latest_readings = {}
    metrics = ['temperature', 'humidity', 'soil_moisture', 'air_quality', 'light_intensity']
    
    for metric in metrics:
        reading = SensorReading.objects.exclude(**{metric: None}).order_by('-timestamp').first()
        if reading:
            latest_readings[metric] = {
                'value': getattr(reading, metric),
                'timestamp': reading.timestamp,
                'sensor': reading.sensor.name
            }
    
    return {
        'total_sensors': SensorNode.objects.count(),
        'active_sensors': SensorNode.objects.filter(is_active=True).count(),
        'total_actuators': Actuator.objects.count(),
        'active_actuators': Actuator.objects.filter(is_active=True).count(),
        'unacknowledged_alerts': Alert.objects.filter(is_acknowledged=False).count(),
        'readings_today': SensorReading.objects.filter(timestamp__gte=today_start).count(),
        'latest_readings': latest_readings,
        'recent_alerts': Alert.objects.filter(is_acknowledged=False)[:5],
        'actuators': Actuator.objects.all(),
    }


# ============== API ViewSets ==============

class SensorNodeViewSet(viewsets.ModelViewSet):
    queryset = SensorNode.objects.all()
    serializer_class = SensorNodeSerializer
    
    @action(detail=True, methods=['get'])
    def readings(self, request, pk=None):
        """Get readings for a specific sensor"""
        sensor = self.get_object()
        hours = int(request.query_params.get('hours', 24))
        since = timezone.now() - timedelta(hours=hours)
        readings = sensor.readings.filter(timestamp__gte=since)
        serializer = SensorReadingSerializer(readings, many=True)
        return Response(serializer.data)


class SensorReadingViewSet(viewsets.ModelViewSet):
    queryset = SensorReading.objects.all()
    serializer_class = SensorReadingSerializer
    
    def get_queryset(self):
        queryset = SensorReading.objects.all()
        sensor_id = self.request.query_params.get('sensor')
        hours = self.request.query_params.get('hours')
        
        if sensor_id:
            queryset = queryset.filter(sensor_id=sensor_id)
        if hours:
            since = timezone.now() - timedelta(hours=int(hours))
            queryset = queryset.filter(timestamp__gte=since)
        
        return queryset[:1000]  # Limit results


class ActuatorViewSet(viewsets.ModelViewSet):
    queryset = Actuator.objects.all()
    serializer_class = ActuatorSerializer
    
    @action(detail=True, methods=['post'])
    def control(self, request, pk=None):
        """Control an actuator (ON/OFF/TOGGLE)"""
        actuator = self.get_object()
        serializer = ActuatorControlSerializer(data=request.data)
        
        if serializer.is_valid():
            action = serializer.validated_data['action']
            
            if action == 'ON':
                actuator.is_active = True
            elif action == 'OFF':
                actuator.is_active = False
            elif action == 'TOGGLE':
                actuator.is_active = not actuator.is_active
            
            if 'power_level' in serializer.validated_data:
                actuator.power_level = serializer.validated_data['power_level']
            if 'mode' in serializer.validated_data:
                actuator.mode = serializer.validated_data['mode']
            
            actuator.last_triggered = timezone.now()
            actuator.save()
            
            # Here you would publish to MQTT to actually control the hardware
            # publish_actuator_command(actuator)
            
            return Response(ActuatorSerializer(actuator).data)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class AutomationRuleViewSet(viewsets.ModelViewSet):
    queryset = AutomationRule.objects.all()
    serializer_class = AutomationRuleSerializer
    
    @action(detail=True, methods=['post'])
    def toggle(self, request, pk=None):
        """Toggle rule enabled/disabled"""
        rule = self.get_object()
        rule.is_enabled = not rule.is_enabled
        rule.save()
        return Response(AutomationRuleSerializer(rule).data)


class AlertViewSet(viewsets.ModelViewSet):
    queryset = Alert.objects.all()
    serializer_class = AlertSerializer
    
    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        """Acknowledge an alert"""
        alert = self.get_object()
        alert.is_acknowledged = True
        alert.acknowledged_at = timezone.now()
        alert.save()
        return Response(AlertSerializer(alert).data)
    
    @action(detail=False, methods=['post'])
    def acknowledge_all(self, request):
        """Acknowledge all alerts"""
        Alert.objects.filter(is_acknowledged=False).update(
            is_acknowledged=True,
            acknowledged_at=timezone.now()
        )
        return Response({'status': 'All alerts acknowledged'})


# ============== API Endpoints ==============

@api_view(['POST'])
def ingest_reading(request):
    """Ingest sensor reading from ESP32/MQTT"""
    serializer = SensorReadingCreateSerializer(data=request.data)
    
    if serializer.is_valid():
        data = serializer.validated_data
        
        # Find or create sensor
        try:
            sensor = SensorNode.objects.get(node_id=data['node_id'])
        except SensorNode.DoesNotExist:
            return Response(
                {'error': f"Sensor {data['node_id']} not found"},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Update sensor last_seen
        sensor.last_seen = timezone.now()
        sensor.save(update_fields=['last_seen'])
        
        # Create reading
        reading = SensorReading.objects.create(
            sensor=sensor,
            temperature=data.get('temperature'),
            humidity=data.get('humidity'),
            soil_moisture=data.get('soil_moisture'),
            air_quality=data.get('air_quality'),
            light_intensity=data.get('light_intensity'),
            timestamp=data.get('timestamp', timezone.now())
        )
        
        # Check automation rules
        evaluate_rules(reading)
        
        # Queue for cloud sync (async)
        try:
            from .cloud_sync import enqueue_for_cloud
            enqueue_for_cloud({
                'node_id': data['node_id'],
                'temperature': data.get('temperature'),
                'humidity': data.get('humidity'),
                'soil_moisture': data.get('soil_moisture'),
                'air_quality': data.get('air_quality'),
                'light_intensity': data.get('light_intensity'),
                'timestamp': reading.timestamp.isoformat()
            })
        except Exception as e:
            # Don't fail if cloud sync unavailable
            pass
        
        return Response(SensorReadingSerializer(reading).data, status=status.HTTP_201_CREATED)
    
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
def dashboard_stats(request):
    """Get dashboard statistics as JSON"""
    context = get_dashboard_context()
    
    # Convert datetime objects for JSON
    for metric, data in context['latest_readings'].items():
        if data and 'timestamp' in data:
            data['timestamp'] = data['timestamp'].isoformat()
    
    return Response({
        'total_sensors': context['total_sensors'],
        'active_sensors': context['active_sensors'],
        'total_actuators': context['total_actuators'],
        'active_actuators': context['active_actuators'],
        'unacknowledged_alerts': context['unacknowledged_alerts'],
        'readings_today': context['readings_today'],
        'latest_readings': context['latest_readings'],
    })


@api_view(['GET'])
def chart_data(request):
    """Get historical data for charts"""
    hours = int(request.query_params.get('hours', 24))
    metric = request.query_params.get('metric', 'temperature')
    
    since = timezone.now() - timedelta(hours=hours)
    readings = SensorReading.objects.filter(
        timestamp__gte=since
    ).exclude(**{metric: None}).order_by('timestamp')
    
    data = []
    for reading in readings:
        data.append({
            'timestamp': reading.timestamp.isoformat(),
            'value': getattr(reading, metric),
            'sensor': reading.sensor.name
        })
    
    return Response(data)


@api_view(['GET'])
def sensor_summary(request):
    """Get summary statistics for all sensors"""
    hours = int(request.query_params.get('hours', 24))
    since = timezone.now() - timedelta(hours=hours)
    
    summary = SensorReading.objects.filter(timestamp__gte=since).aggregate(
        avg_temp=Avg('temperature'),
        max_temp=Max('temperature'),
        min_temp=Min('temperature'),
        avg_humidity=Avg('humidity'),
        avg_soil_moisture=Avg('soil_moisture'),
        avg_air_quality=Avg('air_quality'),
        avg_light=Avg('light_intensity'),
        total_readings=Count('id')
    )
    
    return Response(summary)


# ============== Automation Engine ==============

def evaluate_rules(reading):
    """Evaluate automation rules against a new reading"""
    rules = AutomationRule.objects.filter(is_enabled=True)
    
    for rule in rules:
        value = getattr(reading, rule.metric, None)
        if value is None:
            continue
        
        # Check cooldown
        if rule.last_triggered:
            cooldown = timedelta(minutes=rule.cooldown_minutes)
            if timezone.now() - rule.last_triggered < cooldown:
                continue
        
        # Evaluate condition
        triggered = False
        if rule.operator == 'GT' and value > rule.threshold:
            triggered = True
        elif rule.operator == 'LT' and value < rule.threshold:
            triggered = True
        elif rule.operator == 'GTE' and value >= rule.threshold:
            triggered = True
        elif rule.operator == 'LTE' and value <= rule.threshold:
            triggered = True
        elif rule.operator == 'EQ' and value == rule.threshold:
            triggered = True
        
        if triggered:
            # Execute action
            actuator = rule.actuator
            actuator.is_active = rule.action_turn_on
            actuator.power_level = rule.power_level
            actuator.last_triggered = timezone.now()
            actuator.save()
            
            rule.last_triggered = timezone.now()
            rule.save(update_fields=['last_triggered'])
            
            # Create alert
            action = "activated" if rule.action_turn_on else "deactivated"
            Alert.objects.create(
                alert_type='THRESHOLD',
                severity='INFO',
                title=f"Rule Triggered: {rule.name}",
                message=f"{rule.metric} = {value} triggered rule. {actuator.name} {action}.",
                sensor=reading.sensor,
                actuator=actuator
            )


# ============== MQTT Simulation ==============

@api_view(['POST'])
def simulate_reading(request):
    """Generate simulated sensor reading for testing"""
    import random
    
    sensors = SensorNode.objects.filter(is_active=True)
    if not sensors.exists():
        return Response({'error': 'No active sensors'}, status=400)
    
    sensor = random.choice(list(sensors))
    
    reading = SensorReading.objects.create(
        sensor=sensor,
        temperature=round(random.uniform(18, 35), 1),
        humidity=round(random.uniform(40, 90), 1),
        soil_moisture=round(random.uniform(20, 80), 1),
        air_quality=round(random.uniform(100, 500), 0),
        light_intensity=round(random.uniform(1000, 50000), 0)
    )
    
    sensor.last_seen = timezone.now()
    sensor.save(update_fields=['last_seen'])
    
    evaluate_rules(reading)
    
    # Queue for cloud sync
    try:
        from .cloud_sync import enqueue_for_cloud
        enqueue_for_cloud({
            'node_id': sensor.node_id,
            'temperature': reading.temperature,
            'humidity': reading.humidity,
            'soil_moisture': reading.soil_moisture,
            'air_quality': reading.air_quality,
            'light_intensity': reading.light_intensity,
            'timestamp': reading.timestamp.isoformat()
        })
    except:
        pass
    
    return Response(SensorReadingSerializer(reading).data, status=201)


@api_view(['GET'])
def cloud_sync_status(request):
    """Get cloud sync service status"""
    try:
        from .cloud_sync import get_sync_status
        return Response(get_sync_status())
    except Exception as e:
        return Response({'error': str(e), 'running': False})
