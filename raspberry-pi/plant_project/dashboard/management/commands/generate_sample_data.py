# ==========================================
# センサーログ生成コマンド
# ==========================================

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
from dashboard.services.sample_data_generator import (
    build_device_specs,
    build_interval_measurement_times,
    build_measurement_times,
    get_generation_window,
)
from dashboard.services.sample_data_scenario import (
    get_communication_gap,
    get_config_applied_at,
    get_device_end_at,
)
from dashboard.services.sample_data_repository import (
    create_sample_plants,
    create_sample_devices,
)
from dashboard.services.sample_data_repository import register_sample_logs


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