#==========================================
# データベース・設定バックアップコマンド
# ==========================================

# 手動用実行コマンド（setup-guide で定義した関数を使用）
# obserleaf_backup
# obserleaf_backup --to /media/pi/USB --keep 10

import os
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


GENERATION_NAME = re.compile(r"backup-[0-9]{8}T[0-9]{12}Z")
BACKUP_LOCK_PATH = Path("/run/lock/obserleaf/backup.lock")


# ファイルやディレクトリを読み取り専用で開き、
# 処理後にファイル記述子を閉じる。
@contextmanager
def closing_fd(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        yield fd
    finally:
        os.close(fd)


# ファイルの内容やディレクトリの変更を保存先に反映する。
def sync_path(path):
    with closing_fd(path) as fd:
        os.fsync(fd)


# 開いている保存先が、指定した UUID の USB のマウント先か確認する。
def verify_usb(destination, directory_fd):
    expected_uuid = os.environ.get("OBSERLEAF_BACKUP_USB_UUID")
    if not expected_uuid:
        raise CommandError("OBSERLEAF_BACKUP_USB_UUID を設定してください。")

    # 保存先そのものが、指定した UUID のファイルシステムのマウント先か確認する。
    result = subprocess.run(
        [
            "/usr/bin/findmnt", "--noheadings", "--output", "UUID",
            "--mountpoint", str(destination),
        ],
        capture_output=True,
        text=True,
        timeout=5,
    )

    # マウント状態の確認前に開いたディレクトリと、現在の保存先が同じか照合する。
    if (
        result.returncode != 0
        or result.stdout.strip().casefold() != expected_uuid.casefold()
        or not os.path.samestat(os.stat(destination), os.fstat(directory_fd))
    ):
        raise CommandError(f"指定の USB がマウントされていません: {destination}")


# 稼働中の SQLite データベースをコピーし、コピー先の整合性を確認する。
def copy_database(source, destination):
    deadline = monotonic() + 120

    # SQLite の進捗通知ごとに制限時間を確認し、
    # 超過したらコピーを中止する。
    def check_deadline(status, remaining, total):
        if monotonic() >= deadline:
            raise CommandError("データベースのコピーがタイムアウトしました。")

    # 稼働中の DB を読み取り専用で開き、SQLite のバックアップ機能でコピーする。
    with (
        closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as source_db,
        closing(sqlite3.connect(destination)) as backup_db,
    ):
        source_db.backup(backup_db, pages=256, progress=check_deadline)

        # コピー先の DB は、整合性チェックに通ったものだけを保存する。
        if backup_db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise CommandError("バックアップしたデータベースの整合性チェックに失敗しました。")


class Command(BaseCommand):
    help = "データベースと Django の運用設定をバックアップします。"

    # 保存先と保持世代数をコマンドの引数に追加する。
    def add_arguments(self, parser):
        parser.add_argument("--to", type=Path, help="USBのマウント先")
        parser.add_argument("--keep", type=int, default=10, help="保持する世代数")

    # 保存先を確認し、排他ロックを取得してバックアップと世代整理を実行する。
    def handle(self, *args, **options):
        keep = options["keep"]
        if keep < 1:
            raise CommandError("--keep には 1 以上を指定してください。")

        credentials_dir = os.environ.get("CREDENTIALS_DIRECTORY")
        if not credentials_dir:
            raise CommandError("systemd の LoadCredential= で django.env を渡してください。")
        env_file = Path(credentials_dir) / "django.env"

        database = settings.DATABASES["default"]
        if database["ENGINE"] != "django.db.backends.sqlite3":
            raise CommandError("SQLite のデータベースを指定してください。")

        try:
            source = Path(database["NAME"]).resolve(strict=True)

            # 保存先にかかわらず、バックアップと世代管理を一度につき一つだけ実行する。
            with closing_fd(BACKUP_LOCK_PATH) as lock_fd:
                try:
                    flock(lock_fd, LOCK_EX | LOCK_NB)
                except BlockingIOError as error:
                    raise CommandError("別のバックアップ操作を実行中です。") from error

                # 保存先を省略した場合だけ、プロジェクト内に保存用フォルダを作る。
                destination = options["to"]
                if destination is None:
                    destination = settings.BASE_DIR / "backups"
                    destination.mkdir(mode=0o700, exist_ok=True)
                elif not destination.is_dir():
                    raise CommandError(f"USB のマウント先がありません： {destination}")

                destination = destination.resolve(strict=True)
                with closing_fd(destination) as directory_fd:
                    if options["to"] is not None:
                        verify_usb(destination, directory_fd)

                    # 処理中は検証済みのディレクトリを開いたままにする。
                    root = Path(f"/proc/self/fd/{directory_fd}")
                    name = self.write_generation(root, source, env_file)

                    # 新しい世代を保存できてから、保持件数を超えた世代を削除する。
                    try:
                        self.prune_generations(root, name, keep)
                    except OSError as error:
                        raise CommandError(
                            f"{destination / name} に保存しましたが、世代整理に失敗しました: {error}"
                        ) from error
        except (OSError, sqlite3.Error, subprocess.SubprocessError) as error:
            raise CommandError(f"バックアップに失敗しました: {error}") from error

        self.stdout.write(self.style.SUCCESS(f"バックアップを保存しました: {destination / name}"))

    # DB と設定を一時フォルダに保存し、書き込み完了後に世代名を確定する。
    def write_generation(self, root, source, env_file):
        # コピー途中のファイルを完成済みの世代と区別するため、一時フォルダを使う。
        with TemporaryDirectory(prefix=".backup-", dir=root) as work:
            staging = Path(work) / "snapshot"
            staging.mkdir(mode=0o700)

            # 設定には秘密鍵が含まれているため、実行ユーザだけがアクセスできるか確認する。
            if staging.stat().st_mode & 0o077:
                raise CommandError("保存先をバックアップ実行ユーザだけが読めるようにしてください。")

            database = staging / "sensor_data.db"
            config = staging / "django.env"
            copy_database(source, database)
            with env_file.open("rb") as source_file:
                fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as target_file:
                    shutil.copyfileobj(source_file, target_file)

            # DB と設定の書き込みを反映してから、フォルダ名を変更して世代を確定する。
            sync_path(database)
            sync_path(config)
            sync_path(staging)

            name = datetime.now(timezone.utc).strftime("backup-%Y%m%dT%H%M%S%fZ")
            if (root / name).exists():
                raise CommandError(f"同名のバックアップがすでにあります: {name}")
            staging.rename(root / name)
            sync_path(root)
        return name

    # 今回の世代を残し、保持件数を超えた古い世代を削除する。
    def prune_generations(self, root, current, keep):
        # 世代名に一致し、DB と設定がそろっているフォルダだけを整理する。
        older = sorted(
            (
                path for path in root.iterdir()
                if path.name != current
                and GENERATION_NAME.fullmatch(path.name)
                and not path.is_symlink()
                and path.is_dir()
                and (path / "sensor_data.db").is_file()
                and (path / "django.env").is_file()
            ),
            reverse=True,
        )

        # 今回の世代を含めて keep 件を残す。
        for path in older[keep - 1:]:
            shutil.rmtree(path)