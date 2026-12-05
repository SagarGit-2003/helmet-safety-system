from django.urls import path
from . import views

urlpatterns = [
    # Rider / User Portal Routes
    path('signup/', views.user_signup, name='user_signup'),
    path('login/', views.user_login, name='user_login'),
    path('logout/', views.user_logout, name='user_logout'),
    path('dashboard/', views.user_dashboard, name='user_dashboard'),
    path('add-vehicle/', views.add_vehicle, name='add_vehicle'),
    path('join-org/', views.join_organization, name='join_organization'),

    # Video & Stream Routes
    path('upload-video/', views.upload_video_view, name='upload_video'),
    path('monitor/', views.live_monitor_portal, name='live_monitor'),
    path('video-feed/', views.video_feed, name='video_feed'),
    path('anonymous-violations/', views.anonymous_violators_list, name='anonymous_violations'),

    # Traffic Officer Portal Routes
    path('officer/dashboard/', views.officer_dashboard, name='officer_dashboard'),
    path('officer/review/', views.review_queue, name='review_queue'),
    path('officer/approve/<str:v_type>/<int:pk>/', views.approve_violation, name='approve_violation'),
    path('officer/dismiss/<str:v_type>/<int:pk>/', views.dismiss_violation, name='dismiss_violation'),
    path('officer/delete-rider/<int:user_id>/', views.delete_user_view, name='delete_rider'),
    path('officer/anonymous-rider/<int:rider_id>/update/', views.update_anonymous_rider, name='update_anonymous_rider'),
    path('officer/anonymous-rider/<int:rider_id>/delete/', views.delete_anonymous_rider, name='delete_anonymous_rider'),
    path('officer/dashboard/hide-records/', views.hide_dashboard_records, name='hide_dashboard_records'),
    path('officer/dashboard/restore-records/', views.restore_dashboard_records, name='restore_dashboard_records'),

    # Rider Vehicle Management
    path('vehicle/delete/<int:vehicle_id>/', views.delete_vehicle, name='delete_vehicle'),
]