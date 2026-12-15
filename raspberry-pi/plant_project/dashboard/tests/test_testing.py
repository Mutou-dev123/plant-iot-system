# カスタムテスト結果の集計と Live 表示を確認する。

import io
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

from dashboard.testing.result import RichProgressDisplay, RichTestResult


# CaptureTable：Rich の表形式出力をテスト用に記録する
class CaptureTable:
    instances = []

    # 表のタイトルと行を保持する
    def __init__(self, title, width=None, expand=False):
        self.title = title
        self.width = width
        self.expand = expand
        self.columns = []
        self.rows = []
        self.__class__.instances.append(self)

    # 表の列名を記録する
    def add_column(self, label, **kwargs):
        self.columns.append(label)

    # 表の行を記録する
    def add_row(self, *values):
        self.rows.append(values)


# CaptureConsole：Rich の出力内容をテスト用に記録する
class CaptureConsole:
    instances = []

    # 出力先と出力内容を保持する
    def __init__(self, file):
        self.file = file
        self.output = []
        self.__class__.instances.append(self)
        self.width = 120

    # 出力内容を記録する
    def print(self, value):
        self.output.append(value)


# RichTestResultTests：結果集計と Live 表示を検証する
class RichTestResultTests(unittest.TestCase):
    # テスト結果クラスと出力記録を初期化する
    def setUp(self):
        self.stream = io.StringIO()
        self.result = RichTestResult(
            self.stream,
            descriptions=True,
            verbosity=1,
            total_count=3,
        )
        CaptureConsole.instances.clear()
        CaptureTable.instances.clear()

    # 成功・失敗・スキップをカテゴリ別に集計する
    def test_stop_test_counts_outcomes_by_category(self):
        # ApiSampleCase：APIカテゴリの集計に使うテスト
        class ApiSampleCase(unittest.TestCase):
            # 成功結果として扱うテストメソッド
            def sample_success(self):
                pass

        # ServiceSampleCase：サービスカテゴリの集計に使うテスト
        class ServiceSampleCase(unittest.TestCase):
            # 失敗結果として扱うテストメソッド
            def sample_failure(self):
                pass

        # UnknownSampleCase：未知カテゴリの集計に使うテスト
        class UnknownSampleCase(unittest.TestCase):
            # スキップ結果として扱うテストメソッド
            def sample_skipped(self):
                pass

        ApiSampleCase.__module__ = "dashboard.tests.test_api"
        ServiceSampleCase.__module__ = (
            "dashboard.tests.test_environment_service"
        )
        UnknownSampleCase.__module__ = "dashboard.tests.test_new_feature"

        success_test = ApiSampleCase("sample_success")
        failure_test = ServiceSampleCase("sample_failure")
        skipped_test = UnknownSampleCase("sample_skipped")

        # 集計テスト中に実端末の Live を起動しない
        with patch.object(self.result, "_start_live"):
            self.result.startTestRun()

        self.result.startTest(success_test)
        self.result.addSuccess(success_test)
        self.result.stopTest(success_test)

        self.result.startTest(failure_test)
        try:
            raise AssertionError("テスト用の失敗")
        except AssertionError:
            self.result.addFailure(failure_test, sys.exc_info())
        self.result.stopTest(failure_test)

        self.result.startTest(skipped_test)
        self.result.addSkip(skipped_test, "テスト用のスキップ")
        self.result.stopTest(skipped_test)

        self.assertEqual(self.result.testsRun, 3)
        self.assertEqual(self.result.completed, 3)
        self.assertEqual(self.result.progress_counts["success"], 1)
        self.assertEqual(self.result.progress_counts["failed"], 1)
        self.assertEqual(self.result.progress_counts["skipped"], 1)
        self.assertEqual(self.result.categories["API"]["成功"], 1)
        self.assertEqual(self.result.categories["サービス"]["失敗"], 1)
        self.assertEqual(
            self.result.categories["New Feature"]["スキップ"],
            1,
        )

    # KeyboardInterrupt で結果未登録のテストを成功扱いしない
    def test_keyboard_interrupt_is_not_counted_as_success(self):
        # InterruptedSampleCase：割り込み時の結果登録を確認するテストケース
        class InterruptedSampleCase(unittest.TestCase):
            # 成功結果を記録する前に割り込みを発生させる
            def test_interrupted(self):
                raise KeyboardInterrupt

        self.result.total_count = 1
        test = InterruptedSampleCase("test_interrupted")

        with self.assertRaises(KeyboardInterrupt):
            test.run(self.result)

        self.assertEqual(self.result.testsRun, 1)
        self.assertEqual(self.result.completed, 0)
        self.assertEqual(self.result.interrupted_count, 1)
        self.assertEqual(self.result.progress_counts["success"], 0)

        self.result._render_report(CaptureConsole, CaptureTable)

        console = CaptureConsole.instances[-1]
        self.assertIn("実行 0/1", console.output[0])
        self.assertIn("成功 0", console.output[0])
        self.assertEqual(
            console.output[2],
            "[bold yellow]中断・途中終了[/bold yellow]",
        )

    # スキップを除いた実行数を成功率の分母にする
    def test_report_uses_non_skipped_tests_as_success_rate_denominator(self):
        self.result.testsRun = 3
        self.result.failures.append((object(), "traceback"))
        self.result.skipped.append((object(), "理由"))
        self.result.started_at = time.perf_counter()
        self.result.completed = 3
        self.result.durations = [
            ("tests.test_success", 1.0),
            ("tests.test_failure", 2.0),
            ("tests.test_skipped", 3.0),
        ]

        self.result._render_report(CaptureConsole, CaptureTable)

        console = CaptureConsole.instances[-1]
        summary = console.output[0]
        timing_summary = console.output[1]

        self.assertIn("成功 1", summary)
        self.assertIn("失敗 1", summary)
        self.assertIn("スキップ 1", summary)
        self.assertIn("成功率 50.0%", timing_summary)

    # 実行時間の長いテストから順に TOP5 表へ並べる
    def test_slowest_tests_are_sorted_by_duration(self):
        self.result.testsRun = 2
        self.result.started_at = time.perf_counter()
        self.result.completed = 2
        self.result.durations = [
            ("tests.test_fast", 0.1),
            ("tests.test_slow", 2.0),
        ]

        self.result._render_report(CaptureConsole, CaptureTable)

        slow_table = next(
            table
            for table in CaptureTable.instances
            if table.title == "実行時間 TOP5"
        )

        self.assertEqual(slow_table.rows[0][0], "tests.test_slow")

    # Rich Live の生成と開始を確認する
    def test_start_live_starts_live_display(self):
        try:
            import rich.console
            import rich.live
        except ImportError:
            self.result._start_live()
            self.assertIsNone(self.result.live)
            return

        with (
            patch("rich.console.Console") as console_class,
            patch("rich.live.Live") as live_class,
        ):
            self.result._start_live()

        console_class.assert_called_once_with(file=self.stream)
        live_class.assert_called_once()
        live_class.return_value.start.assert_called_once()
        self.assertTrue(live_class.call_args.kwargs["redirect_stdout"])
        self.assertTrue(live_class.call_args.kwargs["redirect_stderr"])
        self.assertIs(self.result.live, live_class.return_value)

    # テスト終了時に Live を止めて終了後レポートを出す
    def test_stop_test_run_stops_live_before_printing_report(self):
        live = MagicMock()
        self.result.live = live

        with patch.object(self.result, "_print_report") as print_report:
            self.result.stopTestRun()

        live.stop.assert_called_once()
        print_report.assert_called_once()
        self.assertIsNone(self.result.live)

    # Live 表示に現在のテスト・残数・時間を含める
    def test_progress_display_shows_current_test_and_eta(self):
        try:
            from rich.console import Console
        except ImportError:
            self.skipTest("Rich がインストールされていない")

        self.result.total_count = 3
        self.result.started_at = time.perf_counter() - 4
        self.result.completed = 1
        self.result.current_test = "dashboard.tests.test_api.ApiTests.test_one"
        self.result.durations = [("dashboard.tests.test_api.ApiTests.test_zero", 2.0)]
        self.result.progress_counts = {
            "success": 1,
            "failed": 0,
            "skipped": 0,
        }

        Console(file=self.stream, width=120).print(
            RichProgressDisplay(self.result)
        )
        output = self.stream.getvalue()

        self.assertIn("1/3 テスト完了", output)
        self.assertIn("残り 2", output)
        self.assertIn(self.result.current_test, output)
        self.assertIn("ETA: 4.0秒", output)

    # 未完了テストが残る場合に中断状態を表示する
    def test_report_shows_incomplete_status_when_tests_remain(self):
        self.result.testsRun = 1
        self.result.completed = 1
        self.result.started_at = time.perf_counter()
        self.result.durations = [("tests.test_one", 0.1)]

        self.result._render_report(CaptureConsole, CaptureTable)

        console = CaptureConsole.instances[-1]

        self.assertEqual(
            console.output[2],
            "[bold yellow]中断・途中終了[/bold yellow]",
        )


