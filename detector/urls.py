from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('api/analyze/', views.analyze, name='analyze'),
    path('api/verify-photo/', views.verify_photo, name='verify_photo'),
    path('api/ai-check/', views.ai_check, name='ai_check'),
    path('api/history/', views.history_api, name='history_api'),
    path('history/', views.history_page, name='history'),
    path('analyses/new/', views.analysis_create, name='analysis_create'),
    path('analyses/bulk-action/', views.analysis_bulk_action, name='analysis_bulk_action'),
    path('analyses/<int:pk>/', views.analysis_detail, name='analysis_detail'),
    path('analyses/<int:pk>/photo/', views.analysis_photo, name='analysis_photo'),
    path('analyses/<int:pk>/edit/', views.analysis_update, name='analysis_update'),
    path('analyses/<int:pk>/delete/', views.analysis_delete, name='analysis_delete'),
    path('history/export/', views.history_export, name='history_export'),
    path('bulk/', views.bulk_page, name='bulk'),
    path('api/bulk/', views.bulk_api, name='bulk_api'),
    path('signup/', views.signup, name='signup'),
    path('login/', auth_views.LoginView.as_view(
        template_name='detector/login.html', redirect_authenticated_user=True), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
]
