from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
import random

from monitoring.models import SensorNode, SensorReading, Actuator, AutomationRule, Alert


class Command(BaseCommand):
    help = 'Populate database with demo sensors, actuators, and sample readings'

    def handle(self, *args, **options):
        self.stdout.write('Creating demo data...')
        
        # Create Sensors
        sensors_data = [
            {'node_id': 'ESP32-TH-001', 'name': 'Greenhouse Temp/Humidity', 'sensor_type': 'TEMP_HUM', 'location': 'Greenhouse Zone A - Canopy Level'},
            {'node_id': 'ESP32-TH-002', 'name': 'Field Temp/Humidity', 'sensor_type': 'TEMP_HUM', 'location': 'Open Field - Plot B'},
            {'node_id': 'ESP32-SOIL-001', 'name': 'Tomato Bed Moisture', 'sensor_type': 'SOIL', 'location': 'Greenhouse - Tomato Section'},
            {'node_id': 'ESP32-SOIL-002', 'name': 'Lettuce Bed Moisture', 'sensor_type': 'SOIL', 'location': 'Greenhouse - Lettuce Section'},
            {'node_id': 'ESP32-AIR-001', 'name': 'Air Quality Monitor', 'sensor_type': 'AIR', 'location': 'Greenhouse - Central'},
            {'node_id': 'ESP32-LUX-001', 'name': 'Light Sensor', 'sensor_type': 'LIGHT', 'location': 'Greenhouse - Roof Level'},
        ]
        
        sensors = []
        for data in sensors_data:
            sensor, created = SensorNode.objects.get_or_create(
                node_id=data['node_id'],
                defaults={
                    'name': data['name'],
                    'sensor_type': data['sensor_type'],
                    'location': data['location'],
                    'is_active': True,
                    'last_seen': timezone.now()
                }
            )
            sensors.append(sensor)
            if created:
                self.stdout.write(f'  Created sensor: {sensor.name}')
        
        # Create Actuators
        actuators_data = [
            {'actuator_id': 'VALVE-001', 'name': 'Main Irrigation Valve', 'actuator_type': 'IRRIGATION', 'location': 'Greenhouse - Water Main'},
            {'actuator_id': 'VALVE-002', 'name': 'Drip System Pump', 'actuator_type': 'IRRIGATION', 'location': 'Tomato Section'},
            {'actuator_id': 'FAN-001', 'name': 'Exhaust Fan 1', 'actuator_type': 'VENTILATION', 'location': 'Greenhouse - North Wall'},
            {'actuator_id': 'FAN-002', 'name': 'Circulation Fan', 'actuator_type': 'VENTILATION', 'location': 'Greenhouse - Center'},
            {'actuator_id': 'LIGHT-001', 'name': 'Grow Lights Zone A', 'actuator_type': 'LIGHTING', 'location': 'Greenhouse - Zone A'},
            {'actuator_id': 'HEAT-001', 'name': 'Greenhouse Heater', 'actuator_type': 'HEATER', 'location': 'Greenhouse - South Corner'},
        ]
        
        actuators = []
        for data in actuators_data:
            actuator, created = Actuator.objects.get_or_create(
                actuator_id=data['actuator_id'],
                defaults={
                    'name': data['name'],
                    'actuator_type': data['actuator_type'],
                    'location': data['location'],
                    'mode': 'AUTO'
                }
            )
            actuators.append(actuator)
            if created:
                self.stdout.write(f'  Created actuator: {actuator.name}')
        
        # Create Automation Rules
        rules_data = [
            {
                'name': 'Low Moisture Irrigation',
                'description': 'Start irrigation when soil moisture drops below 30%',
                'metric': 'soil_moisture',
                'operator': 'LT',
                'threshold': 30,
                'actuator': actuators[0],  # Main Irrigation Valve
                'action_turn_on': True,
                'power_level': 100,
                'cooldown_minutes': 15
            },
            {
                'name': 'High Temperature Ventilation',
                'description': 'Turn on exhaust fan when temperature exceeds 30°C',
                'metric': 'temperature',
                'operator': 'GT',
                'threshold': 30,
                'actuator': actuators[2],  # Exhaust Fan
                'action_turn_on': True,
                'power_level': 100,
                'cooldown_minutes': 5
            },
            {
                'name': 'Low Light Supplement',
                'description': 'Turn on grow lights when light intensity is below 10000 lux',
                'metric': 'light_intensity',
                'operator': 'LT',
                'threshold': 10000,
                'actuator': actuators[4],  # Grow Lights
                'action_turn_on': True,
                'power_level': 80,
                'cooldown_minutes': 30
            },
            {
                'name': 'Cold Protection',
                'description': 'Turn on heater when temperature drops below 15°C',
                'metric': 'temperature',
                'operator': 'LT',
                'threshold': 15,
                'actuator': actuators[5],  # Heater
                'action_turn_on': True,
                'power_level': 100,
                'cooldown_minutes': 10
            },
        ]
        
        for data in rules_data:
            rule, created = AutomationRule.objects.get_or_create(
                name=data['name'],
                defaults=data
            )
            if created:
                self.stdout.write(f'  Created rule: {rule.name}')
        
        # Generate sample readings for the last 24 hours
        self.stdout.write('Generating sample sensor readings...')
        now = timezone.now()
        readings_count = 0
        
        for hours_ago in range(24, 0, -1):
            for minutes in [0, 15, 30, 45]:
                timestamp = now - timedelta(hours=hours_ago, minutes=minutes)
                
                # Generate realistic sensor data with some variation
                base_temp = 22 + 5 * (1 - abs(12 - hours_ago) / 12)  # Warmer during day
                base_humidity = 65 - 10 * (1 - abs(12 - hours_ago) / 12)  # Lower during day
                base_light = 30000 if 6 <= (24 - hours_ago) <= 18 else 500  # Day/night
                
                for sensor in sensors:
                    reading_data = {
                        'sensor': sensor,
                        'timestamp': timestamp,
                    }
                    
                    if sensor.sensor_type == 'TEMP_HUM':
                        reading_data['temperature'] = round(base_temp + random.uniform(-2, 2), 1)
                        reading_data['humidity'] = round(base_humidity + random.uniform(-5, 5), 1)
                    elif sensor.sensor_type == 'SOIL':
                        reading_data['soil_moisture'] = round(random.uniform(25, 70), 1)
                    elif sensor.sensor_type == 'AIR':
                        reading_data['air_quality'] = round(random.uniform(150, 400), 0)
                    elif sensor.sensor_type == 'LIGHT':
                        reading_data['light_intensity'] = round(base_light + random.uniform(-5000, 5000), 0)
                    
                    SensorReading.objects.create(**reading_data)
                    readings_count += 1
        
        self.stdout.write(f'  Created {readings_count} sensor readings')
        
        # Create sample alerts
        Alert.objects.get_or_create(
            title='High Temperature Warning',
            defaults={
                'alert_type': 'THRESHOLD',
                'severity': 'WARNING',
                'message': 'Temperature in Greenhouse Zone A reached 32°C',
                'sensor': sensors[0]
            }
        )
        
        Alert.objects.get_or_create(
            title='Low Soil Moisture Alert',
            defaults={
                'alert_type': 'THRESHOLD',
                'severity': 'CRITICAL',
                'message': 'Soil moisture in Tomato Bed dropped to 22%. Irrigation activated.',
                'sensor': sensors[2],
                'actuator': actuators[0]
            }
        )
        
        self.stdout.write(self.style.SUCCESS('Demo data created successfully!'))
