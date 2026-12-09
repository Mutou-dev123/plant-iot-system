# ==========================================
# 環境状態サービス
# ==========================================

# デバイスごとの環境状態とアラートを管理する
#
# ・デバイスの最新ログと植物マスタの取得
# ・植物マスタのしきい値によるセンサー値の判定
# ・ダッシュボードとAPIで共有する判定結果の生成

from dashboard.models import SensorLog


# EnvironmentService：環境状態とアラートの判定結果を提供する
class EnvironmentService:

    # センサー値をしきい値と照合し、表示用の状態を作る
    @staticmethod
    def _check_sensor(label, value, minimum, maximum, unit):

        # 計測データがない場合
        if value is None:
            return {
                "label": label,
                "value_display": "未計測",
                "status": "unmeasured",
                "message": f"{label}のデータを取得できていません。",
            }

        value_display = f"{value:.1f}{unit}"

        # 上限・下限が未設定の場合
        if minimum is None and maximum is None:
            return {
                "label": label,
                "value_display": value_display,
                "status": "unconfigured",
                "message": "しきい値未設定のため判定対象外です。",
            }

        # 下限が設定されており、計測データが下限を下回った場合
        if minimum is not None and value < minimum:
            return {
                "label": label,
                "value_display": value_display,
                "status": "warning",
                "message": (
                    f"{label}が下限を下回っています。"
                    f"現在値：{value_display}、下限：{minimum:.1f}{unit}"
                ),
            }

        # 上限が設定されており、計測データが上限を上回った場合
        if maximum is not None and value > maximum:
            return {
                "label": label,
                "value_display": value_display,
                "status": "warning",
                "message": (
                    f"{label}が上限を超えています。"
                    f"現在値：{value_display}、上限：{maximum:.1f}{unit}"
                ),
            }

        # 異常がない場合
        return {
            "label": label,
            "value_display": value_display,
            "status": "normal",
            "message": "設定されたしきい値の範囲内です。",
        }

    # 最新ログに記録された植物のしきい値で各センサーを判定する
    @staticmethod
    def _build_statuses(latest_log, plant_master):
        if latest_log is None:
            return []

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
                    plant_master.optimal_moisture_min,
                    plant_master.optimal_moisture_max,
                ),
            }
        else:
            thresholds = {
                "temperature": (None, None),
                "humidity": (None, None),
                "moisture": (None, None),
            }

        readings = [
            ("温度", latest_log.temperature, *thresholds["temperature"], "℃"),
            ("湿度", latest_log.humidity, *thresholds["humidity"], "%"),
            ("土壌水分", latest_log.moisture, *thresholds["moisture"], "%"),
        ]
        statuses = []

        for label, value, minimum, maximum, unit in readings:
            status = EnvironmentService._check_sensor(
                label,
                value,
                minimum,
                maximum,
                unit,
            )

            if plant_master is None and value is not None:
                status["status"] = "unconfigured"
                status["message"] = "植物マスタ未設定のため判定対象外です。"

            statuses.append(status)

        return statuses

    # データ不足・植物マスタ不足・警告の状態に応じてアラート表示を作る
    @staticmethod
    def _build_alert(latest_log, plant_master, alerts):
        if latest_log is None:
            return {
                "type": "info",
                "title": "データ未取得",
                "description": "このデバイスのセンサーデータはまだありません。",
            }

        if plant_master is None:
            return {
                "type": "info",
                "title": "植物情報未設定",
                "description": (
                    "計測データに対応する植物マスタがないため、"
                    "環境アラートを判定できません。"
                ),
            }

        if alerts:
            return {
                "type": "warning",
                "title": "環境に注意が必要です",
                "description": "",
            }

        return {
            "type": "success",
            "title": "設定済みの環境項目に警告はありません",
            "description": (
                "未計測やしきい値未設定の項目は、"
                "正常であることを確認できていません。"
            ),
        }

    # 画面表示と自動更新APIで共通するデバイス環境情報を作る
    @staticmethod
    def get_device_environment(device):
        latest_log = (
            SensorLog.objects
            .filter(device=device)
            .select_related("plant__plant_master")
            .first()
        )

        plant_master = (
            latest_log.plant.plant_master
            if latest_log and latest_log.plant_id
            else None
        )
        statuses = EnvironmentService._build_statuses(
            latest_log,
            plant_master,
        )
        alerts = [
            status for status in statuses
            if status["status"] == "warning"
        ]

        return {
            "latest": latest_log,
            "plant_master": plant_master,
            "environment_statuses": statuses,
            "alerts": alerts,
            "has_alerts": bool(alerts),
            "alert": EnvironmentService._build_alert(
                latest_log,
                plant_master,
                alerts,
            ),
        }