# Rich のフォールバック条件を検証する
class RichDiscoverRunnerTests(unittest.TestCase):

    # Rich 表示が無効化されている場合に標準表示へ戻す
    @patch.dict(
        "os.environ",
        {"OBSERLEAF_RICH_TEST_RUNNER": "0"},
    )
    def test_disabled_by_environment(self):
        from dashboard.testing.runner import RichDiscoverRunner

        runner = RichDiscoverRunner()

        self.assertFalse(runner._can_use_rich())

    # CI 環境では標準表示へ戻す
    @patch.dict(
        "os.environ",
        {
            "CI": "1",
            "OBSERLEAF_RICH_TEST_RUNNER": "1",
        },
    )
    def test_disabled_in_ci(self):
        from dashboard.testing.runner import RichDiscoverRunner

        runner = RichDiscoverRunner()

        self.assertFalse(runner._can_use_rich())

    # 並列実行では標準表示へ戻す
    def test_disabled_for_parallel_execution(self):
        from dashboard.testing.runner import RichDiscoverRunner

        runner = RichDiscoverRunner(parallel=2)

        self.assertFalse(runner._can_use_rich())

    # 非対話端末では標準表示へ戻す
    @patch.dict(
        "os.environ",
        {"OBSERLEAF_RICH_TEST_RUNNER": "1"},
        clear=True,
    )
    def test_disabled_for_non_interactive_terminal(self):
        from dashboard.testing.runner import RichDiscoverRunner

        stdout = MagicMock()
        stdout.isatty.return_value = False
        stderr = MagicMock()
        stderr.isatty.return_value = True

        with (
            patch("dashboard.testing.runner.sys.stdout", stdout),
            patch("dashboard.testing.runner.sys.stderr", stderr),
        ):
            runner = RichDiscoverRunner()

            self.assertFalse(runner._can_use_rich())

    # Rich を import できない場合は標準表示へ戻す
    @patch.dict(
        "os.environ",
        {"OBSERLEAF_RICH_TEST_RUNNER": "1"},
        clear=True,
    )
    def test_disabled_when_rich_is_missing(self):
        import builtins

        from dashboard.testing.runner import RichDiscoverRunner

        original_import = builtins.__import__

        def import_without_rich(name, *args, **kwargs):
            if name == "rich":
                raise ImportError("Rich はテスト内で無効化している")
            return original_import(name, *args, **kwargs)

        stdout = MagicMock()
        stdout.isatty.return_value = True
        stderr = MagicMock()
        stderr.isatty.return_value = True

        with (
            patch("dashboard.testing.runner.sys.stdout", stdout),
            patch("dashboard.testing.runner.sys.stderr", stderr),
            patch("builtins.__import__", side_effect=import_without_rich),
        ):
            runner = RichDiscoverRunner()

            self.assertFalse(runner._can_use_rich())

    # Rich ランナーで混在スイートの件数と終了判定を確認する
    def test_run_suite_reports_mixed_results(self):
        from dashboard.testing.runner import RichDiscoverRunner

        # MixedSuite；統合確認用の成功・失敗・スキップテスト
        class MixedSuite(unittest.TestCase):
            # 成功するテスト
            def test_success(self):
                pass

            # 失敗するテスト
            def test_failure(self):
                self.fail("統合確認用の失敗")

            # スキップするテスト
            @unittest.skip("統合確認用のスキップ")
            def test_skipped(self):
                pass

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(MixedSuite)
        runner = RichDiscoverRunner(verbosity=0)
        output = io.StringIO()

        with(
            patch.object(
                runner,
                "get_test_runner_kwargs",
                return_value={"stream": output, "verbosity": 0},
            ),
            patch.object(runner, "_can_use_rich", return_value=True),
            patch.object(RichTestResult, "_start_live"),
            patch.object(RichTestResult, "_print_report"),
        ):
            result = runner.run_suite(suite)

        self.assertEqual(result.testsRun, 3)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.completed, 3)
        self.assertEqual(result.progress_counts["success"], 1)
        self.assertEqual(result.progress_counts["failed"], 1)
        self.assertEqual(result.progress_counts["skipped"], 1)
        self.assertFalse(result.wasSuccessful())

        output_text = output.getvalue()
        self.assertNotIn("Ran 3 tests", output_text)
        self.assertNotIn("FAILED", output_text)
        self.assertIn("統合確認用の失敗", output_text)

    # Rich ランナーが成功時の標準サマリーを出さないことを確認する
    def test_run_suite_omits_success_summary(self):
        from dashboard.testing.runner import RichDiscoverRunner

        # SuccessSuite：標準サマリー抑制確認用テスト
        class SuccessSuite(unittest.TestCase):
            # 成功するテスト
            def test_success(self):
                pass

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(SuccessSuite)
        runner = RichDiscoverRunner(verbosity=0)
        output = io.StringIO()

        with (
            patch.object(
                runner,
                "get_test_runner_kwargs",
                return_value={"stream": output, "verbosity": 0},
            ),
            patch.object(runner, "_can_use_rich", return_value=True),
            patch.object(RichTestResult, "_start_live"),
            patch.object(RichTestResult, "_print_report"),
        ):
            result = runner.run_suite(suite)

        self.assertEqual(result.testsRun, 1)
        self.assertTrue(result.wasSuccessful())

        output_text = output.getvalue()
        self.assertNotIn("Ran 1 test", output_text)
        self.assertNotIn("OK", output_text)

    # 標準ランナーでも失敗を失敗結果として返す
    def test_fallback_runner_preserves_failure_result(self):
        from contextlib import redirect_stderr

        from dashboard.testing.runner import RichDiscoverRunner

        # StandardFallbackSuite：標準ランナーの判定確認用テスト
        class StandardFallbackSuite(unittest.TestCase):
            # 成功するテスト
            def test_success(self):
                pass

            # 失敗するテスト
            def test_failure(self):
                self.fail("標準ランナーの判定確認用")

            # スキップするテスト
            @unittest.skip("標準ランナーの判定確認用")
            def test_skipped(self):
                pass

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(
            StandardFallbackSuite
        )
        runner = RichDiscoverRunner(verbosity=0)
        output = io.StringIO()

        with (
            redirect_stderr(output),
            patch.object(runner, "_can_use_rich", return_value=False),
        ):
            result = runner.run_suite(suite)

        self.assertIsInstance(result, unittest.TextTestResult)
        self.assertNotIsInstance(result, RichTestResult)
        self.assertEqual(result.testsRun, 3)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertFalse(result.wasSuccessful())

        output_text = output.getvalue()
        self.assertIn("Ran 3 tests", output_text)
        self.assertIn("FAILED", output_text)