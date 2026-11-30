# ==========================================
# サンプルデータ運用シナリオサービス
# ==========================================

# サンプルデバイスに発生する運用イベントを計算する。
#
# ・デバイスの接続状態に応じたログ生成終了時刻
# ・設定変更の適用時刻
# ・通信途絶の時間帯
# ・植物の付け替え時刻に応じた担当植物
# ・設定変更後のデバイス状態

from datetime import datetime, time, timedelta

from django.utils import timezone

from dashboard.services.sample_data_generator import JAPAN_TZ


# デバイスの接続状況に合わせて、ログ生成の終了時刻を返す。
def get_device_end_at(end_at, device_spec):
    # 接続中のデバイスは現在時刻までログを生成する。
    if device_spec["is_online"]:
        return end_at

    # 未接続のデバイスは数時間前からログが途絶えた状態にする。
    return end_at - timedelta(hours=3)


# 1台目の設定変更が適用される時刻を返す。
def get_config_applied_at(start_at, end_at, device_index):
    # 設定変更イベントは1台目のデバイスにだけ設定する。
    if device_index != 0:
        return None

    # 生成期間の途中で設定が変わるよう、期間の60%地点を使う。
    return start_at + (end_at - start_at) * 0.60


# 1台目に再現する昨日の通信途絶時間を返す。
def get_communication_gap(start_at, end_at, device_index):
    # 通信途絶イベントは1台目のデバイスにだけ設定する。
    if device_index != 0:
        return None

    # 昨日の11時から14時まで通信途絶の時間帯にする。
    yesterday = (
        timezone.localdate(end_at, timezone=JAPAN_TZ)
        - timedelta(days=1)
    )
    gap_start = datetime.combine(yesterday, time(11), tzinfo=JAPAN_TZ)
    gap_end = datetime.combine(yesterday, time(14), tzinfo=JAPAN_TZ)

    # 通信途絶時間が生成期間と重ならなければ、途絶イベントを作らない。
    if gap_end <= start_at or gap_start >= end_at:
        return None

    return gap_start, gap_end


# 生成期間内でログを作らない日の時間帯を返す。
def get_no_log_gap(start_at, end_at):
    # 生成開始日を、空ログ日にする。
    no_log_date = timezone.localdate(start_at, timezone=JAPAN_TZ)

    # 空ログ日の午前0時から、翌日の午前0時までを除外区間にする。
    gap_start = datetime.combine(
        no_log_date,
        time.min,
        tzinfo=JAPAN_TZ,
    )
    gap_end = gap_start + timedelta(days=1)

    # 生成期間に含まれる部分だけを除外対象にする。
    gap_start = max(start_at, gap_start)
    gap_end = min(end_at, gap_end)

    # 生成期間と重ならない場合は、除外区間を返さない。
    if gap_start >= gap_end:
        return None

    return gap_start, gap_end


# 計測時刻に応じて、付け替え前後の担当植物を返す。
def get_sample_plant_at(device, measured_at, reassignment_at, replacement_plant):
    # 付け替え時刻より前のログには、以前の担当植物に紐づける。
    if measured_at < reassignment_at:
        return device.plant

    # 付け替え時刻以降のログには、新しい担当植物を紐づける。
    return replacement_plant


# 設定適用後のセンサー有効状態を、計測時刻に応じて返す。
def get_effective_device_spec(
        device_spec,
        measured_at,
        device_index,
        config_applied_at,
):
    # 元の設定を保ち、計測時刻ごとに使う設定を別に作る。
    effective_spec = dict(device_spec)

    # 1台目は設定変更後に土壌水分センサーを無効化し、計測間隔を延ばす。
    if device_index == 0 and measured_at >= config_applied_at:
        effective_spec["soil_enabled"] = False
        effective_spec["interval_seconds"] *= 2

    return effective_spec