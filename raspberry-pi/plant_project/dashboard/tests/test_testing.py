# カスタムテスト結果の集計と表示内容を確認する。

import io
import sys
import time
import unittest

from dashboard.testing.result import RichTestResult


# CaptureTable：Rich の表形式出力をテスト用に記録する
class CaptureTable:
    instances = []

    # 表のタイトルと行を保持する
    def __init__(self, title):
        self.title = title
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

    # 出力内容を記録する
    def print(self, value):
        self.output.append(value)


# RichTestResultTests：結果収集と集計表示を検証する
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
        class ApiSampleCase(unittest.TestCase):
            def sample_success(self):
                pass

        class ServiceSampleCase(unittest.TestCase):
            def sample_failure(self):
                pass

        class UnknownSampleCase(unittest.TestCase):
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

        self.result.startTestRun()

        self.result.startTest(success_test)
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
        self.assertEqual(self.result.categories["API"]["成功"], 1)
        self.assertEqual(self.result.categories["サービス"]["失敗"], 1)
        self.assertEqual(
            self.result.categories["New Feature"]["スキップ"],
            1,
        )

    # スキップを除いた実行数を成功率の分母にする
    def test_report_uses_non_skipped_tests_as_success_rate_denominator(self):
        self.result.testsRun = 3
        self.result.failures.append((object(), "traceback"))
        self.result.skipped.append((object(), "理由"))
        self.result.started_at = time.perf_counter()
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