# テスト結果・実行時間を収集し、実行中と終了後のレポートを表示する。

import time
import unittest
from collections import defaultdict


CATEGORY_MAP = {
    "test_api": "API",
    "test_views": "画面",
    "test_models": "モデル",
    "test_forms": "フォーム",
    "test_commands": "コマンド",
}
REPORT_WIDTH = 110


# RichProgressDisplay：テスト結果から進捗表示を組み立てる
class RichProgressDisplay:
    # 表示対象のテスト結果を保持する
    def __init__(self, result):
        self.result = result

    # Live の再描画時に最新の進捗を返す
    def __rich_console__(self, console, options):
        from rich.console import Group
        from rich.panel import Panel
        from rich.text import Text

        result = self.result
        total = result.total_count
        completed = result.completed
        remaining = max(total - completed, 0)
        bar_width = 32
        progress_rate = completed / total if total else 0
        filled_width = int(progress_rate * bar_width)
        progress_bar = "█" * filled_width + "░" * (
            bar_width - filled_width
        )

        elapsed = (
            time.perf_counter() - result.started_at
            if result.started_at is not None
            else 0
        )
        if completed:
            average_duration = sum(
                duration for _, duration in result.durations
            ) / completed
            eta = average_duration * remaining
            eta_text = f"{eta:.1f}秒"
        elif remaining:
            eta_text = "計算中"
        else:
            eta_text = "0.0秒"

        lines = Group(
            Text(f"{completed}/{total} テスト完了  残り {remaining}"),
            Text(progress_bar, style="green"),
            Text(
                "成功 {success}  失敗 {failed}  スキップ {skipped}".format(
                    **result.progress_counts
                )
            ),
            Text(f"現在: {result.current_test}"),
            Text(f"経過: {elapsed:.1f}秒  ETA: {eta_text}"),
        )
        panel_width = min(REPORT_WIDTH, options.max_width)
        yield Panel(
            lines,
            title="テスト進捗",
            width=panel_width,
        )


