# テスト対象：環境状態サービス
# 確認すること
# - しきい値の裏側・境界・範囲外、未計測、しきい値未設定、
#   植物マスタ未紐づけ、最新ログ選択の確認

from django.test import TestCase
from django.utils import timezone

from dashboard.models import Device, Plant, PlantMaster, SensorLog
from dashboard.services.environment_service import EnvironmentService


# 環境判定サービスの状態・アラート判定を確認する
class EnvironmentServiceTests(TestCase):

    def setUp(self):
        self.plant_master = PlantMaster.objects.create(
            name="environment-test-plant",
            optimal_temperature_min=18,
            optimal_temperature_max=28,
            optimal_humidity_min=40,
            optimal_humidity_max=70,
            optimal_moisture_min=30,
            optimal_moisture_max=60,
        )
        self.plant = Plant.objects.create(
            custom_name="environment-test-plant",
            plant_master=self.plant_master,
        )
        self.device = Device.objects.create(
            device_name="environment-test-device",
        )

    # 計測値がしきい値内なら正常でアラートを作らない
    def test_returns_normal_statuses_inside_thresholds(self):
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=timezone.now(),
            temperature=22,
            humidity=55,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(
            [status["status"] for status in result["environment_statuses"]],
            ["normal", "normal", "normal"],
        )
        self.assertFalse(result["has_alerts"])
        self.assertEqual(result["alert"]["type"], "success")

    # しきい値と同値の計測値は正常範囲として扱う
    def test_threshold_boundaries_are_normal(self):
        sensor_values = (
            (18, 40, 30),
            (28, 70, 60),
        )

        for temperature, humidity, moisture in sensor_values:
            with self.subTest(
                temperature=temperature,
                humidity=humidity,
                moisture=moisture,
            ):
                result = EnvironmentService._check_sensor(
                    "temperature",
                    temperature,
                    18,
                    28,
                    "°C",
                )
                self.assertEqual(result["status"], "normal")

    # 下限・上限を超えた計測値を警告としてまとめる
    def test_out_of_range_values_create_alerts(self):
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=timezone.now(),
            temperature=17,
            humidity=71,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(
            [status["status"] for status in result["environment_statuses"]],
            ["warning", "warning", "warning"],
        )
        self.assertTrue(result["has_alert"])
        self.assertEqual(len(result["alerts"]), 2)
        self.assertEqual(result["alert"]["type"], "warning")

    # 計測値がない項目は未計測として判定する
    def test_missing_reading_is_unmeasured(self):
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=timezone.now(),
            temperature=None,
            humidity=55,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(
            result["environment_status"][0]["status"],
            "unmeasured",
        )
        self.assertFalse(result["has_alerts"])

    # しきい値未設定の項目を警告対象にしない
    def test_missing_threshold_is_unconfigured(self):
        self.plant_master.optimal_temperature_min = None
        self.plant_master.optimal_temperature_max = None
        self.plant_master.save()

        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=timezone.now(),
            temperature=22,
            humidity=55,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(
            result["environment_statuses"][0]["status"],
            "unconfigured",
        )
        self.assertFalse(result["has_alerts"])

    # 植物マスタ未紐づけのログでは環境値を警告判定しない
    def test_log_without_plant_master_is_unconfigured(self):
        SensorLog.objects.create(
            device=self.device,
            measured_at=timezone.now(),
            temperature=22,
            humidity=55,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertTrue(
            all(
                status["status"] == "unconfigured"
                for status in result["environment_statuses"]
            )
        )
        self.assertFalse(result["has_alert"])
        self.assertEqual(result["alert"]["type"], "info")

    # ログがないデバイスは空の状態一覧と情報アラートを返す
    def test_device_without_logs_returns_empty_statuses(self):
        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(result["environment_statuses"], [])
        self.assertFalse("has_alerts")
        self.assertEqual(["alert"]["type"], "info")

    # 判定対象には計測日時が最も新しいログを使う
    def test_uses_latest_sensor_log(self):
        now = timezone.now()
        SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=now - timezone.timedelta(minutes=1),
            temperature=17,
            humidity=55,
            moisture=45,
        )
        latest_log = SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=now,
            temperature=22,
            humidity=55,
            moisture=45,
        )

        result = EnvironmentService.get_device_environment(self.device)

        self.assertEqual(result["latest"], latest_log)
        self.assertFalse(result["has_alerts"])