# ==========================================
# サンプルデータ登録サービス
# ==========================================

# サンプル用の植物とデバイスをデータベースに登録する。
#
# ・植物マスタと通常／アーカイブ済み植物の登録
# ・サンプルデバイスの設定と植物への紐づけ
# ・センサーログと日別集計タスクの登録
# ・サンプルデータだけを対象にした削除

from datetime import timedelta
import random

from django.db import transaction
from django.utils import timezone

from dashboard.models import (
    DailySensorSummary,
    DailySensorAggregationTask,
    Device,
    Plant,
    PlantMaster,
    SensorLog,
)
from dashboard.services.sample_data_environment import build_daily_weather
from dashboard.services.sample_data_generator import JAPAN_TZ
from dashboard.services.sample_data_scenario import (
    get_config_applied_at,
    get_device_end_at,
    get_effective_device_spec,
    get_sample_plant_at,
)
from dashboard.services.sample_data_sensor import build_sample_sensor_log


# サンプル用の植物マスタと、通常・アーカイブ済みの植物を作成する。
def create_sample_plants():
    # 植物マスタが既にあれば再利用し、なかれば適正範囲と目標値を設定する。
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

    # 通常の植物2件と、アーカイブ済み植物1件を登録する。
    plant_specs = [
        ("サンプル用パキラ", False),
        ("サンプル用ポトス", False),
        ("アーカイブ済みサンプル植物", True),
    ]

    plants = []
    for custom_name, is_archived in plant_specs:
        # 同じ名前の植物があれば再利用し、新規作成時にマスタと状態を設定する。
        plant, _ = Plant.objects.get_or_create(
            custom_name=custom_name,
            defaults={
                "plant_master": plant_master,
                "is_archived": is_archived,
            },
        )
        plants.append(plant)

    # 作成または取得した植物を呼び出し元へ返す。
    return plants


# サンプルデバイスを設定し、アクティブなサンプル植物に紐づける。
def create_sample_devices(device_specs, plants):
    # アーカイブ済み植物を除き、利用できる植物だけを割り当てる。
    active_plants = [plant for plant in plants if not plant.is_archived]
    registered_devices = []

    for index, spec in enumerate(device_specs):
        # 複数台の場合は、利用可能な植物へ順番に割り当てる。
        plant = active_plants[index % len(active_plants)]

        # 同じデバイス名があれば更新し、なければ新規登録する。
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

    # 登録または更新したデバイスを呼び出し元へ返す。
    return registered_devices


# 生成したログを一括登録し、日別集計タスクと最終通信日時を更新する。
@transaction.atomic
def register_sample_logs(
    registered_devices,
    device_specs,
    measurement_times_by_device,
    start_at,
    end_at,
):
    # 固定seedでログ値を生成し、同じ条件で結果を再現できるようにする。
    rng = random.Random(88)
    weather_by_day = build_daily_weather(start_at, end_at)
    registered_log_count = 0

    # サンプルデバイスの担当先として使う、通常状態の植物を取得する。
    active_plants = list(
        Plant.objects.filter(
            custom_name__in=["サンプル用パキラ", "サンプル用ポトス"]
        ).order_by("id")
    )

    # 空ログ日の集計タスクに使う日付を、日本時間で取得する。
    no_log_date = timezone.localdate(start_at, timezone=JAPAN_TZ)

    # デバイスごとにログを生成して登録する。
    for device_index, (device, device_spec, measured_times) in enumerate(zip(
        registered_devices,
        device_specs,
        measurement_times_by_device,
    )):
        # 接続状態と設定変更時刻を、今回のデバイス用に決める。
        device_end_at = get_device_end_at(end_at, device_spec)
        config_applied_at = get_config_applied_at(
            start_at,
            device_end_at,
            device_index,
        )

        # 現在の担当植物を起点に、付け替え後の植物を選ぶ。
        current_plant_index = next(
            index
            for index, plant in enumerate(active_plants)
            if plant.pk == device.plant_id
        )
        replacement_plant = active_plants[
            (current_plant_index + 1) % len(active_plants)
        ]

        # 生成期間の65%地点で担当植物を付け替える。
        reassignment_at = start_at + (device_end_at - start_at) * 0.65

        # センサー値を前回値から連続して変化させるための状態を初期化する。
        sensor_state = {
            "last_measured_at": None,
            "temperature_offset": 0.0,
            "humidity_offset": 0.0,
            "soil_offset": 0.0,
        }

        logs = []
        for measured_at in measured_times:
            # 計測時刻に応じて、そのログに紐づける植物を決める。
            plant = get_sample_plant_at(
                device,
                measured_at,
                reassignment_at,
                replacement_plant,
            )

            # 設定変更の適用後なら、変更後のセンサー状態を使う。
            effective_device_spec = get_effective_device_spec(
                device_spec,
                measured_at,
                device_index,
                config_applied_at,
            )

            # センサー値を作り、登録用ログ一覧に追加する。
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

        # 大量のログをまとめて登録し、登録件数を加算する。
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

        # この日は全デバイスのログを除外しているため、未処理タスクだけを作る。
        DailySensorAggregationTask.objects.update_or_create(
            device=device,
            plant=device.plant,
            summary_date=no_log_date,
            defaults={
                "status": DailySensorAggregationTask.Status.PENDING,
                "attempt_count": 0,
                "last_attempt_at": None,
                "last_error": "",
            },
        )

        # 最終ログの計測時刻と、付け替え後の担当植物をデバイスへ反映する。
        device.last_seen_at = measured_times[-1]
        device.plant = replacement_plant

        # 1台目は設定変更後のセンサー状態とバージョンを保存する。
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

    first_device = registered_devices[0]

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

    # 登録したセンサーログの合計件数を呼び出し元へ返す。
    return registered_log_count


# サンプルデバイスと植物に紐づくログ・集計データを削除する。
@transaction.atomic
def clear_sample_data():
    # サンプル用デバイスのIDを取得し、関連データの削除対象を限定する。
    device_ids = list(
        Device.objects.filter(
            device_name__startswith="サンプル用デバイス"
        ).values_list("id", flat=True)
    )

    # 削除結果を表示するため、削除前に各データの件数を数える。
    log_count = SensorLog.objects.filter(device_id__in=device_ids).count()
    summary_count = DailySensorSummary.objects.filter(
        device_id__in=device_ids
    ).count()
    task_count = DailySensorAggregationTask.objects.filter(
        device_id__in=device_ids
    ).count()
    device_count = len(device_ids)

    # 外部キーで参照されているデータから順に削除する。
    SensorLog.objects.filter(device_id__in=device_ids).delete()
    DailySensorSummary.objects.filter(device_id__in=device_ids).delete()
    DailySensorAggregationTask.objects.filter(
        device_id__in=device_ids
    ).delete()
    Device.objects.filter(id__in=device_ids).delete()

    # サンプル用の植物と植物マスタを削除する。
    Plant.objects.filter(
        custom_name__in=[
            "サンプル用パキラ",
            "サンプル用ポトス",
            "アーカイブ済みサンプル植物",
        ]
    ).delete()
    PlantMaster.objects.filter(name="サンプル用観葉植物").delete()

    # 削除した件数を呼び出し元へ返す。
    return {
        "devices": device_count,
        "logs": log_count,
        "summaries": summary_count,
        "tasks": task_count,
    }