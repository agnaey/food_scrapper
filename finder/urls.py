from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('r/<int:pk>/', views.restaurant_view, name='restaurant'),
    path('export.xlsx', views.export_excel, name='export_all'),
    path('r/<int:pk>/export.xlsx', views.export_excel, name='export_restaurant'),
    path('photos.zip', views.download_zip, name='zip_all'),
    path('r/<int:pk>/photos.zip', views.download_zip, name='zip_restaurant'),
    path('api/import/', views.api_import, name='api_import'),
    path('api/talabat/start/', views.api_talabat_start, name='api_talabat_start'),
    path('api/talabat/status/', views.api_talabat_status, name='api_talabat_status'),
    path('api/noon/status/', views.api_noon_status, name='api_noon_status'),
    path('api/dish/<int:pk>/candidates/', views.api_candidates, name='api_candidates'),
    path('api/dish/<int:pk>/save/', views.api_save, name='api_save'),
    path('api/dish/<int:pk>/skip/', views.api_skip, name='api_skip'),
    path('api/dish/<int:pk>/remove/', views.api_remove, name='api_remove'),
]
