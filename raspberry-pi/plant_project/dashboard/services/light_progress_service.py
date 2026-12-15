# ==========================================
# 日照達成度サービス
# ==========================================

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Sum, Count
from django.utils import timezone

from dashboard.models import SensorLog

JAPAN_TZ = ZoneInfo("Asia/Tokyo")


# 日照達成度サービス：当日の累計光量と目標達成率を計算する。
class LightProgressService:

    # 指定された植物について、東京時間の当日分の日照達成度を返す。
    @staticmethod
    def get_progress(device, plant, target_light_score, today=None):
        if today is None:
            today = timezone.localdate(timezone=JAPAN_TZ)

        if plant is None or target_light_score is None or target_light_score <= 0:
            return {
                "status": "unconfigured",
                "total_light": None,
                "target_light": target_light_score,
                "achievement_rate": None,
                "progress_percent": 0,
            }

        start_at = datetime.combine(
            today,
            time.min,
            tzinfo=JAPAN_TZ,
        )
        end_at = start_at + timedelta(days=1)

        stats = (
            SensorLog.objects
            .filter(
                device=device,
                plant=plant,
                measured_at__gte=start_at,
                measured_at__lt=end_at,
                light__isnull=False,
            )
            .aggregate(
                total=Sum("light"),
                count=Count("pk"),
            )
        )
        total_light = stats["total"] or 0
        has_data = stats["count"] > 0
        achievement_rate = total_light / target_light_score * 100

        return {
            "status": "measured" if has_data else "no_data",
            "total_light": total_light,
            "target_light": target_light_score,
            "achievement_rate": achievement_rate,
            "progress_percent": min(achievement_rate, 100),
        }

    # 初回更新と自動更新で、デバイスの現在の観測対象を使う。
    @staticmethod
    def get_device_progress(device):
        plant = device.plant
        plant_master = plant.plant_master if plant else None
        target_light_score = plant_master.target_light_score if plant_master else None

        return LightProgressService.get_progress(device, plant, target_light_score)