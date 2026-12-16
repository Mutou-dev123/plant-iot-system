import subprocess

from django.http import JsonResponse
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.views.decorators.http import require_POST, require_safe
from django.template.defaultfilters import filesizeformat

from ..services.backup_service import (
    get_operation_result,
    get_usb_port_statuses,
    get_usb_status,
)


# スーパーユーザに向けにバックアップ管理画面を表示する。
@require_safe
def backup_page(request):
    if not request.user.is_superuser:
        raise PermissionDenied

    request.current_app = admin.site.name
    context = {
        **admin.site.each_context(request),
        "title": "バックアップ",
        "usb_status": get_usb_status(),
        "operation_results": (
            ("バックアップ", get_operation_result("backup")),
            ("USB の取り外し", get_operation_result("unmount")),
        ),
    }
    return TemplateResponse(request, "admin/dashboard/backup.html", context)


# 管理画面から固定サービスに起動を依頼する。
def _start_backup_service(request, unit):
    if not request.user.is_superuser:
        raise PermissionDenied

    try:
        subprocess.run(
            [
                "/usr/bin/systemctl",
                "--no-block",
                "--no-ask-password",
                "start",
                unit,
            ],
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        messages.error(
            request,
            "起動を確認できませんでした。サービスのログを確認してください。",
        )
    else:
        messages.success(request, "実行を受け付けました。")

    return redirect("admin_backup")


@require_POST
def backup_run(request):
    return _start_backup_service(request, "obserleaf-backup.service")


@require_POST
def backup_unmount(request):
    return _start_backup_service(request, "obserleaf-backup-unmount.service")


# 管理画面を開いたまま USB の状態を確認できるようにする。
@require_safe
def backup_status(request):
    if not request.user.is_superuser:
        raise PermissionDenied

    try:
        ports = get_usb_port_statuses()
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return JsonResponse({"error": "USB の状態を取得できません"}, status=503)

    usb_status = get_usb_status()
    free_space = (
        filesizeformat(usb_status.free_bytes)
        if usb_status.free_bytes is not None
        else None
    )
    return JsonResponse({
        "ports": ports,
        "label": usb_status.label,
        "free_space": free_space,
    })