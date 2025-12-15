"""
Cloud API Views for AgriSense

These views are for the CLOUD Django instance running on OpenStack.
They handle:
- Batch data ingestion from edge gateways
- Configuration management for edge devices
- Analytics and reporting
- Multi-edge aggregation
"""

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from django.db.models import Avg, Max, Min, Count, Sum
from django.db.models.functions import TruncHour, TruncDay
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from datetime import timedelta
import json
import logging

from .models import SensorNode, SensorReading, Actuator, Alert, SystemConfig

logger = logging.getLogger(__name__)


# ============== Health Check ==============

@api_view(['GET'])
def cloud_health(request):
    """Health check endpoint for edge gateways"""
    return Response({
        'status': 'healthy',
        'service': 'agrisense-cloud',
        'timestamp': timezone.now().isoformat(),
        'version': '1.0.0'
    })


# ============== Batch Data Ingestion ==============

@api_view(['POST'])
def ingest_batch(request):
    """
    Ingest a batch of sensor readings from an edge gateway.
    
    Expected payload:
    {
        "edge_id": "edge-rpi-001",
        "edge_name": "Greenhouse Gateway",
        "readings": [
            {
                "node_id": "ESP32-001",
                "temperature": 25.5,
                "humidity": 65.0,
                "soil_moisture": 45.0,
                "timestamp": "2024-01-15T10:30:00Z"
            },
            ...
        ],
        "batch_time": "2024-01-15T10:35:00Z"
    }
    """
    try:
        data = request.data
        edge_id = data.get('edge_id', 'unknown')
        edge_name = data.get('edge_name', 'Unknown Edge')
        readings = data.get('readings', [])
        
        if not readings:
            return Response(
                {'error': 'No readings in batch'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        created_count = 0
        errors = []
        
        for reading_data in readings:
            try:
                node_id = reading_data.get('node_id')
                if not node_id:
                    continue
                
                # Prefix node_id with edge_id for uniqueness across edges
                full_node_id = f"{edge_id}/{node_id}"
                
                # Get or create sensor node
                sensor, created = SensorNode.objects.get_or_create(
                    node_id=full_node_id,
                    defaults={
                        'name': f"{node_id} ({edge_name})",
                        'sensor_type': 'TEMP_HUM',
                        'location': f"Edge: {edge_id}",
                        'is_active': True
                    }
                )
                
                # Update last seen
                sensor.last_seen = timezone.now()
                sensor.save(update_fields=['last_seen'])
                
                # Parse timestamp or use current time
                timestamp = reading_data.get('timestamp')
                if timestamp:
                    from django.utils.dateparse import parse_datetime
                    timestamp = parse_datetime(timestamp) or timezone.now()
                else:
                    timestamp = timezone.now()
                
                # Create reading
                SensorReading.objects.create(
                    sensor=sensor,
                    timestamp=timestamp,
                    temperature=reading_data.get('temperature'),
                    humidity=reading_data.get('humidity'),
                    soil_moisture=reading_data.get('soil_moisture'),
                    air_quality=reading_data.get('air_quality'),
                    light_intensity=reading_data.get('light_intensity')
                )
                
                created_count += 1
                
            except Exception as e:
                errors.append(str(e))
                logger.error(f"Error processing reading: {e}")
        
        # Log batch receipt
        logger.info(f"Received batch from {edge_id}: {created_count}/{len(readings)} readings")
        
        # Update edge status
        _update_edge_status(edge_id, edge_name, len(readings))
        
        return Response({
            'status': 'success',
            'received': len(readings),
            'created': created_count,
            'errors': errors[:5] if errors else None  # Limit error messages
        }, status=status.HTTP_201_CREATED)
        
    except Exception as e:
        logger.error(f"Batch ingestion error: {e}")
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


def _update_edge_status(edge_id: str, edge_name: str, reading_count: int):
    """Update edge gateway status in SystemConfig"""
    key = f"edge_status_{edge_id}"
    value = json.dumps({
        'edge_id': edge_id,
        'edge_name': edge_name,
        'last_sync': timezone.now().isoformat(),
        'readings_received': reading_count,
        'status': 'online'
    })
    
    SystemConfig.objects.update_or_create(
        key=key,
        defaults={'value': value, 'description': f'Status for edge {edge_id}'}
    )


# ============== Edge Configuration ==============

@api_view(['GET'])
def edge_config(request, edge_id):
    """
    Get configuration for an edge gateway.
    Edge devices poll this to get updated thresholds, rules, etc.
    """
    try:
        # Get global thresholds
        thresholds = {}
        threshold_keys = [
            'threshold_temp_high', 'threshold_temp_low',
            'threshold_humidity_high', 'threshold_humidity_low',
            'threshold_soil_low', 'threshold_soil_high'
        ]
        
        for key in threshold_keys:
            config = SystemConfig.objects.filter(key=key).first()
            if config:
                thresholds[key] = float(config.value)
        
        # Get pending actuator commands for this edge
        commands_key = f"pending_commands_{edge_id}"
        commands_config = SystemConfig.objects.filter(key=commands_key).first()
        pending_commands = []
        
        if commands_config:
            pending_commands = json.loads(commands_config.value)
            # Clear pending commands after retrieval
            commands_config.delete()
        
        return Response({
            'edge_id': edge_id,
            'thresholds': thresholds,
            'actuator_commands': pending_commands,
            'sync_interval': 60,
            'updated_at': timezone.now().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Config retrieval error: {e}")
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


@api_view(['POST'])
def update_edge_config(request, edge_id):
    """Update configuration for an edge gateway (from cloud admin)"""
    try:
        data = request.data
        
        # Update thresholds
        if 'thresholds' in data:
            for key, value in data['thresholds'].items():
                SystemConfig.objects.update_or_create(
                    key=key,
                    defaults={'value': str(value)}
                )
        
        # Queue actuator command
        if 'actuator_command' in data:
            commands_key = f"pending_commands_{edge_id}"
            existing = SystemConfig.objects.filter(key=commands_key).first()
            
            if existing:
                commands = json.loads(existing.value)
            else:
                commands = []
            
            commands.append({
                **data['actuator_command'],
                'queued_at': timezone.now().isoformat()
            })
            
            SystemConfig.objects.update_or_create(
                key=commands_key,
                defaults={'value': json.dumps(commands)}
            )
        
        return Response({'status': 'updated'})
        
    except Exception as e:
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


# ============== Multi-Edge Analytics ==============

@api_view(['GET'])
def cloud_analytics(request):
    """
    Get aggregated analytics across all edge gateways.
    For cloud dashboard displaying farm-wide statistics.
    """
    hours = int(request.query_params.get('hours', 24))
    since = timezone.now() - timedelta(hours=hours)
    
    # Overall statistics
    readings = SensorReading.objects.filter(timestamp__gte=since)
    
    overall_stats = readings.aggregate(
        avg_temp=Avg('temperature'),
        max_temp=Max('temperature'),
        min_temp=Min('temperature'),
        avg_humidity=Avg('humidity'),
        avg_soil=Avg('soil_moisture'),
        total_readings=Count('id')
    )
    
    # Per-edge statistics
    edge_stats = []
    for config in SystemConfig.objects.filter(key__startswith='edge_status_'):
        try:
            edge_data = json.loads(config.value)
            edge_id = edge_data['edge_id']
            
            # Get readings for this edge
            edge_readings = readings.filter(
                sensor__node_id__startswith=f"{edge_id}/"
            ).aggregate(
                avg_temp=Avg('temperature'),
                reading_count=Count('id')
            )
            
            edge_stats.append({
                **edge_data,
                'stats': edge_readings
            })
        except:
            pass
    
    # Hourly trends (for charts)
    hourly_trends = readings.annotate(
        hour=TruncHour('timestamp')
    ).values('hour').annotate(
        avg_temp=Avg('temperature'),
        avg_humidity=Avg('humidity'),
        count=Count('id')
    ).order_by('hour')
    
    return Response({
        'period_hours': hours,
        'overall': overall_stats,
        'edges': edge_stats,
        'hourly_trends': list(hourly_trends),
        'generated_at': timezone.now().isoformat()
    })


@api_view(['GET'])
def edge_list(request):
    """List all registered edge gateways"""
    edges = []
    
    for config in SystemConfig.objects.filter(key__startswith='edge_status_'):
        try:
            edge_data = json.loads(config.value)
            
            # Check if online (last sync within 5 minutes)
            from django.utils.dateparse import parse_datetime
            last_sync = parse_datetime(edge_data.get('last_sync', ''))
            if last_sync:
                is_online = (timezone.now() - last_sync).seconds < 300
            else:
                is_online = False
            
            edge_data['is_online'] = is_online
            edges.append(edge_data)
        except:
            pass
    
    return Response({
        'count': len(edges),
        'edges': edges
    })


# ============== Alert Aggregation ==============

@api_view(['POST'])
def ingest_alerts(request):
    """Ingest alerts from edge gateways"""
    try:
        data = request.data
        edge_id = data.get('edge_id', 'unknown')
        alerts = data.get('alerts', [])
        
        created_count = 0
        
        for alert_data in alerts:
            Alert.objects.create(
                alert_type=alert_data.get('alert_type', 'SYSTEM'),
                severity=alert_data.get('severity', 'INFO'),
                title=f"[{edge_id}] {alert_data.get('title', 'Alert')}",
                message=alert_data.get('message', ''),
            )
            created_count += 1
        
        return Response({
            'status': 'success',
            'created': created_count
        }, status=status.HTTP_201_CREATED)
        
    except Exception as e:
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


# ============== Remote Actuator Control ==============

@api_view(['POST'])
def remote_actuator_control(request):
    """
    Send actuator command from cloud to edge.
    Command is queued and retrieved by edge on next sync.
    """
    try:
        data = request.data
        edge_id = data.get('edge_id')
        actuator = data.get('actuator')
        action = data.get('action')
        
        if not all([edge_id, actuator, action]):
            return Response(
                {'error': 'Missing required fields: edge_id, actuator, action'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Queue command for edge
        commands_key = f"pending_commands_{edge_id}"
        existing = SystemConfig.objects.filter(key=commands_key).first()
        
        if existing:
            commands = json.loads(existing.value)
        else:
            commands = []
        
        command = {
            'actuator': actuator,
            'action': action,
            'power_level': data.get('power_level', 100),
            'source': 'cloud',
            'queued_at': timezone.now().isoformat()
        }
        
        commands.append(command)
        
        SystemConfig.objects.update_or_create(
            key=commands_key,
            defaults={'value': json.dumps(commands)}
        )
        
        logger.info(f"Queued command for {edge_id}: {actuator} -> {action}")
        
        return Response({
            'status': 'queued',
            'command': command
        })
        
    except Exception as e:
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
