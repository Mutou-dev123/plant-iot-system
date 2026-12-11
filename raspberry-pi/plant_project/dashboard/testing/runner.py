# Rich を利用する条件を判定し、Django のテスト実行を拡張する

import os
import sys
from functools import partial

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
        runner = self.test_runner(**runner_kwargs)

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