# RichTestResult：テスト結果・所要時間・カテゴリ別件数を記録する
class RichTestResult(unittest.TextTestResult):
    # 集計に使う状態を初期化する
    def __init__(
        self,
        stream,
        descriptions,
        verbosity,
        total_count=0,
    ):
        super().__init__(stream, descriptions, verbosity)
        self.dots = False
        self.showAll = False
        self.total_count = total_count
        self.started_at = None
        self.test_started_at = None
        self.durations = []
        self.outcomes = {}
        self.categories = defaultdict(
            lambda: {
                "実行": 0,
                "成功": 0,
                "失敗": 0,
                "スキップ": 0,
            }
        )
        self.progress = None
        self.progress_task_id = None
        self.live = None
        self.current_test = "準備中"
        self.completed = 0
        self.progress_counts = {
            "success": 0,
            "failed": 0,
            "skipped": 0,
        }
        self.interrupted_count = 0

    # テストスイート全体の計測と Live 表示を開始する
    def startTestRun(self):
        self.started_at = time.perf_counter()
        super().startTestRun()
        self._start_live()

    # Live 表示を開始する
    def _start_live(self):
        try:
            from rich.console import Console
            from rich.live import Live

            console = Console(file=self.stream)
            self.live = Live(
                RichProgressDisplay(self),
                console=console,
                refresh_per_second=5,
                redirect_stdout=True,
                redirect_stderr=True,
            )
            self.live.start()
        except Exception:
            self.live = None

    # 個別テストの計測を開始し、表示中のテスト名を更新する
    def startTest(self, test):
        self.test_started_at = time.perf_counter()
        self.current_test = test.id()
        super().startTest(test)

    # 正常終了したテストを成功として記録する
    def addSuccess(self, test):
        self.outcomes[test.id()] = "成功"
        super().addSuccess(test)

    # 失敗したテストを集計対象として記録する
    def addFailure(self, test, err):
        self.outcomes[test.id()] = "失敗"
        super().addFailure(test, err)

    # エラーになったテストを集計対象として記録する
    def addError(self, test, err):
        self.outcomes[test.id()] = "失敗"
        super().addError(test, err)

    # スキップされたテストを記録する
    def addSkip(self, test, reason):
        self.outcomes[test.id()] = "スキップ"
        super().addSkip(test, reason)

    # 期待された失敗をスキップ相当として記録する
    def addExpectedFailure(self, test, err):
        self.outcomes[test.id()] = "スキップ"
        super().addExpectedFailure(test, err)

    # 予期しない成功を失敗として記録する
    def addUnexpectedSuccess(self, test):
        self.outcomes[test.id()] = "失敗"
        super().addUnexpectedSuccess(test)

    # サブテストの失敗も親テストの結果へ反映する
    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.outcomes[test.id()] = "失敗"
        super().addSubTest(test, subtest, err)

    # テストごとの時間・カテゴリ・進捗件数を記録する
    def stopTest(self, test):
        elapsed = time.perf_counter() - self.test_started_at
        module_name = test.__class__.__module__.rsplit(".", 1)[-1]
        category = self._get_category(module_name)
        outcome = self.outcomes.get(test.id())
        if outcome is None:
            self.interrupted_count += 1
            self.current_test = f"中断: {test.id()}"
            self.test_started_at = None
            super().stopTest(test)
            return

        self.durations.append((test.id(), elapsed))
        self.categories[category]["実行"] += 1
        self.categories[category][outcome] += 1
        self.completed += 1

        count_key = {
            "成功": "success",
            "失敗": "failed",
            "スキップ": "skipped",
        }[outcome]
        self.progress_counts[count_key] += 1
        self.current_test = (
            "完了"
            if self.completed >= self.total_count
            else "次のテストを待機中"
        )
        self.test_started_at = None
        super().stopTest(test)

    # テストファイル名から表示カテゴリを決める
    def _get_category(self, module_name):
        if module_name in CATEGORY_MAP:
            return CATEGORY_MAP[module_name]
        if module_name.endswith("_service"):
            return "サービス"
        return module_name.removeprefix("test_").replace("_", " ").title()

    # Live 表示を停止して終了後レポートを出力する
    def stopTestRun(self):
        if self.live is not None:
            try:
                self.live.stop()
            except Exception:
                pass
            self.live = None

        super().stopTestRun()
        self._print_report()

    # Rich の描画に失敗してもテスト結果や終了コードに影響させない
    def _print_report(self):
        try:
            from rich.console import Console
            from rich.table import Table

            self._render_report(Console, Table)
        except Exception:
            try:
                self.stream.writeln("Rich のレポート表示に失敗しました。")
            except Exception:
                pass

    # 件数・成功率・時間・カテゴリ・遅いテストを表示する
    def _render_report(self, Console, Table):
        failed = (
            len(self.failures)
            + len(self.errors)
            + len(self.unexpectedSuccesses)
        )
        skipped = len(self.skipped) + len(self.expectedFailures)
        interrupted = self.interrupted_count
        succeeded = max(
            self.testsRun - failed - skipped - interrupted, 
            0,
        )
        denominator = self.testsRun - skipped - interrupted
        success_rate = succeeded / denominator * 100 if denominator else 0
        elapsed = (
            time.perf_counter() - self.started_at
            if self.started_at is not None
            else 0
        )
        average_duration = (
            sum(duration for _, duration in self.durations) / len(self.durations)
            if self.durations
            else 0
        )

        console = Console(file=self.stream)
        table_width = min(REPORT_WIDTH, console.width)
        console.print(
            f"\n[bold]テスト結果[/bold]  "
            f"実行 {self.completed}/{self.total_count}  "
            f"成功 {succeeded} 失敗 {failed} スキップ {skipped}"
        )
        console.print(
            f"成功率 {success_rate:.1f}%  "
            f"総時間 {elapsed:.2f}秒  "
            f"平均 {average_duration:.3f}秒"
        )

        if self.completed < self.total_count:
            status = "[bold yellow]中断・途中終了[/bold yellow]"
        elif failed:
            status = "[bold red]失敗[/bold red]"
        else:
            status = "[bold green]成功[/bold green]"
        console.print(status)

        category_table = Table(title="カテゴリ別")
        category_table.add_column("カテゴリ")
        category_table.add_column("実行", justify="right")
        category_table.add_column("成功", justify="right")
        category_table.add_column("失敗", justify="right")
        category_table.add_column("スキップ", justify="right")

        for category, counts in sorted(self.categories.items()):
            category_table.add_row(
                category,
                str(counts["実行"]),
                str(counts["成功"]),
                str(counts["失敗"]),
                str(counts["スキップ"]),
            )
        console.print(category_table)

        slow_table = Table(
            title="実行時間 TOP5",
            width=table_width,
            expand=True,
        )
        slow_table.add_column("テスト")
        slow_table.add_column("時間", justify="right")

        for test_name, duration in sorted(
            self.durations,
            key=lambda item: item[1],
            reverse=True,
        )[:5]:
            slow_table.add_row(test_name, f"{duration:.3f}秒")
        console.print(slow_table)