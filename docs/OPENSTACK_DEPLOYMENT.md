# OpenStack Cloud Deployment Guide for AgriSense

This guide covers deploying the AgriSense cloud component on OpenStack and configuring asynchronous sync with Raspberry Pi edge gateways.

## Architecture Overview

```
                            ┌─────────────────────────────────────┐
                            │         OpenStack Cloud             │
                            │                                     │
   ┌──────────────────┐     │  ┌─────────────┐  ┌─────────────┐  │
   │  Raspberry Pi    │     │  │   Nova VM   │  │   Swift     │  │
   │  (Edge Gateway)  │────────│  Django +   │  │  Object     │  │
   │                  │ HTTPS  │  PostgreSQL │  │  Storage    │  │
   │  - Node-RED      │     │  └─────────────┘  └─────────────┘  │
   │  - Django (Edge) │     │                                     │
   │  - SQLite        │     │  ┌─────────────┐  ┌─────────────┐  │
   │  - MQTT Broker   │     │  │  Keystone   │  │  Neutron    │  │
   └──────────────────┘     │  │   (Auth)    │  │  (Network)  │  │
           │                │  └─────────────┘  └─────────────┘  │
           │                └─────────────────────────────────────┘
           │
   ┌───────┴───────┐
   │  ESP32 Nodes  │
   │  (Sensors)    │
   └───────────────┘
```

## Prerequisites

- OpenStack cloud access (Nova, Keystone, Neutron, optionally Swift)
- Ubuntu 22.04 base image
- Security group allowing ports 22, 80, 443, 8000
- Floating IP for public access

## Part 1: OpenStack VM Deployment

### 1.1 Create Security Group

```bash
# Create security group
openstack security group create agrisense-cloud --description "AgriSense Cloud Security Group"

# Allow SSH
openstack security group rule create agrisense-cloud --protocol tcp --dst-port 22:22 --remote-ip 0.0.0.0/0

# Allow HTTP/HTTPS
openstack security group rule create agrisense-cloud --protocol tcp --dst-port 80:80 --remote-ip 0.0.0.0/0
openstack security group rule create agrisense-cloud --protocol tcp --dst-port 443:443 --remote-ip 0.0.0.0/0

# Allow Django (development)
openstack security group rule create agrisense-cloud --protocol tcp --dst-port 8000:8000 --remote-ip 0.0.0.0/0
```

### 1.2 Create SSH Key Pair

```bash
openstack keypair create agrisense-key > agrisense-key.pem
chmod 600 agrisense-key.pem
```

### 1.3 Launch Instance

```bash
# Find Ubuntu image
openstack image list | grep -i ubuntu

# Find flavor (2GB+ RAM recommended)
openstack flavor list

# Create instance
openstack server create \
    --image ubuntu-22.04 \
    --flavor m1.medium \
    --key-name agrisense-key \
    --security-group agrisense-cloud \
    --network private \
    agrisense-cloud

# Allocate and assign floating IP
openstack floating ip create public
openstack server add floating ip agrisense-cloud <FLOATING_IP>
```

### 1.4 Connect to Instance

```bash
ssh -i agrisense-key.pem ubuntu@<FLOATING_IP>
```

## Part 2: Cloud Server Setup

### 2.1 Install System Dependencies

```bash
sudo apt update && sudo apt upgrade -y

# Install Python and PostgreSQL
sudo apt install -y python3 python3-pip python3-venv \
    postgresql postgresql-contrib \
    nginx supervisor \
    git curl

# Install Redis (for async tasks)
sudo apt install -y redis-server
sudo systemctl enable redis-server
```

### 2.2 Setup PostgreSQL

```bash
# Create database and user
sudo -u postgres psql << EOF
CREATE DATABASE agrisense;
CREATE USER agrisense WITH PASSWORD 'your-secure-password';
ALTER ROLE agrisense SET client_encoding TO 'utf8';
ALTER ROLE agrisense SET default_transaction_isolation TO 'read committed';
ALTER ROLE agrisense SET timezone TO 'UTC';
GRANT ALL PRIVILEGES ON DATABASE agrisense TO agrisense;
EOF
```

### 2.3 Deploy AgriSense Cloud

