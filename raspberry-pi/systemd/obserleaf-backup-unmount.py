#!/usr/bin/python3 -I
import json
import os
import subprocess
import sys
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path


BACKUP_LOCK_PATH = Path("/run/lock/obserleaf/backup.lock")
LOCK_BUSY = 75


def main():
    try:
        with BACKUP_LOCK_PATH.open("rb") as lock_file:
            try:
                flock(lock_file, LOCK_EX | LOCK_NB)
            except BlockingIOError:
                print("別のバックアップ操作を実行中です。", file=sys.stderr)
                return LOCK_BUSY

            expected_uuid = os.environ.get("OBSERLEAF_BACKUP_USB_UUID", "").strip()
            mountpoint = os.environ.get("OBSERLEAF_BACKUP_USB_MOUNT", "").strip()
            if not expected_uuid or not os.path.isabs(mountpoint) or mountpoint == "/":
                raise ValueError("USB の UUID とマウント先の絶対パスを設定してください。")
            if os.path.realpath(mountpoint, strict=True) != mountpoint:
                raise ValueError("USB の実際のマウント先を設定してください。")

            # ロック取得後に、設定したマウント先と UUID を照合する。
            result = subprocess.run(
                [
                    "/usr/bin/findmnt", "--json", "--list",
                    "--output", "TARGET,UUID", "--mountpoint", mountpoint,
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
            mounts = json.loads(result.stdout)["filesystems"]
            if len(mounts) != 1:
                raise ValueError("マウント先を一つに特定できませんでした。")

            mount = mounts[0]
            mounted_uuid = mount["uuid"]
            if (
                mount["target"] != mountpoint
                or not isinstance(mounted_uuid, str)
                or mounted_uuid.casefold() != expected_uuid.casefold()
            ):
                raise ValueError("設定した USB が指定の場所にマウントされていません。")

            subprocess.run(
                [
                    "/usr/bin/umount", "--internal-only", "--no-canonicalize",
                    "--", mountpoint,
                ],
                check=True,
                timeout=30,
                pass_fds=(lock_file.fileno(),),
            )
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
        print(f"USB をアンマウントできませんでした: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())