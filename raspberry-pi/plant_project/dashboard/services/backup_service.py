import json
import os
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class BackupUsbStatus:
    label: str
    free_bytes: int | None = None


# 設定済みの USB の接続状態と、マウント済みの場合は空き容量を取得する。
def get_usb_status():
    expected_uuid = os.environ.get("OBSERLEAF_BACKUP_USB_UUID", "").strip()
    mountpoint = os.environ.get("OBSERLEAF_BACKUP_USB_MOUNT", "").strip()
    if not expected_uuid or not mountpoint:
        return BackupUsbStatus("未設定")

    if not os.path.isabs(mountpoint):
        return BackupUsbStatus("状態を取得できません")

    expected_uuid = expected_uuid.casefold()

    try:
        devices = subprocess.run(
            ["/usr/bin/lsblk", "--list", "--noheadings", "--output", "UUID"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if devices.stderr.strip():
            return BackupUsbStatus("状態を取得できません")
        if expected_uuid not in devices.stdout.casefold().split():
            return BackupUsbStatus("未接続")

        result = subprocess.run(
            [
                "/usr/bin/findmnt",
                "--json", "--list", "--bytes", "--output", "UUID,AVAIL",
                "--mountpoint", mountpoint,
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )

        # findmnt は該当するマウントがない場合も終了コード 1 を返す。
        if result.returncode == 1 and not (result.stdout.strip() or result.stderr.strip()):
            return BackupUsbStatus("接続済み・未マウント")
        if result.returncode != 0 or result.stderr.strip():
            return BackupUsbStatus("状態を取得できません")

        mounts = json.loads(result.stdout)["filesystems"]
        if len(mounts) != 1:
            return BackupUsbStatus("接続済み・未マウント")

        mount = mounts[0]
        mounted_uuid = mount["uuid"]
        if not isinstance(mounted_uuid, str) or mounted_uuid.casefold() != expected_uuid:
            return BackupUsbStatus("接続済み・未マウント")

        return BackupUsbStatus("マウント済み", free_bytes=int(mount["avail"]))
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return BackupUsbStatus("状態を取得できません")