```bash
# Create app directory
sudo mkdir -p /opt/agrisense
sudo chown ubuntu:ubuntu /opt/agrisense
cd /opt/agrisense

# Clone or upload project
# Option A: Git clone
git clone https://github.com/yourusername/agrisense.git .

# Option B: Upload zip and extract
# scp agrisense.zip ubuntu@<FLOATING_IP>:~
# unzip ~/agrisense.zip -d /opt/agrisense

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install --upgrade pip
pip install django djangorestframework psycopg2-binary gunicorn aiohttp
```

### 2.4 Configure Django for Cloud

Create `/opt/agrisense/agrisense/settings_cloud.py`:

```python
"""
Cloud-specific Django settings for OpenStack deployment
"""

from .settings import *

DEBUG = False

ALLOWED_HOSTS = ['*']  # Configure properly for production

# PostgreSQL Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'agrisense',
        'USER': 'agrisense',
        'PASSWORD': 'your-secure-password',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}

# Static files
STATIC_ROOT = '/opt/agrisense/static/'

# Security settings for production
SECURE_BROWSER_XSS_FILTER = True
X_FRAME_OPTIONS = 'DENY'
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True

# Cloud-specific settings
CLOUD_MODE = True
EDGE_MODE = False

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'file': {
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': '/var/log/agrisense/django.log',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['file'],
            'level': 'INFO',
            'propagate': True,
        },
        'monitoring': {
            'handlers': ['file'],
            'level': 'INFO',
            'propagate': True,
        },
    },
}
```

### 2.5 Initialize Database

```bash
cd /opt/agrisense
source venv/bin/activate

export DJANGO_SETTINGS_MODULE=agrisense.settings_cloud

python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
```

### 2.6 Configure Gunicorn

Create `/opt/agrisense/gunicorn.conf.py`:

```python
bind = "127.0.0.1:8000"
workers = 4
worker_class = "sync"
timeout = 120
keepalive = 5
errorlog = "/var/log/agrisense/gunicorn-error.log"
accesslog = "/var/log/agrisense/gunicorn-access.log"
loglevel = "info"
```

### 2.7 Configure Supervisor

Create `/etc/supervisor/conf.d/agrisense.conf`:

```ini
[program:agrisense]
command=/opt/agrisense/venv/bin/gunicorn -c /opt/agrisense/gunicorn.conf.py agrisense.wsgi:application
directory=/opt/agrisense
user=ubuntu
autostart=true
autorestart=true
redirect_stderr=true
stdout_logfile=/var/log/agrisense/supervisor.log
environment=DJANGO_SETTINGS_MODULE="agrisense.settings_cloud"
```

```bash
# Create log directory
sudo mkdir -p /var/log/agrisense
sudo chown ubuntu:ubuntu /var/log/agrisense

# Start supervisor
sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl start agrisense
```

### 2.8 Configure Nginx

Create `/etc/nginx/sites-available/agrisense`:

```nginx
server {
    listen 80;
    server_name _;

    location /static/ {
        alias /opt/agrisense/static/;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 300s;
        proxy_read_timeout 300s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/agrisense /etc/nginx/sites-enabled/
sudo rm /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx
```

## Part 3: Edge Gateway Configuration (Raspberry Pi)

### 3.1 Configure Cloud Sync

Edit `/opt/agrisense/agrisense/settings.py` on Raspberry Pi:

```python
# Add cloud configuration
CLOUD_API_ENDPOINT = 'http://<CLOUD_FLOATING_IP>'  # or https:// with SSL
CLOUD_SYNC_INTERVAL = 60  # seconds
CLOUD_BATCH_SIZE = 100

# OpenStack Authentication (if using Keystone)
OPENSTACK_AUTH_URL = 'http://<KEYSTONE_IP>:5000/v3'
OPENSTACK_USERNAME = 'agrisense'
OPENSTACK_PASSWORD = 'your-password'
OPENSTACK_PROJECT = 'agrisense'

# Edge Identity
EDGE_ID = 'edge-rpi-001'
EDGE_NAME = 'Greenhouse Edge Gateway'
EDGE_LOCATION = 'Farm A - Greenhouse 1'
```

### 3.2 Start Cloud Sync Service

Create a systemd service for cloud sync on Raspberry Pi:

