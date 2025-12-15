"""
AgriSense Cloud Sync Service

Asynchronous data synchronization between Raspberry Pi (Edge) and OpenStack (Cloud).

Features:
- Async batch upload of sensor readings to cloud
- Automatic retry with exponential backoff
- Offline queue with SQLite buffer
- Cloud-to-edge sync for configurations
- Health monitoring and status reporting

Architecture:
    ┌─────────────────┐         ┌─────────────────┐
    │  Raspberry Pi   │  async  │    OpenStack    │
    │     (Edge)      │◄───────►│     (Cloud)     │
    │                 │  HTTPS  │                 │
    │  - Django       │         │  - Swift/S3     │
    │  - Node-RED     │         │  - Nova VM      │
    │  - SQLite       │         │  - PostgreSQL   │
    │  - MQTT Broker  │         │  - REST API     │
    └─────────────────┘         └─────────────────┘
"""

import asyncio
import aiohttp
import json
import logging
import sqlite3
import os
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, asdict
from enum import Enum
import hashlib
import threading
import queue

# Django setup for standalone usage
import django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'agrisense.settings')
django.setup()

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


# ============== Configuration ==============

@dataclass
class CloudConfig:
    """OpenStack cloud configuration"""
    # Keystone Authentication
    auth_url: str = "http://your-openstack:5000/v3"
    username: str = "agrisense"
    password: str = "your-password"
    project_name: str = "agrisense"
    domain_name: str = "default"
    
    # API Endpoints (auto-discovered or manual)
    api_endpoint: str = "http://your-cloud-api:8000"  # Cloud Django instance
    swift_endpoint: str = ""  # Object storage (optional)
    
    # Sync Settings
    sync_interval: int = 60  # seconds
    batch_size: int = 100  # readings per batch
    max_retries: int = 5
    retry_backoff: float = 2.0  # exponential backoff multiplier
    
    # Edge Identity
    edge_id: str = "edge-rpi-001"
    edge_name: str = "Greenhouse Edge Gateway"
    edge_location: str = "Farm A"


class SyncStatus(Enum):
    PENDING = "pending"
    SYNCING = "syncing"
    SYNCED = "synced"
    FAILED = "failed"


# ============== Offline Queue (SQLite Buffer) ==============

