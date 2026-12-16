"""
URL configuration for plant_project project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include

from dashboard.admin.backup import (
    backup_page,
    backup_run,
    backup_unmount, 
    backup_status,
)

urlpatterns = [
    path('admin/backup/', admin.site.admin_view(backup_page), name="admin_backup"),
    path(
        'admin/backup/run/',
        admin.site.admin_view(backup_run),
        name="admin_backup_run",
    ),
    path(
        'admin/backup/unmount/',
        admin.site.admin_view(backup_unmount),
        name="admin_backup_unmount",
    ),
    path(
        'admin/backup/status',
        admin.site.admin_view(backup_status),
        name="admin_backup_status",
    ),
    path('admin/', admin.site.urls),
    path(
        'accounts/login/',
        auth_views.LoginView.as_view(next_page="dashboard"),
        name='login',
    ),
    path(
        'accounts/logout/',
        auth_views.LogoutView.as_view(next_page="login"),
        name="logout",
    ),
    path('', include('dashboard.urls')),
]
