# Rich を利用する条件を判定し、Django のテスト実行を拡張する

import os
import sys
import unittest
import warnings
from functools import partial
from unittest.signals import registerResult

from django.test.runner import DiscoverRunner

from dashboard.testing.result import RichTestResult


# RichDiscoverRunner：対応端末で終了後レポートを有効にする
class RichDiscoverRunner(DiscoverRunner):

    # Rich を使えない環境では Django 標準ランナーに委譲する
    def run_suite(self, suite, **kwargs):
        if not self._can_use_rich():
            return super().run_suite(suite, **kwargs)

        runner_kwargs = self.get_test_runner_kwargs()
        runner_kwargs["resultclass"] = partial(
            RichTestResult,
            total_count=suite.countTestCases(),
        )
        runner = RichTestRunner(**runner_kwargs)

        try:
            return runner.run(suite)
        finally:
            if self._shuffler is not None:
                self.log(f"Used shuffle seed: {self._shuffler.seed_display}")

    # Rich を使う実行環境か判定する
    def _can_use_rich(self):
        enabled = os.environ.get(
            "OBSERLEAF_RICH_TEST_RUNNER",
            "1",
        ).strip().lower()
        if enabled in {"0", "false", "no", "off"}:
            return False
        if self.parallel > 1 or self.debug_sql or self.pdb:
            return False
        if os.environ.get("CI"):
            return False
        if not sys.stdout.isatty() or not sys.stderr.isatty():
            return False

        try:
            import rich
        except ImportError:
            return False

        return True


# RichTestRunner：標準の末尾サマリーを省いてテストを実行する
class RichTestRunner(unittest.TextTestRunner):
    # RichTestResult の集計を保ちながらテストを実行する
    def run(self, test):
        result = self._makeResult()
        registerResult(result)
        result.failfast = self.failfast
        result.buffer = self.buffer
        result.tb_locals = self.tb_locals

        with warnings.catch_warnings():
            if self.warnings:
                warnings.simplefilter(self.warnings)

            start_test_run = getattr(result, "startTestRun", None)
            if start_test_run is not None:
                start_test_run()

            try:
                test(result)
            finally:
                stop_test_run = getattr(result, "stopTestRun", None)
                if stop_test_run is not None:
                    stop_test_run()

        result.printErrors()
        if self.durations is not None:
            self._printDurations(result)

        return result