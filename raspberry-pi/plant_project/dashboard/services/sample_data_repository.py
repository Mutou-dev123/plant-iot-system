# ==========================================
# サンプルデータ登録サービス
# ==========================================

# サンプル用の植物とデバイスをデータベースに登録する。
#
# ・植物マスタと通常／アーカイブ済み植物の登録
# ・サンプルデバイスの設定と植物への紐づけ

from dashboard.models import Device, Plant, PlantMaster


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