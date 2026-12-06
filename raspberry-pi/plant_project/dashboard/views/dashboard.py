# ==========================================
# ダッシュボード画面ビュー
# ==========================================

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from dashboard.models import SensorLog, Device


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


# ==========================================
# 直近20件グラフ
# ==========================================
@login_required
def index(request):
    # デバイスごとに、画面へ渡すカード情報を作る
    cards = []

    devices = Device.objects.order_by("device_name", "pk")

    for device in devices:
        # このデバイスの最新ログを1件取得する
        latest_log = (
            SensorLog.objects
            .filter(device=device)
            .select_related("plant__plant_master")
            .first()
        )

        # ログが記録された時点の植物情報を使う
        plant_master = None
        if latest_log and latest_log.plant:
            plant_master = latest_log.plant.plant_master

        environment_statuses = []
        alerts = []

        # ログがある場合だけ、温度・湿度・土壌水分を判定する
        if latest_log:
            if plant_master:
                thresholds = {
                    "temperature": (
                        plant_master.optimal_temperature_min,
                        plant_master.optimal_temperature_max,
                    ),
                    "humidity": (
                        plant_master.optimal_humidity_min,
                        plant_master.optimal_humidity_max,
                    ),
                    "moisture": (
                        plant_master.optimal_humidity_min,
                        plant_master.optimal_humidity_max,
                    ),
                }
            else:
                # 植物マスタがなければ、しきい値なしとして扱う
                thresholds = {
                    "temperature": (None, None),
                    "humidity": (None, None),
                    "moisture": (None, None),
                }

            sensor_values = [
                ("温度", latest_log.temperature, *thresholds["temperature"], "℃"),
                ("湿度", latest_log.humidity, *thresholds["humidity"], "%"),
                ("土壌水分", latest_log.moisture, *thresholds["moisture"], "%"),
            ]

            for label, value, minimum, maximum, unit in sensor_values:
                status = check_environment(
                    label=label,
                    value=value,
                    minimum=minimum,
                    maximum=maximum,
                    unit=unit,
                )

                # 植物マスタがないときは、測定値があっても警告判定しない
                if plant_master is None and value is not None:
                    status["status"] = "unconfigured"
                    status["message"] = (
                        "植物マスタ未設定のため判定対象外です。"
                    )

                environment_statuses.append(status)

                if status["status"] == "warning":
                    alerts.append(status)

        # テンプレートがデバイス1台分の情報をまとめて扱えるようにする
        cards.append({
            "device": device,
            "latest": latest_log,
            "plant_master": plant_master,
            "environment_statuses": environment_statuses,
            "alerts": alerts,
            "has_alerts": bool(alerts),
        })

    return render(
        request,
        "dashboard/dashboard.html",
        {
            "cards": cards,
        },
    )