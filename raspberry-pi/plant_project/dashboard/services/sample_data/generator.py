# ==========================================
# サンプルデータ生成サービス
# ==========================================

# サンプルデータ生成に使う期間、計測時刻、デバイス設定を作成する
#
# ・日本時間での生成期間の計算
# ・指定件数に合わせた計測時刻の配置
# ・計測間隔に沿った計測時刻の作成
# ・通信途絶期間を考慮した計測時刻の調整
# ・指定台数分のサンプルデバイス設定の作成

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone


# サンプルデータの日付と時刻の計算に使うタイムゾーン
JAPAN_TZ = ZoneInfo("Asia/Tokyo")


# 指定日数分のサンプルデータを生成する期間を、日本時間で返す。
def get_generation_window(days):
    # 今日から指定日数前の日付を生成開始日にする。
    now = timezone.now().astimezone(JAPAN_TZ)
    start_date = (
        timezone.localdate(now, timezone=JAPAN_TZ)
        - timedelta(days=days)
    )

    # 開始日の午前0時から現在時刻までを生成期間にする。
    start_at = datetime.combine(start_date, time.min, tzinfo=JAPAN_TZ)
    return start_at, now


# 生成期間内にある除外区間を整理し、重複区間をまとめる。
def _normalize_gaps(start_at, end_at, gap=None, additional_gaps=None):
    # 既存の単一区間と、追加の区間を1つのリストにまとめる。
    gaps = []
    if gap is not None:
        gaps.append(gap)
    if additional_gaps is not None:
        gaps.extend(additional_gaps)

    # 生成期間と重なる部分だけを残し、開始時刻順に並べる。
    clipped_gaps = []
    for gap_start, gap_end in sorted(gaps):
        clipped_start = max(start_at, gap_start)
        clipped_end = min(end_at, gap_end)

        # 生成期間と重ならない区間は対象外にする。
        if clipped_start >= clipped_end:
            continue

        # 重なる区間や隣接する区間は、ひとつにまとめる。
        if clipped_gaps and clipped_start <= clipped_gaps[-1][1]:
            previous_start, previous_end = clipped_gaps[-1]
            clipped_gaps[-1] = (
                previous_start,
                max(previous_end, clipped_end),
            )
        else:
            clipped_gaps.append((clipped_start, clipped_end))

    return clipped_gaps


# 除外区間を取り除き、計測できる時間帯の一覧を作る。
def _build_available_segments(start_at, end_at, gaps):
    segments = []
    current_at = start_at

    # 除外区間の前後を、計測可能な区間として切り出す。
    for gap_start, gap_end in gaps:
        if current_at < gap_start:
            segments.append(
                (current_at, gap_start - timedelta(microseconds=1))
            )
        current_at = max(current_at, gap_end)

    # 最後の除外区間から生成終了時刻までに計測可能な時間があれば追加する。
    if current_at < end_at:
        segments.append((current_at, end_at))

    # 除外区間がなければ、生成期間全体を計測可能な区間にする。
    if not gaps:
        segments.append((start_at, end_at))

    return segments


# 通信途絶の時間を避け、指定件数分の計測時刻を配置する。
def build_measurement_times(
    start_at,
    end_at,
    count,
    gap=None,
    additional_gaps=None,
):
    # 通信途絶などの区間を整理し、計測可能な時間帯を求める。
    gaps = _normalize_gaps(
        start_at,
        end_at,
        gap=gap,
        additional_gaps=additional_gaps,
    )
    segments = _build_available_segments(start_at, end_at, gaps)

    # 計測できる区間がない場合は、呼び出し元にエラーを知らせる。
    if not segments:
        raise ValueError("除外区間を避けて計測できる時間がありません。")

    # 1件だけの場合は、最後の計測可能時刻を返す。
    if count == 1:
        return [segments[-1][1]]

    # 除外区間を除いた、計測可能時間の合計を求める。
    active_seconds = sum(
        (segment_end - segment_start).total_seconds()
        for segment_start, segment_end in segments
    )

    # 計測可能な時間全体に、指定件数を均等に配置する。
    times = []
    for index in range(count):
        remaining_seconds = active_seconds * index / (count - 1)

        # 経過時間が含まれる区間を探し、実際の日時へ変換する。
        for segment_start, segment_end in segments:
            segment_seconds = (segment_end - segment_start).total_seconds()
            if remaining_seconds <= segment_seconds:
                times.append(
                    segment_start + timedelta(seconds=remaining_seconds)
                )
                break

            # 区間を通過した分を差し引き、次の区間を調べる。
            remaining_seconds -= segment_seconds

    # 全件の計測時刻を作成してから呼び出し元へ返す。
    return times


# 設定変更と複数の除外区間を考慮し、計測間隔に沿った時系列を作る。
def build_interval_measurement_times(
    start_at,
    end_at,
    interval_seconds,
    gap=None,
    change_at=None,
    changed_interval_seconds=None,
    additional_gaps=None,
):
    # 通信途絶などの区間を整理する。
    gaps = _normalize_gaps(
        start_at,
        end_at,
        gap=gap,
        additional_gaps=additional_gaps,
    )

    # 開始時刻が除外区間なら、その終了時刻を最初の計測時刻にする。
    first_gap = next(
        (
            (gap_start, gap_end)
            for gap_start, gap_end in gaps
            if gap_start <= start_at < gap_end
        ),
        None,
    )
    if first_gap is None:
        times = [start_at]
        current_at = start_at
    else:
        current_at = first_gap[1]
        times = [current_at] if current_at <= end_at else []

    while True:
        # 設定変更時刻を過ぎたら、変更後の計測間隔を使う。
        active_interval = interval_seconds
        if (
            change_at is not None
            and changed_interval_seconds is not None
            and current_at >= change_at
        ):
            active_interval = changed_interval_seconds

        # 現在時刻から、次の計測予定時刻を求める。
        next_at = current_at + timedelta(seconds=active_interval)

        # 設定変更時刻をまたぐ場合は、その時刻に計測点を置く。
        if change_at is not None and current_at < change_at < next_at:
            next_at = change_at

        # 次の計測予定が除外区間に入る場合は、区間の終了時刻まで進める。
        for gap_start, gap_end in gaps:
            if (
                current_at < gap_end
                and next_at >= gap_start
            ):
                next_at = gap_end

        # 生成期間の終わりを超えたら、時刻の作成を終了する。
        if next_at > end_at:
            break

        # 時刻が進まない設定は無限ループにつながるため、エラーにする。
        if next_at <= current_at:
            raise ValueError("計測時刻を前へ進められません。")

        # 次の計測時刻を記録し、次のループへ進む。
        times.append(next_at)
        current_at = next_at

    # 生成した計測時刻の一覧を呼び出し元へ返す。
    return times


# 指定台数分のサンプルデバイス設定を作成する。
def build_device_specs(device_count):
    specs = []

    for index in range(device_count):
        # デバイスごとに接続状態を交互にし、表示確認に使える差をつける。
        is_online = index % 2 == 0

        # 2台目だけ土壌センサーを無効にする。
        soil_enabled = index != 1

        # デバイス名、MACアドレス、計測間隔、センサー状態を設定する。
        specs.append({
            "device_name": f"サンプル用デバイス{index + 1}",
            "mac_address": f"02:00:00:00:00:{index + 1:02X}",
            "interval_seconds": 300 if index % 2 == 0 else 600,
            "is_online": is_online,
            "dht_enabled": True,
            "soil_enabled": soil_enabled,
            "light_enabled": True,
        })

    # 作成したデバイス設定を呼び出し元へ返す。
    return specs