```bash
# Create service file
sudo tee /etc/systemd/system/agrisense-sync.service << EOF
[Unit]
Description=AgriSense Cloud Sync Service
After=network.target agrisense.service

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/agrisense
ExecStart=/home/pi/agrisense/venv/bin/python -m monitoring.cloud_sync --start
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable agrisense-sync
sudo systemctl start agrisense-sync
```

### 3.3 Test Connectivity

```bash
# From Raspberry Pi, test cloud connection
curl http://<CLOUD_FLOATING_IP>/api/health/

# Expected response:
# {"status": "healthy", "service": "agrisense-cloud", ...}
```

## Part 4: Node-RED Cloud Integration

Update Node-RED flows to also sync with cloud:

### 4.1 Add HTTP Request Node for Cloud Sync

In Node-RED, add a parallel flow to forward data to cloud:

```
[MQTT Sensor Data] → [Function: Prepare Batch] → [HTTP POST to Cloud]
```

Function node code:

```javascript
// Batch readings for cloud sync
const batchKey = 'cloud_batch';
let batch = flow.get(batchKey) || [];

batch.push(msg.payload);

// Send batch every 100 readings or 60 seconds
if (batch.length >= 100) {
    msg.payload = {
        edge_id: 'edge-rpi-001',
        edge_name: 'Greenhouse Gateway',
        readings: batch,
        batch_time: new Date().toISOString()
    };
    flow.set(batchKey, []);  // Clear batch
    return msg;
}

flow.set(batchKey, batch);
return null;  // Don't send yet
```

HTTP Request node configuration:
- Method: POST
- URL: `http://<CLOUD_IP>/api/cloud/ingest-batch/`
- Headers: Content-Type: application/json

### 4.2 Pull Configuration from Cloud

Add a periodic inject → HTTP GET flow:

```
[Inject: every 5 min] → [HTTP GET /api/cloud/config/edge-rpi-001/] → [Apply Config]
```

## Part 5: Monitoring & Troubleshooting

### Check Cloud Service Status

```bash
# On cloud server
sudo supervisorctl status agrisense
sudo tail -f /var/log/agrisense/django.log

# Check Nginx
sudo tail -f /var/log/nginx/access.log
```

### Check Edge Sync Status

```bash
# On Raspberry Pi
sudo systemctl status agrisense-sync
journalctl -u agrisense-sync -f

# Check sync queue
cd /home/pi/agrisense
source venv/bin/activate
python -m monitoring.cloud_sync --status
```

### API Testing

```bash
# Test batch ingestion
curl -X POST http://<CLOUD_IP>/api/cloud/ingest-batch/ \
  -H "Content-Type: application/json" \
  -d '{
    "edge_id": "edge-rpi-001",
    "edge_name": "Test Gateway",
    "readings": [
      {"node_id": "ESP32-001", "temperature": 25.5, "humidity": 65.0}
    ]
  }'

# Get edge list
curl http://<CLOUD_IP>/api/cloud/edges/

# Get analytics
curl http://<CLOUD_IP>/api/cloud/analytics/?hours=24
```

## Part 6: SSL/TLS Configuration (Production)

### Using Let's Encrypt

```bash
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
```

### Update Edge Configuration

After enabling HTTPS, update Raspberry Pi settings:

```python
CLOUD_API_ENDPOINT = 'https://your-domain.com'
```

## Data Flow Summary

```
1. ESP32 sends data via MQTT to Raspberry Pi
2. Node-RED processes rules and triggers actuators
3. Django (Edge) stores data locally in SQLite
4. Cloud Sync Service batches readings asynchronously  
5. Batch uploaded to OpenStack Django via HTTPS
6. Cloud Django stores in PostgreSQL
7. Edge pulls config updates from cloud
8. Cloud can send remote commands to edge
```

## Troubleshooting

### Sync Not Working

1. Check network connectivity: `ping <CLOUD_IP>`
2. Check cloud health: `curl http://<CLOUD_IP>/api/health/`
3. Check sync queue: `python -m monitoring.cloud_sync --status`
4. Check logs: `journalctl -u agrisense-sync -f`

### High Latency

1. Increase batch size in settings
2. Reduce sync interval for non-critical data
3. Use compression for large batches

### Data Loss Prevention

The SQLite offline queue ensures no data loss:
- Readings queued even when cloud unreachable
- Automatic retry with exponential backoff
- Queue persists across restarts
