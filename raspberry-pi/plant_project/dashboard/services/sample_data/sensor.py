# ==========================================
# サンプルセンサーログ生成サービス
# ==========================================

# 環境条件とデバイス設定を使い、センサーログを1件生成する
#
# ・時刻と天気に応じた光、温度、湿度の値
# ・計測間隔に応じたセンサー値のゆるやかな変化
# ・水やりイベントとセンサー状態に応じた土壌raw値
# ・欠測とまれな外れ値
# ・raw値から変換した保存用データ

import math
from datetime import timedelta

from dashboard.models import SensorLog
from dashboard.services.conversion_service import ConversionService
from dashboard.services.sample_data.environment import calculate_soil_raw
from dashboard.services.sample_data.generator import JAPAN_TZ


# 1回分のraw値を生成し、変換済みの値とともにログオブジェクトを作る。
def build_sample_sensor_log(
    device,
    device_spec,
    plant,
    start_at,
    measured_at,
    rng,
    weather_by_day,
    sensor_state,
):
    # 日本時間に変換し、時刻に応じた日照の位置を求める。
    local_time = measured_at.astimezone(JAPAN_TZ)
    hour = local_time.hour + local_time.minute / 60
    daylight_position = max(0.0, min(1.0, (hour - 6.5) / 10))
    sunlight = math.sin(math.pi * daylight_position)

    # 当日の天気に応じて、光・温度・湿度への影響を設定する。
    weather = weather_by_day[local_time.date()]
    weather_profile = {
        "晴れ": {
            "light_peak": 3500,
            "temperature_range": 5.0,
            "humidity_drop": 14,
        },
        "曇り": {
            "light_peak": 2300,
            "temperature_range": 3.2,
            "humidity_drop": 8,
        },
        "雨": {
            "light_peak": 1400,
            "temperature_range": 1.8,
            "humidity_drop": 4,
        },
    }[weather]

    # 数十分単位の雲の変化を光の値に加える。
    slow_cloud_wave = 0.85 + 0.15 * math.sin(
        2 * math.pi * hour / 2.5 + local_time.date().toordinal()
    )

    # raw値4095を暗い状態として、時間と天気に応じた光のraw値を作る。
    light_raw = int(max(
        0,
        min(
            4095,
            4095 - weather_profile["light_peak"] * sunlight * slow_cloud_wave,
        ),
    ))

    # 前回計測からの経過時間を使い、計測間隔に応じた揺れ幅を決める。
    if sensor_state["last_measured_at"] is None:
        elapsed_seconds = device_spec["interval_seconds"]
    else:
        elapsed_seconds = (
            measured_at - sensor_state["last_measured_at"]
        ).total_seconds()

    # 5分間隔を基準にし、時間が長いほど変化幅を大きくする。
    step_scale = math.sqrt(max(elapsed_seconds, 1) / 300)

    # 温度、湿度、土壌のオフセットをランダムウォークで少しずつ変える。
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

    # 次回計測で点間の経過時間を計算できるよう、今回の時刻を保存する。
    sensor_state["last_measured_at"] = measured_at

    # 日照と天気を基本値にし、小さなノイズを加えて温度と湿度を作る。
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
        +rng.gauss(0, 0.2),
        1,
    )

    # 水やり後の乾燥推移に土壌の揺れと小さなノイズを加える。
    soil_raw = int(max(
        500,
        min(
            2550,
            calculate_soil_raw(start_at, measured_at)
            + sensor_state["soil_offset"]
            + rng.gauss(0, 3),
        ),
    ))

    # センサーが無効、またはごくまれに欠測した場合は値をNoneにする。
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

    # まれに適正範囲を外れる値を加え、アラート表示を確認できるようにする。
    if temperature is not None and rng.random() < 0.002:
        temperature = round(temperature + rng.choice((-6.0, 6.0)), 1)

    if humidity is not None and rng.random() < 0.002:
        humidity = round(humidity + rng.choice((-20.0, 20.0)), 1)

    if soil_raw is not None and rng.random() < 0.002:
        soil_raw = max(500, min(2550, soil_raw + rng.choice((-250, 250))))

    if light_raw is not None and rng.random() < 0.002:
        light_raw = max(0, min(4095, light_raw + rng.choice((-1200, 1200))))

    # raw値と変換後の値を揃えて、センサーログオブジェクトを作る。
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