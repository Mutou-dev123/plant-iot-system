# ==========================================
# ダッシュボード画面ビュー
# ==========================================

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from dashboard.models import Device
from dashboard.services.environment_service import EnvironmentService
from dashboard.services.light_progress_service import LightProgressService


# ==========================================
# 環境判定
# ==========================================
def check_environment(label, value, minimum, maximum, unit):

    # センサーデータがない場合
    if value is None:
        return {
            "label": label,
            "value_display": "未計測",
            "status": "unmeasured",
            "message": f"{label}のデータを取得できていません。",
        }

    value_display = f"{value:.1f}{unit}"

    # しきい値が未設定の場合
    if minimum is None and maximum is None:
        return {
            "label": label,
            "value_display": value_display,
            "status": "unconfigured",
            "message": "しきい値未設定のため判定対象外です。",
        }

    # センサー値がしきい値（下限）を下回った場合
    if minimum is not None and value < minimum:
        message = (
            f"{label}が下限を下回っています。"
            f"現在値：{value_display}、"
            f"下限：{minimum:.1f}{unit}"
        )

        return {
            "label": label,
            "value_display": value_display,
            "status": "warning",
            "message": message,
        }

    # センサー値がしきい値（上限）を上回った場合
    if maximum is not None and value > maximum:
        message = (
            f"{label}が上限を超えています。"
            f"現在値：{value_display}、"
            f"上限：{maximum:.1f}{unit}"
        )

        return {
            "label": label,
            "value_display": value_display,
            "status": "warning",
            "message": message,
        }

    # センサー値がしきい値の範囲内の場合
    return {
        "label": label,
        "value_display": value_display,
        "status": "normal",
        "message": "設定されたしきい値の範囲内です。",
    }


# ダッシュボード画面にデバイス別の環境情報を表示する
@login_required
def index(request):
    # デバイスごとに、画面へ渡すカード情報を作る
    cards = []

    for device in Device.objects.order_by("device_name", "pk"):
        environment = EnvironmentService.get_device_environment(device)
        plant = device.plant
        plant_master = plant.plant_master if plant else None
        target_light_score = (
            plant_master.target_light_score
            if plant_master
            else None
        )
        light_progress = LightProgressService.get_progress(
            device,
            plant,
            target_light_score,
        )
        cards.append({
            "device": device,
            **environment,
            "light_progress": light_progress,
        })

    return render(
        request,
        "dashboard/dashboard.html",
        {
            "cards": cards,
        },
    )

