# テスト対象：バックアップと USB 取り外しの排他制御
# 確認すること
# - バックアップ中は取り外し処理がロック競合で終了する。

import importlib.util
import os
import runpy
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase

HAS_FCNTL = importlib.util.find_spec("fcntl") is not None

@unittest.skipUnless(
    HAS_FCNTL,
    "fcntl を使うバックアップロックテストは fcntl 対応環境でのみじっこうする",
)
class BackupLockTests(SimpleTestCase):

    def test_unmount_does_not_run_during_backup(self):
        from fcntl import LOCK_EX, LOCK_NB, flock

        from dashboard.management.commands import backup_data
        
        raspberry_pi_dir = Path(__file__).resolve().parents[3]
        unmount_script = raspberry_pi_dir / "systemd" / "obserleaf-backup-unmount.py"
        unmount_main = runpy.run_path(str(unmount_script))["main"]
        unmount_globals = unmount_main.__globals__
        self.assertEqual(
            unmount_globals["BACKUP_LOCK_PATH"],
            backup_data.BACKUP_LOCK_PATH,
        )

        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            lock_path = root / "backup.lock"
            lock_path.touch()
            database_path = root / "sensor_data.db"
            database_path.touch()
            command_settings = SimpleNamespace(
                BASE_DIR=root,
                DATABASES={
                    "default": {
                        "ENGINE": "django.db.backends.sqlite3",
                        "NAME": database_path,
                    }
                },
            )

            # バックアップコマンドがロックを保持している間に取り外しを呼ぶ。
            def check_unmount(*_args):
                with redirect_stderr(StringIO()), patch("subprocess.run") as run:
                    self.assertEqual(unmount_main(), 75)

                run.assert_not_called()
                return "backup-20261214T000000000000Z"

            with (
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(root)}),
                patch.dict(unmount_globals, {"BACKUP_LOCK_PATH": lock_path}),
                patch.object(backup_data, "BACKUP_LOCK_PATH", lock_path),
                patch.object(backup_data, "settings", command_settings),
                patch.object(
                    backup_data.Command,
                    "write_generation",
                    side_effect=check_unmount,
                ) as write_generation,
            ):
                call_command("backup_data", stdout=StringIO())

            write_generation.assert_called_once()

            # コマンド終了後は、同じファイルを再びロックできる。
            with lock_path.open("rb") as lock_file:
                flock(lock_file, LOCK_EX | LOCK_NB)