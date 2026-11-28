# ==========================================
# センサーログ生成コマンド
# ==========================================

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import math, random

from django.utils import timezone
from django.db import transaction
from django.core.management.base import BaseCommand, CommandError

from dashboard.models import (
    DailySensorSummary,
    DailySensorAggregationTask,
    Device,
    Plant,
    PlantMaster,
    SensorLog,
)
from dashboard.services.conversion_service import ConversionService

JAPAN_TZ = ZoneInfo("Asia/Tokyo")


class Command(BaseCommand):
    help = (
        "ノートPCでの画面確認用サンプルデータを生成します。"
        "本番環境のデータベースでは実行しないでください。"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--devices",
            type=int,
            default=2,
            help="生成するデバイス数（省略時: 2）",
        )
        parser.add_argument(
            "--count",
            type=int,
            default=None,
            help="デバイス１台当たりのログ数（省略時: 計測間隔から算出）",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=7,
            help="今日含めて生成する日数（省略時: 7日前から今日まで）",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="登録せず、生成予定数を表示する",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="サンプルデータだけを削除する",
        )

    def handle(self, *args, **options):
        device_count = options["devices"]
        requested_count = options["count"]
        days = options["days"]

        # 入力値の検証
        if device_count < 1:
            raise CommandError("--devices は1以上を指定してください。")
        if requested_count is not None and requested_count < 1:
            raise CommandError("--count は1以上を指定してください。")
        if days < 1:
            raise CommandError("--days は1以上を指定してください。")

        if options["clear"] and options["dry_run"]:
            raise CommandError("--clear と --dry-run は併用できません。")

        # サンプルデータの削除
        if options["clear"]:
            self.stdout.write("サンプルデータを削除します。続行しますか？ [y/N]")
            if self.stdin.readline().strip().lower() not in ("y", "yes"):
                self.stdout.write("削除をキャンセルしました。")
                return

            deleted = clear_sample_data()
            self.stdout.write(
                f"削除しました: デバイス {deleted['devices']}台、"
                f"ログ {deleted['logs']}件、"
                f"日別サマリ {deleted['summaries']}件、"
                f"集計タスク {deleted['tasks']}件"
            )
            return

        # Deviceのリストを作成
        devices = build_device_specs(device_count) # device_count 台分のデバイス設定

        start_at, end_at = get_generation_window(days)

        measurement_times_by_device = []
        for device_index, device_spec in enumerate(devices):
            device_end_at = get_device_end_at(end_at, device_spec)
            communication_gap = get_communication_gap(
                start_at,
                device_end_at,
                device_index,
            )
            config_applied_at = get_config_applied_at(
                start_at,
                device_end_at,
                device_index,
            )

            if requested_count is not None:
                measured_times = build_measurement_times(
                    start_at,
                    device_end_at,
                    requested_count,
                    communication_gap,
                )
            else:
                measured_times = build_interval_measurement_times(
                    start_at,
                    device_end_at,
                    device_spec["interval_seconds"],
                    gap=communication_gap,
                    change_at=config_applied_at,
                    changed_interval_seconds=(
                        device_spec["interval_seconds"] * 2
                        if config_applied_at is not None
                        else None
                    ),
                )

            measurement_times_by_device.append(measured_times)

        counts = [len(times) for times in measurement_times_by_device]

        total_log_count = sum(counts)

        self.stdout.write(f"デバイス数: {len(devices)}台")

        if requested_count is not None:
            self.stdout.write(
                f"デバイス1台あたりのログ数: {requested_count:,}件"
            )
        else:
            for device, count in zip(devices, counts):
                self.stdout.write(
                    f"{device['device_name']}のログ数: {count:,}件"
                )

        planned_label = "登録予定数のログ数" if options["dry_run"] else "登録するログ数"
        self.stdout.write(f"{planned_label}: {total_log_count:,}件")

        # dry_run を実行する。
        if options["dry_run"]:
            self.stdout.write("dry-run のため、データベースには登録していません。")
            return

        self.stdout.write("既存のサンプルデータを置き換えて生成します。続行しますか？ [y/N]")
        if self.stdin.readline().strip().lower() not in ("y", "yes"):
            self.stdout.write("生成をキャンセルしました。")
            return

        clear_sample_data()

        # サンプル植物マスタを作成する。
        plants = create_sample_plants()

        # サンプルデバイスを登録する。
        registered_devices = create_sample_devices(devices, plants)

        registered_log_count = register_sample_logs(
            registered_devices,
            devices,
            measurement_times_by_device,
            start_at,
            end_at,
        )

        self.stdout.write(f"登録されたログ数: {registered_log_count:,}件")

