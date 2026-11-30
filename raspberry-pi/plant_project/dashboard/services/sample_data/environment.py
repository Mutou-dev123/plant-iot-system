# ==========================================
# サンプルデータ環境生成サービス
# ==========================================

# センサー値の生成に使う日ごとの環境条件を作成する
#
# ・前日の天気が続きやすい日別の天気設定
# ・水やり後に土壌raw値が乾燥側へ戻る推移

from datetime import timedelta
import random

from django.utils import timezone

from dashboard.services.sample_data.generator import JAPAN_TZ


# 前日の天気が続きやすい日別の天気設定を作る。
def build_daily_weather(start_at, end_at):
    # 固定seedを使い、毎回同じ期間には同じ天気の並びを作る。
    rng = random.Random(8801)

    # 8801は乱数の並びを固定するためのseed。固定値なら別の整数でも問題ない。

    # 生成期間の開始日と終了日を日本時間の日付で求める。
    first_day = timezone.localdate(start_at, timezone=JAPAN_TZ)
    last_day = timezone.localdate(end_at, timezone=JAPAN_TZ)

    weather_by_day = {}
    weather_types = ["晴れ", "曇り", "雨"]
    current_day = first_day
    previous_weather = rng.choice(weather_types)

    # 1日ずつ天気を決め、日付をキーにして保存する。
    while current_day <= last_day:
        # 前日と同じ天気が続きやすくし、ときどき別の天気に変える。
        # 前日と同じ天気は約65％の確率で続く。
        if current_day != first_day and rng.random() >= 0.65:
            alternatives = [
                weather for weather in weather_types
                if weather != previous_weather
            ]
            previous_weather = rng.choice(alternatives)

        weather_by_day[current_day] = previous_weather
        current_day += timedelta(days=1)

    return weather_by_day


# 3日ごとの水やり後に、土壌raw値が乾燥側へ戻る値を計算する。
def calculate_soil_raw(start_at, measured_at):
    # 生成開始日の翌日9時を、最初の水やり時刻にする。
    first_watering_at = start_at + timedelta(days=1, hours=9)

    # 最初の水やり前は、時間経過に合わせて少しずつ乾燥させる。
    if measured_at < first_watering_at:
        elapsed_days = (measured_at - start_at).total_seconds() / 86400

        # 1750 -> 最初の水やり前の土壌センサーraw値の開始値
        # 30 -> raw値が1日当たりに増える量
        # raw値 = 1750 + 経過日数 × 30
        return 1750 + elapsed_days * 30

    # total_seconds()は経過時間を秒で返すため、86400で割って日数に換算する。
    # 24時間 × 60分 × 60秒 = 86400秒
    # 例えば経過時間が172,800秒なら、elapsed_daysは2となる。

    # 最初の水やり後は、3日ごとに水やりを行ったものとして扱う。
    watering_interval = timedelta(days=3)
    elapsed_since_first_watering = measured_at - first_watering_at
    watering_number = elapsed_since_first_watering // watering_interval
    last_watering_at = first_watering_at + watering_interval * watering_number

    # 直近の水やりから経過した日数を求める。
    days_since_watering = (
        measured_at - last_watering_at
    ).total_seconds() / 86400

    # 水やり直後は湿潤側のraw値にし、その後は日ごとに乾燥側へ進める。
    # 800 -> 水やり直後の土壌raw値
    # 400 -> 水やりから1日経過するごとに増えるraw値の量
    # 800 + 直近の水やりから計測時刻までの経過日数 * 400
    return 800 + days_since_watering * 400