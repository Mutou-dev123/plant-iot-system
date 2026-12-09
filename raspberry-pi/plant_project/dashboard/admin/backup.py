from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.views.decorators.http import require_safe


# スーパーユーザに向けにバックアップ管理画面を表示する。
@require_safe
def backup_page(request):
    if not request.user.is_superuser:
        raise PermissionDenied

    context = {
        **admin.site.each_context(request),
        "title": "バックアップ",
    }
    return TemplateResponse(request, "admin/dashboard/backup.html", context)