class OfflineQueue:
    """
    SQLite-based offline queue for storing readings when cloud is unavailable.
    Ensures no data loss during network outages.
    """
    
    def __init__(self, db_path: str = "sync_queue.db"):
        self.db_path = db_path
        self._init_db()
    
    def _init_db(self):
        """Initialize SQLite database for offline queue"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Queue for sensor readings
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS reading_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data JSON NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                status TEXT DEFAULT 'pending',
                retry_count INTEGER DEFAULT 0,
                last_error TEXT,
                synced_at TIMESTAMP
            )
        ''')
        
        # Queue for alerts
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS alert_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data JSON NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                status TEXT DEFAULT 'pending',
                retry_count INTEGER DEFAULT 0,
                synced_at TIMESTAMP
            )
        ''')
        
        # Sync status tracking
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sync_status (
                id INTEGER PRIMARY KEY,
                last_sync TIMESTAMP,
                last_success TIMESTAMP,
                pending_count INTEGER DEFAULT 0,
                failed_count INTEGER DEFAULT 0,
                cloud_reachable BOOLEAN DEFAULT 0
            )
        ''')
        
        # Initialize sync status row
        cursor.execute('''
            INSERT OR IGNORE INTO sync_status (id) VALUES (1)
        ''')
        
        conn.commit()
        conn.close()
    
    def enqueue_reading(self, reading_data: Dict) -> int:
        """Add a sensor reading to the sync queue"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute(
            'INSERT INTO reading_queue (data) VALUES (?)',
            (json.dumps(reading_data),)
        )
        
        queue_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        logger.debug(f"Enqueued reading {queue_id}")
        return queue_id
    
    def enqueue_alert(self, alert_data: Dict) -> int:
        """Add an alert to the sync queue"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute(
            'INSERT INTO alert_queue (data) VALUES (?)',
            (json.dumps(alert_data),)
        )
        
        queue_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        return queue_id
    
    def get_pending_readings(self, limit: int = 100) -> List[Dict]:
        """Get pending readings for sync"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, data FROM reading_queue 
            WHERE status = 'pending' OR (status = 'failed' AND retry_count < 5)
            ORDER BY created_at ASC
            LIMIT ?
        ''', (limit,))
        
        results = []
        for row in cursor.fetchall():
            results.append({
                'queue_id': row[0],
                'data': json.loads(row[1])
            })
        
        conn.close()
        return results
    
    def mark_synced(self, queue_ids: List[int]):
        """Mark readings as successfully synced"""
        if not queue_ids:
            return
            
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        placeholders = ','.join('?' * len(queue_ids))
        cursor.execute(f'''
            UPDATE reading_queue 
            SET status = 'synced', synced_at = CURRENT_TIMESTAMP
            WHERE id IN ({placeholders})
        ''', queue_ids)
        
        conn.commit()
        conn.close()
        
        logger.info(f"Marked {len(queue_ids)} readings as synced")
    
    def mark_failed(self, queue_ids: List[int], error: str):
        """Mark readings as failed"""
        if not queue_ids:
            return
            
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        placeholders = ','.join('?' * len(queue_ids))
        cursor.execute(f'''
            UPDATE reading_queue 
            SET status = 'failed', retry_count = retry_count + 1, last_error = ?
            WHERE id IN ({placeholders})
        ''', [error] + queue_ids)
        
        conn.commit()
        conn.close()
    
    def get_queue_stats(self) -> Dict:
        """Get queue statistics"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT 
                COUNT(*) as total,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) as pending,
                SUM(CASE WHEN status = 'synced' THEN 1 ELSE 0 END) as synced,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed
            FROM reading_queue
        ''')
        
        row = cursor.fetchone()
        conn.close()
        
        return {
            'total': row[0] or 0,
            'pending': row[1] or 0,
            'synced': row[2] or 0,
            'failed': row[3] or 0
        }
    
    def cleanup_old_synced(self, days: int = 7):
        """Remove old synced records to save space"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            DELETE FROM reading_queue 
            WHERE status = 'synced' 
            AND synced_at < datetime('now', ?)
        ''', (f'-{days} days',))
        
        deleted = cursor.rowcount
        conn.commit()
        conn.close()
        
        logger.info(f"Cleaned up {deleted} old synced records")
        return deleted


# ============== OpenStack Authentication ==============

class OpenStackAuth:
    """
    Keystone authentication handler for OpenStack.
    Manages token lifecycle and automatic refresh.
    """
    
    def __init__(self, config: CloudConfig):
        self.config = config
        self.token: Optional[str] = None
        self.token_expires: Optional[datetime] = None
        self.catalog: Dict = {}
    
    async def authenticate(self, session: aiohttp.ClientSession) -> bool:
        """Authenticate with Keystone and get token"""
        auth_data = {
            "auth": {
                "identity": {
                    "methods": ["password"],
                    "password": {
                        "user": {
                            "name": self.config.username,
                            "domain": {"name": self.config.domain_name},
                            "password": self.config.password
                        }
                    }
                },
                "scope": {
                    "project": {
                        "name": self.config.project_name,
                        "domain": {"name": self.config.domain_name}
                    }
                }
            }
        }
        
        try:
            async with session.post(
                f"{self.config.auth_url}/auth/tokens",
                json=auth_data,
                timeout=aiohttp.ClientTimeout(total=30)
            ) as response:
                if response.status == 201:
                    self.token = response.headers.get('X-Subject-Token')
                    data = await response.json()
                    
                    # Parse expiration
                    expires_str = data['token']['expires_at']
                    self.token_expires = datetime.fromisoformat(
                        expires_str.replace('Z', '+00:00')
                    )
                    
                    # Store service catalog
                    self.catalog = {
                        svc['type']: svc['endpoints']
                        for svc in data['token'].get('catalog', [])
                    }
                    
                    logger.info("OpenStack authentication successful")
                    return True
                else:
                    logger.error(f"Authentication failed: {response.status}")
                    return False
                    
        except Exception as e:
            logger.error(f"Authentication error: {e}")
            return False
    
    def is_token_valid(self) -> bool:
        """Check if current token is still valid"""
        if not self.token or not self.token_expires:
            return False
        
        # Refresh if expiring in less than 5 minutes
        return datetime.now(self.token_expires.tzinfo) < (
            self.token_expires - timedelta(minutes=5)
        )
    
    def get_headers(self) -> Dict:
        """Get authentication headers for API requests"""
        return {
            'X-Auth-Token': self.token,
            'Content-Type': 'application/json'
        }


# ============== Cloud Sync Service ==============

class CloudSyncService:
    """
    Asynchronous cloud synchronization service.
    Handles bidirectional data sync between edge and cloud.
    """
    
    def __init__(self, config: CloudConfig):
        self.config = config
        self.queue = OfflineQueue()
        self.auth = OpenStackAuth(config)
        self._running = False
        self._session: Optional[aiohttp.ClientSession] = None
        
        # Statistics
        self.stats = {
            'total_synced': 0,
            'total_failed': 0,
            'last_sync': None,
            'last_error': None,
            'cloud_reachable': False
        }
    
    async def start(self):
        """Start the sync service"""
        self._running = True
        self._session = aiohttp.ClientSession()
        
        logger.info("Cloud sync service starting...")
        
        # Main sync loop
        while self._running:
            try:
                await self._sync_cycle()
            except Exception as e:
                logger.error(f"Sync cycle error: {e}")
                self.stats['last_error'] = str(e)
            
            await asyncio.sleep(self.config.sync_interval)
        
        await self._session.close()
        logger.info("Cloud sync service stopped")
    
    async def stop(self):
        """Stop the sync service"""
        self._running = False
    
    async def _sync_cycle(self):
        """Execute one sync cycle"""
        logger.debug("Starting sync cycle...")
        
        # Check cloud connectivity
        cloud_reachable = await self._check_cloud_health()
        self.stats['cloud_reachable'] = cloud_reachable
        
        if not cloud_reachable:
            logger.warning("Cloud unreachable, skipping sync")
            return
        
        # Ensure authenticated
        if not self.auth.is_token_valid():
            if not await self.auth.authenticate(self._session):
                logger.error("Failed to authenticate with cloud")
                return
        
        # Sync pending readings
        await self._sync_readings()
        
        # Sync pending alerts
        await self._sync_alerts()
        
        # Pull configuration updates from cloud
        await self._pull_config_updates()
        
        self.stats['last_sync'] = datetime.now().isoformat()
        logger.debug("Sync cycle completed")
    
    async def _check_cloud_health(self) -> bool:
        """Check if cloud API is reachable"""
        try:
            async with self._session.get(
                f"{self.config.api_endpoint}/api/health/",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                return response.status == 200
        except:
            return False
    
    async def _sync_readings(self):
        """Sync pending sensor readings to cloud"""
        pending = self.queue.get_pending_readings(self.config.batch_size)
        
        if not pending:
            return
        
        logger.info(f"Syncing {len(pending)} readings to cloud...")
        
        # Prepare batch payload
        batch_data = {
            'edge_id': self.config.edge_id,
            'edge_name': self.config.edge_name,
            'readings': [item['data'] for item in pending],
            'batch_time': datetime.now().isoformat()
        }
        
        try:
            async with self._session.post(
                f"{self.config.api_endpoint}/api/cloud/ingest-batch/",
                json=batch_data,
                headers=self.auth.get_headers() if self.auth.token else {},
                timeout=aiohttp.ClientTimeout(total=60)
            ) as response:
                if response.status in (200, 201):
                    # Mark as synced
                    queue_ids = [item['queue_id'] for item in pending]
                    self.queue.mark_synced(queue_ids)
                    self.stats['total_synced'] += len(queue_ids)
                    logger.info(f"Successfully synced {len(queue_ids)} readings")
                else:
                    error = await response.text()
                    logger.error(f"Sync failed: {response.status} - {error}")
                    queue_ids = [item['queue_id'] for item in pending]
                    self.queue.mark_failed(queue_ids, error[:200])
                    self.stats['total_failed'] += len(queue_ids)
                    
        except asyncio.TimeoutError:
            logger.error("Sync timeout")
            queue_ids = [item['queue_id'] for item in pending]
            self.queue.mark_failed(queue_ids, "Timeout")
        except Exception as e:
            logger.error(f"Sync error: {e}")
            queue_ids = [item['queue_id'] for item in pending]
            self.queue.mark_failed(queue_ids, str(e)[:200])
    
    async def _sync_alerts(self):
        """Sync alerts to cloud"""
        # Similar implementation as _sync_readings
        pass
    
    async def _pull_config_updates(self):
        """Pull configuration updates from cloud"""
        try:
            async with self._session.get(
                f"{self.config.api_endpoint}/api/cloud/config/{self.config.edge_id}/",
                headers=self.auth.get_headers() if self.auth.token else {},
                timeout=aiohttp.ClientTimeout(total=30)
            ) as response:
                if response.status == 200:
                    config = await response.json()
                    await self._apply_config_updates(config)
        except Exception as e:
            logger.debug(f"Config pull failed: {e}")
    
    async def _apply_config_updates(self, config: Dict):
        """Apply configuration updates from cloud"""
        # Update thresholds, rules, etc.
        if 'thresholds' in config:
            logger.info(f"Applying threshold updates: {config['thresholds']}")
            # Could update Node-RED via its API or write to a config file
        
        if 'actuator_commands' in config:
            # Forward commands to MQTT for actuators
            pass
    
    def enqueue_reading(self, reading: Dict):
        """Add a reading to the sync queue (called from Django view)"""
        return self.queue.enqueue_reading(reading)
    
    def get_status(self) -> Dict:
        """Get sync service status"""
        queue_stats = self.queue.get_queue_stats()
        return {
            **self.stats,
            'queue': queue_stats,
            'config': {
                'edge_id': self.config.edge_id,
                'cloud_endpoint': self.config.api_endpoint,
                'sync_interval': self.config.sync_interval
            }
        }


# ============== Django Integration ==============

# Global sync service instance
_sync_service: Optional[CloudSyncService] = None
_sync_thread: Optional[threading.Thread] = None


def get_cloud_config() -> CloudConfig:
    """Get cloud configuration from Django settings"""
    return CloudConfig(
        auth_url=getattr(settings, 'OPENSTACK_AUTH_URL', 'http://localhost:5000/v3'),
        username=getattr(settings, 'OPENSTACK_USERNAME', 'agrisense'),
        password=getattr(settings, 'OPENSTACK_PASSWORD', ''),
        project_name=getattr(settings, 'OPENSTACK_PROJECT', 'agrisense'),
        api_endpoint=getattr(settings, 'CLOUD_API_ENDPOINT', 'http://localhost:8001'),
        sync_interval=getattr(settings, 'CLOUD_SYNC_INTERVAL', 60),
        batch_size=getattr(settings, 'CLOUD_BATCH_SIZE', 100),
        edge_id=getattr(settings, 'EDGE_ID', 'edge-001'),
        edge_name=getattr(settings, 'EDGE_NAME', 'AgriSense Edge Gateway'),
    )


def start_sync_service():
    """Start the cloud sync service in a background thread"""
    global _sync_service, _sync_thread
    
    if _sync_service is not None:
        logger.warning("Sync service already running")
        return
    
    config = get_cloud_config()
    _sync_service = CloudSyncService(config)
    
    def run_async_service():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_sync_service.start())
    
    _sync_thread = threading.Thread(target=run_async_service, daemon=True)
    _sync_thread.start()
    
    logger.info("Cloud sync service started in background")


def stop_sync_service():
    """Stop the cloud sync service"""
    global _sync_service
    
    if _sync_service:
        asyncio.run(_sync_service.stop())
        _sync_service = None
        logger.info("Cloud sync service stopped")


def enqueue_for_cloud(reading_data: Dict):
    """Enqueue a reading for cloud sync"""
    global _sync_service
    
    if _sync_service:
        _sync_service.enqueue_reading(reading_data)
    else:
        # Fallback: directly queue without service
        queue = OfflineQueue()
        queue.enqueue_reading(reading_data)


def get_sync_status() -> Dict:
    """Get sync service status"""
    global _sync_service
    
    if _sync_service:
        return _sync_service.get_status()
    else:
        queue = OfflineQueue()
        return {
            'running': False,
            'queue': queue.get_queue_stats()
        }


# ============== CLI for Testing ==============

if __name__ == '__main__':
    import argparse
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    parser = argparse.ArgumentParser(description='AgriSense Cloud Sync Service')
    parser.add_argument('--start', action='store_true', help='Start sync service')
    parser.add_argument('--status', action='store_true', help='Show sync status')
    parser.add_argument('--test', action='store_true', help='Test cloud connection')
    
    args = parser.parse_args()
    
    if args.status:
        status = get_sync_status()
        print(json.dumps(status, indent=2, default=str))
    
    elif args.test:
        config = get_cloud_config()
        print(f"Testing connection to: {config.api_endpoint}")
        
        async def test():
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.get(
                        f"{config.api_endpoint}/api/health/",
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        print(f"Status: {response.status}")
                        print(f"Response: {await response.text()}")
                except Exception as e:
                    print(f"Error: {e}")
        
        asyncio.run(test())
    
    elif args.start:
        config = get_cloud_config()
        service = CloudSyncService(config)
        
        print(f"Starting sync service...")
        print(f"  Edge ID: {config.edge_id}")
        print(f"  Cloud: {config.api_endpoint}")
        print(f"  Interval: {config.sync_interval}s")
        
        try:
            asyncio.run(service.start())
        except KeyboardInterrupt:
            print("\nStopping...")
            asyncio.run(service.stop())
