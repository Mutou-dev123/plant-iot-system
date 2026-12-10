from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.views.decorators.http import require_safe
from ..services.backup_service import get_usb_status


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
    }
    return TemplateResponse(request, "admin/dashboard/backup.html", context)