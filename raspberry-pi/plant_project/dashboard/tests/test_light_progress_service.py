from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.test import TestCase

from dashboard.models import Device, Plant, PlantMaster, SensorLog
from dashboard.services.light_progress_service import LightProgressService

JAPAN_TZ = ZoneInfo("Asia/Tokyo")


# 日照達成度サービスの計算結果を確認する。
class LightProgressServiceTests(TestCase):

    def setUp(self):
        self.plant_master = PlantMaster.objects.create(
            name="テスト植物マスタ",
            target_light_score=100,
        )
        self.plant = Plant.objects.create(
            custom_name="テスト植物",
            plant_master=self.plant_master,
        )
        self.device = Device.objects.create(
            device_name="light-progress-device",
            plant=self.plant,
        )
        self.today = date(2026, 12, 15)

    # 東京時間の当日分だけを合算し、目標超過時も達成率を保持する。
    def test_sums_today_logs_and_caps_progress_at_100(self):
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=datetime(2026, 12, 15, 9, 0, tzinfo=JAPAN_TZ),
            light=70,
        )
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=datetime(2026, 12, 15, 12, 0, tzinfo=JAPAN_TZ),
            light=50,
        )
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=datetime(2026, 12, 16, 0, 0, tzinfo=JAPAN_TZ),
            light=900,
        )

        result = LightProgressService.get_progress(
            self.device,
            self.plant,
            100,
            today=self.today,
        )

        self.assertEqual(result["total_light"], 120)
        self.assertEqual(result["achievement_rate"], 120)
        self.assertEqual(result["progress_percent"], 100)
        self.assertEqual(result["status"], "measured")

    # 光量0のログがある日は、データなしではなく達成率0%として扱う。
    def test_zero_light_log_is_not_treated_as_missing_data(self):
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=datetime(2026, 12, 15, 9, 0, tzinfo=JAPAN_TZ),
            light=0,
        )

        result = LightProgressService.get_progress(
            self.device,
            self.plant,
            100,
            today=self.today,
        )

        self.assertEqual(result["total_light"], 0)
        self.assertEqual(result["achievement_rate"], 0)
        self.assertEqual(result["status"], "measured")

    # 当日の光量ログがなければ、0を返してデータなし状態にする。
    def test_returns_no_data_when_today_has_no_light_logs(self):
        result = LightProgressService.get_progress(
            self.device,
            self.plant,
            100,
            today=self.today,
        )

        self.assertEqual(result["total_light"], 0)
        self.assertEqual(result["status"], "no_data")

    # 植物または正の目標値がなければ、達成率を計算しない。
    def test_returns_unconfigured_without_plant_or_valid_target(self):
        for plant, target in (
            (None, 100),
            (self.plant, None),
            (self.plant, 0),
        ):
            with self.subTest(plant=plant, target=target):
                result = LightProgressService.get_progress(
                    self.device,
                    plant,
                    target,
                    today=self.today,
                )

                self.assertEqual(result["status"], "unconfigured")
                self.assertIsNone(result["achievement_rate"])