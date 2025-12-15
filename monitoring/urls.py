from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views
from . import cloud_views

router = DefaultRouter()
router.register(r'sensors', views.SensorNodeViewSet)
router.register(r'readings', views.SensorReadingViewSet)
router.register(r'actuators', views.ActuatorViewSet)
router.register(r'rules', views.AutomationRuleViewSet)
router.register(r'alerts', views.AlertViewSet)

urlpatterns = [
    # Dashboard views
    path('', views.dashboard, name='dashboard'),
    path('sensors/', views.sensors_view, name='sensors'),
    path('actuators/', views.actuators_view, name='actuators'),
    path('alerts/', views.alerts_view, name='alerts'),
    path('analytics/', views.analytics_view, name='analytics'),
    path('rules/', views.rules_view, name='rules'),
    
    # API endpoints
    path('api/', include(router.urls)),
    path('api/ingest/', views.ingest_reading, name='ingest'),
    path('api/stats/', views.dashboard_stats, name='stats'),
    path('api/chart/', views.chart_data, name='chart'),
    path('api/summary/', views.sensor_summary, name='summary'),
    path('api/simulate/', views.simulate_reading, name='simulate'),
    
    # Cloud API endpoints (for edge-cloud sync)
    path('api/health/', cloud_views.cloud_health, name='cloud_health'),
    path('api/cloud/ingest-batch/', cloud_views.ingest_batch, name='cloud_ingest_batch'),
    path('api/cloud/config/<str:edge_id>/', cloud_views.edge_config, name='edge_config'),
    path('api/cloud/config/<str:edge_id>/update/', cloud_views.update_edge_config, name='update_edge_config'),
    path('api/cloud/analytics/', cloud_views.cloud_analytics, name='cloud_analytics'),
    path('api/cloud/edges/', cloud_views.edge_list, name='edge_list'),
    path('api/cloud/alerts/', cloud_views.ingest_alerts, name='cloud_alerts'),
    path('api/cloud/actuator/', cloud_views.remote_actuator_control, name='remote_actuator'),
]
