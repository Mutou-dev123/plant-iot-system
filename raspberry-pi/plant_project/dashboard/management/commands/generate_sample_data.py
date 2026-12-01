# ==========================================
# センサーログ生成コマンド
# ==========================================

# ノートPCでの画面確認用サンプルデータを生成・登録する
#
# ・植物、デバイス、センサーログのサンプル登録
# ・指定したデバイス数、ログ件数、生成日数でのデータ生成
# ・dry-runによる登録予定件数の確認
# ・サンプルデータの削除

import sys

from django.core.management.base import BaseCommand, CommandError

from dashboard.services.sample_data.generator import (
    build_device_specs,
    build_interval_measurement_times,
    build_measurement_times,
    get_generation_window,
)
from dashboard.services.sample_data.scenario import (
    get_communication_gap,
    get_config_applied_at,
    get_device_end_at,
    get_no_log_gap,
)
from dashboard.services.sample_data.repository import (
    create_sample_plants,
    create_sample_devices,
    clear_sample_data,
    register_sample_logs,
)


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
            help="生成期間の日数（開始日は今日から指定日数前、終了は現在時刻。省略時: 7）",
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
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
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

        # 全デバイスで共通の空ログ日を決める。
        no_log_gap = get_no_log_gap(start_at, end_at)
        additional_gaps = (
            [no_log_gap]
            if no_log_gap is not None
            else None
        )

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
                    additional_gaps=additional_gaps,
                )
            else:
                measured_times = build_interval_measurement_times(
                    start_at,
                    device_end_at,
                    device_spec["interval_seconds"],
                    gap=communication_gap,
                    additional_gaps=additional_gaps,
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
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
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