# 指定日数分のサンプルデータを生成する期間を、日本時間で返す。
def get_generation_window(days):
    now = timezone.now().astimezone(JAPAN_TZ)
    start_date = timezone.localdate(now, timezone=JAPAN_TZ) - timedelta(days=days)
    start_at = datetime.combine(start_date, time.min, tzinfo=JAPAN_TZ)
    return start_at, now

# 計測間隔または指定件数から、通信途絶を考慮したログ件数を計算する。
def get_log_count(start_at, end_at, interval_seconds, requested_count, gap=None):
    if requested_count is not None:
        return requested_count

    active_seconds = (end_at - start_at).total_seconds()
    if gap is not None:
        gap_start = max(start_at, gap[0])
        gap_end = min(end_at, gap[1])
        if gap_start < gap_end:
            active_seconds -= (gap_end - gap_start).total_seconds()

    return int(active_seconds // interval_seconds) + 1

# 通信途絶の時間を避け、指定件数分の計測時刻を配置する。
def build_measurement_times(start_at, end_at, count, gap=None):
    segments = []

    if gap is None or gap[1] <= start_at or gap[0] >= end_at:
        segments.append((start_at, end_at))
    else:
        gap_start = max(start_at, gap[0])
        gap_end = min(end_at, gap[1])

        if start_at < gap_start:
            segments.append(
                (start_at, gap_start - timedelta(microseconds=1))
            )
        if gap_end < end_at:
            segments.append((gap_end, end_at))

    if not segments:
        raise ValueError("通信途絶を除く計測可能な時間がありません。")

    if count == 1:
        return [segments[-1][1]]

    active_seconds = sum(
        (segment_end - segment_start).total_seconds()
        for segment_start, segment_end in segments
    )

    times = []
    for index in range(count):
        remaining_seconds = active_seconds * index / (count - 1)

        for segment_start, segment_end in segments:
            segment_seconds = (segment_end - segment_start).total_seconds()
            if remaining_seconds <= segment_seconds:
                times.append(
                    segment_start + timedelta(seconds=remaining_seconds)
                )
                break
            remaining_seconds -= segment_seconds

    return times

# 設定変更と通信途絶を考慮し、計測間隔に沿った時系列を作る。
def build_interval_measurement_times(
    start_at,
    end_at,
    interval_seconds,
    gap=None,
    change_at=None,
    changed_interval_seconds=None,
):
    times = [start_at]
    current_at = start_at

    while True:
        active_interval = interval_seconds
        if (
            change_at is not None
            and changed_interval_seconds is not None
            and current_at >= change_at
        ):
            active_interval = changed_interval_seconds

        next_at = current_at + timedelta(seconds=active_interval)

        if change_at is not None and current_at < change_at < next_at:
            next_at = change_at

        if gap is not None:
            gap_start = max(start_at, gap[0])
            gap_end = min(end_at, gap[1])
            if (
                gap_start < gap_end
                and current_at < gap_end
                and next_at >= gap_start
            ):
                next_at = gap_end

        if next_at > end_at:
            break
        if next_at <= current_at:
            raise ValueError("計測時刻を前へ進められません。")

        times.append(next_at)
        current_at = next_at

    return times

# 指定台数分のサンプルデバイス設定を作成する。
def build_device_specs(device_count):
    specs = []

    for index in range(device_count):
        is_online = index % 2 == 0
        soil_enabled = index != 1

        specs.append({
            "device_name": f"サンプル用デバイス{index + 1}",
            "mac_address": f"02:00:00:00:00:{index + 1:02X}",
            "interval_seconds": 300 if index % 2 == 0 else 600,
            "is_online": is_online,
            "dht_enabled": True,
            "soil_enabled": soil_enabled,
            "light_enabled": True,
        })

    return specs

# サンプル用の植物マスタと、通常・アーカイブ済みの植物を作成する。
def create_sample_plants():
    plant_master, _ = PlantMaster.objects.get_or_create(
        name="サンプル用観葉植物",
        defaults={
            "description": "開発画面確認用の植物マスタです。",
            "optimal_temperature_min": 18.0,
            "optimal_temperature_max": 28.0,
            "optimal_humidity_min": 40.0,
            "optimal_humidity_max": 70.0,
            "optimal_moisture_min": 30.0,
            "optimal_moisture_max": 65.0,
            "optimal_light_min": 0.0,
            "optimal_light_max": 100.0,
            "target_light_score": 30000.0,
        },
    )

    plant_specs = [
        ("サンプル用パキラ", False),
        ("サンプル用ポトス", False),
        ("アーカイブ済みサンプル植物", True),
    ]

    plants = []
    for custom_name, is_archived in plant_specs:
        plant, _ = Plant.objects.get_or_create(
            custom_name=custom_name,
            defaults={
                "plant_master": plant_master,
                "is_archived": is_archived,
            },
        )
        plants.append(plant)

    return plants

# サンプルデバイスを設定し、アクティブなサンプル植物に紐づける。
def create_sample_devices(device_specs, plants):
    active_plants = [plant for plant in plants if not plant.is_archived]
    registered_devices = []

    for index, spec in enumerate(device_specs):
        plant = active_plants[index % len(active_plants)]

        device, _ = Device.objects.update_or_create(
            device_name=spec["device_name"],
            defaults={
                "plant": plant,
                "mac_address": spec["mac_address"],
                "ip_address": f"192.0.2.{10 + index}",
                "firmware_version": "sample-1.0.0",
                "wifi_ssid": "sample-network",
                "interval_seconds": spec["interval_seconds"],
                "reported_dht_enabled": spec["dht_enabled"],
                "reported_soil_enabled": spec["soil_enabled"],
                "reported_light_enabled": spec["light_enabled"],
                "desired_dht_enabled": spec["dht_enabled"],
                "desired_soil_enabled": spec["soil_enabled"],
                "desired_light_enabled": spec["light_enabled"],
                "config_version": 1,
                "applied_config_version": 1,
            },
        )
        registered_devices.append(device)

    return registered_devices

# デバイスの接続状況に合わせて、ログ生成の終了時刻を返す。
def get_device_end_at(end_at, device_spec):
    if device_spec["is_online"]:
        return end_at

    return end_at - timedelta(hours=3)

# 1台目の設定変更が適用される時刻を返す。
def get_config_applied_at(start_at, end_at, device_index):
    if device_index != 0:
        return None

    return start_at + (end_at - start_at) * 0.60

# 1台目に再現する昨日の通信途絶時間を返す。
def get_communication_gap(start_at, end_at, device_index):
    if device_index != 0:
        return None

    yesterday = timezone.localdate(end_at, timezone=JAPAN_TZ) - timedelta(days=1)
    gap_start = datetime.combine(yesterday, time(11), tzinfo=JAPAN_TZ)
    gap_end = datetime.combine(yesterday, time(14), tzinfo=JAPAN_TZ)

    if gap_end <= start_at or gap_start >= end_at:
        return None

    return gap_start, gap_end

# 計測時刻に応じて、付け替え前後の担当植物を返す。
def get_sample_plant_at(device, measured_at, reassignment_at, replacement_plant):
    if measured_at < reassignment_at:
        return device.plant

    return replacement_plant

# 前日の天気が続きやすい日別の天気設定を作る。
def build_daily_weather(start_at, end_at):
    rng = random.Random(8801)
    first_day = timezone.localdate(start_at, timezone=JAPAN_TZ)
    last_day = timezone.localdate(end_at, timezone=JAPAN_TZ)

    weather_by_day = {}
    weather_types = ["晴れ", "曇り", "雨"]
    current_day = first_day
    previous_weather = rng.choice(weather_types)

    while current_day <= last_day:
        if current_day != first_day and rng.random() >= 0.65:
            alternatives = [
                weather for weather in weather_types
                if weather != previous_weather
            ]
            previous_weather = rng.choice(alternatives)

        weather_by_day[current_day] = previous_weather
        current_day += timedelta(days=1)

    return weather_by_day

# 3日ごとの水やり後に土壌raw値が湿潤側から乾燥側へ戻る値を計算する。
def calculate_soil_raw(start_at, measured_at):
    first_watering_at = start_at + timedelta(days=1, hours=9)

    if measured_at < first_watering_at:
        elapsed_days = (measured_at - start_at).total_seconds() / 86400
        return 1750 + elapsed_days * 30

    watering_interval = timedelta(days=3)
    elapsed_since_first_watering = measured_at - first_watering_at
    watering_number = elapsed_since_first_watering // watering_interval
    last_watering_at = first_watering_at + watering_interval * watering_number
    days_since_watering = (
        measured_at - last_watering_at
    ).total_seconds() / 86400

    return 800 + days_since_watering * 400

# 設定適用後のセンサー有効状態を、計測時刻に応じて返す。
def get_effective_device_spec(device_spec, measured_at, device_index, config_applied_at):
    effective_spec = dict(device_spec)

    if device_index == 0 and measured_at >= config_applied_at:
        effective_spec["soil_enabled"] = False
        effective_spec["interval_seconds"] *= 2

    return effective_spec

# 1回分のraw値を生成し、変換済みの値とともにログオブジェクトを作る。
def build_sample_sensor_log(device, device_spec, plant, start_at, measured_at, rng, weather_by_day, sensor_state):
    local_time = measured_at.astimezone(JAPAN_TZ)
    hour = local_time.hour + local_time.minute / 60
    daylight_position = max(0.0, min(1.0, (hour - 6.5) / 10))
    sunlight = math.sin(math.pi * daylight_position)

    weather = weather_by_day[local_time.date()]
    weather_profile = {
        "晴れ": {"light_peak": 3500, "temperature_range": 5.0, "humidity_drop": 14},
        "曇り": {"light_peak": 2300, "temperature_range": 3.2, "humidity_drop": 8},
        "雨": {"light_peak": 1400, "temperature_range": 1.8, "humidity_drop": 4},
    }[weather]

    slow_cloud_wave = 0.85 + 0.15 * math.sin(
        2 * math.pi * hour / 2.5 + local_time.date().toordinal()
    )
    light_raw = int(max(
        0,
        min(
            4095,
            4095 - weather_profile["light_peak"] * sunlight * slow_cloud_wave,
        ),
    ))

    if sensor_state["last_measured_at"] is None:
        elapsed_seconds = device_spec["interval_seconds"]
    else:
        elapsed_seconds = (
            measured_at - sensor_state["last_measured_at"]
        ).total_seconds()

    step_scale = math.sqrt(max(elapsed_seconds, 1) / 300)

    sensor_state["temperature_offset"] = max(
        -2.0,
        min(
            2.0,
            sensor_state["temperature_offset"]
            + rng.gauss(0, 0.1 * step_scale),
        ),
    )
    sensor_state["humidity_offset"] = max(
        -8.0,
        min(
            8.0,
            sensor_state["humidity_offset"]
            + rng.gauss(0, 0.3 * step_scale),
        ),
    )
    sensor_state["soil_offset"] = max(
        -100,
        min(
            100,
            sensor_state["soil_offset"]
            + rng.gauss(0, 6 * step_scale),
        ),
    )
    sensor_state["last_measured_at"] = measured_at

    temperature = round(
        18
        + weather_profile["temperature_range"] * sunlight
        + sensor_state["temperature_offset"]
        + rng.gauss(0, 0.05),
        1,
    )
    humidity = round(
        58
        - weather_profile["humidity_drop"] * sunlight
        + (5 if weather == "雨" else 0)
        + sensor_state["humidity_offset"]
        + rng.gauss(0, 0.2),
        1,
    )

    soil_raw = int(max(
        500,
        min(
            2550,
            calculate_soil_raw(start_at, measured_at)
            + sensor_state["soil_offset"]
            + rng.gauss(0, 3),
        ),
    ))

    if not device_spec["dht_enabled"]:
        temperature = None
        humidity = None
    elif rng.random() < 0.003:
        temperature = None
        humidity = None

    if not device_spec["soil_enabled"] or rng.random() < 0.003:
        soil_raw = None

    if not device_spec["light_enabled"] or rng.random() < 0.003:
        light_raw = None

    # まれに植物の適正範囲を外れ、アラート表示を確認できるようにする。
    if temperature is not None and rng.random() < 0.002:
        temperature = round(temperature + rng.choice((-6.0, 6.0)), 1)

    if humidity is not None and rng.random() < 0.002:
        humidity = round(humidity + rng.choice((-20.0, 20.0)), 1)

    if soil_raw is not None and rng.random() < 0.002:
        soil_raw = max(500, min(2550, soil_raw + rng.choice((-250, 250))))

    if light_raw is not None and rng.random() < 0.002:
        light_raw = max(0, min(4095, light_raw + rng.choice((-1200, 1200))))

    return SensorLog(
        device=device,
        plant=plant,
        measured_at=measured_at,
        received_at=measured_at + timedelta(seconds=rng.randint(1, 5)),
        soil_raw=soil_raw,
        moisture=(
            ConversionService.calculate_moisture(soil_raw)
            if soil_raw is not None else None
        ),
        light_raw=light_raw,
        light=(
            ConversionService.calculate_light_score(light_raw)
            if light_raw is not None else None
        ),
        temperature=temperature,
        humidity=humidity,
    )

# 生成したログを一括登録し、日別集計タスクと最終通信時刻を更新する。
@transaction.atomic
def register_sample_logs(registered_devices, device_specs, measurement_times_by_device, start_at, end_at):
    rng = random.Random(88)
    weather_by_day = build_daily_weather(start_at, end_at)
    registered_log_count = 0

    active_plants = list(
        Plant.objects.filter(
            custom_name__in=["サンプル用パキラ", "サンプル用ポトス"]
        ).order_by("id")
    )

    for device_index, (device, device_spec, measured_times) in enumerate(zip(
        registered_devices,
        device_specs,
        measurement_times_by_device,
    )):
        device_end_at = get_device_end_at(end_at, device_spec)
        config_applied_at = get_config_applied_at(
            start_at,
            device_end_at,
            device_index,
        )

        current_plant_index = next(
            index
            for index, plant in enumerate(active_plants)
            if plant.pk == device.plant_id
        )
        replacement_plant = active_plants[
            (current_plant_index + 1) % len(active_plants)
        ]
        reassignment_at = start_at + (device_end_at - start_at) * 0.65

        sensor_state = {
            "last_measured_at": None,
            "temperature_offset": 0.0,
            "humidity_offset": 0.0,
            "soil_offset": 0.0,
        }

        logs = []
        for measured_at in measured_times:
            plant = get_sample_plant_at(
                device,
                measured_at,
                reassignment_at,
                replacement_plant,
            )
            effective_device_spec = get_effective_device_spec(
                device_spec,
                measured_at,
                device_index,
                config_applied_at,
            )
            logs.append(
                build_sample_sensor_log(
                    device,
                    effective_device_spec,
                    plant,
                    start_at,
                    measured_at,
                    rng,
                    weather_by_day,
                    sensor_state,
                )
            )

        SensorLog.objects.bulk_create(logs, batch_size=1000)
        registered_log_count += len(logs)

        # ログの植物と日本時間の日付ごとに、未処理タスクを作る。
        task_keys = {
            (
                log.plant_id,
                timezone.localdate(log.measured_at, timezone=JAPAN_TZ),
            )
            for log in logs
        }
        plant_by_id = {plant.pk: plant for plant in active_plants}

        for plant_id, summary_date in task_keys:
            DailySensorAggregationTask.objects.update_or_create(
                device=device,
                plant=plant_by_id[plant_id],
                summary_date=summary_date,
                defaults={
                    "status": DailySensorAggregationTask.Status.PENDING,
                    "last_error": "",
                },
            )

        device.last_seen_at = measured_times[-1]
        device.plant = replacement_plant

        if device_index == 0:
            device.desired_soil_enabled = False
            device.reported_soil_enabled = False
            device.config_version = 2
            device.applied_config_version = 2
            device.interval_seconds = device_spec["interval_seconds"] * 2

        device.save(update_fields=[
            "last_seen_at",
            "plant",
            "desired_soil_enabled",
            "reported_soil_enabled",
            "config_version",
            "applied_config_version",
            "interval_seconds",
        ])

    # ログがない日の集計結果を確認するため、期間直前に未処理タスクを作る。
    first_device = registered_devices[0]
    no_log_date = (
        timezone.localdate(start_at, timezone=JAPAN_TZ)
        - timedelta(days=1)
    )
    DailySensorAggregationTask.objects.update_or_create(
        device=first_device,
        plant=first_device.plant,
        summary_date=no_log_date,
        defaults={
            "status": DailySensorAggregationTask.Status.PENDING,
            "attempt_count": 0,
            "last_attempt_at": None,
            "last_error": "",
        },
    )

    # 集計状態表示で失敗タスクを確認できるよう、失敗状態を1件作る。
    failed_task_date = no_log_date - timedelta(days=1)
    DailySensorAggregationTask.objects.update_or_create(
        device=first_device,
        plant=first_device.plant,
        summary_date=failed_task_date,
        defaults={
            "status": DailySensorAggregationTask.Status.FAILED,
            "attempt_count": 1,
            "last_attempt_at": timezone.now(),
            "last_error": "サンプル用の失敗状態確認",
        },
    )

    return registered_log_count

# サンプルデバイスと植物に紐づくログ・集計データを削除する。
@transaction.atomic
def clear_sample_data():
    device_ids = list(
        Device.objects.filter(
            device_name__startswith="サンプル用デバイス"
        ).values_list("id", flat=True)
    )

    log_count = SensorLog.objects.filter(device_id__in=device_ids).count()
    summary_count = DailySensorSummary.objects.filter(
        device_id__in=device_ids
    ).count()
    task_count = DailySensorAggregationTask.objects.filter(
        device_id__in=device_ids
    ).count()
    device_count = len(device_ids)

    SensorLog.objects.filter(device_id__in=device_ids).delete()
    DailySensorSummary.objects.filter(device_id__in=device_ids).delete()
    DailySensorAggregationTask.objects.filter(
        device_id__in=device_ids
    ).delete()
    Device.objects.filter(id__in=device_ids).delete()

    Plant.objects.filter(
        custom_name__in=[
            "サンプル用パキラ",
            "サンプル用ポトス",
            "アーカイブ済みサンプル植物",
        ]
    ).delete()
    PlantMaster.objects.filter(name="サンプル用観葉植物").delete()

    return {
        "devices": device_count,
        "logs": log_count,
        "summaries": summary_count,
        "tasks": task_count,
    }