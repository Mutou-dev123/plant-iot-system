import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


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

BACKUP_RESULT_DIR = Path("/var/lib/obserleaf/backup-results")
BACKUP_RESULT_FILES = {
    "backup": "backup.json",
    "unmount": "unmount.json",
}


@dataclass(frozen=True)
class BackOperationResult:
    label: str
    finished_at: datetime | None = None


# サービスが記憶した前回の結果と終了時刻を読み込む。
def get_operation_result(operation):
    path = BACKUP_RESULT_DIR / BACKUP_RESULT_FILES[operation]
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        finished_at = datetime.fromisoformat(result["finished_at"])
        service_result = result["service_result"]
        if finished_at.utcoffset() is None:
            raise ValueError("終了時刻にタイムゾーンがありません。")
        if not isinstance(service_result, str) or service_result in ("", "unknown"):
            raise ValueError("サービスの終了結果を確認できていません。")
    except FileNotFoundError:
        return BackOperationResult("実行履歴なし")
    except (OSError, KeyError, TypeError, ValueError):
        return BackOperationResult("結果を取得できません")

    if service_result == "success":
        label = "成功"
    elif (
        operation == "unmount"
        and service_result == "exit-code"
        and result.get("exit_code") == "exited"
        and result.get("exit_status") == "75"
    ):
        label = "バックアップ処理中のため取り外せませんでした"
    else:
        label = "失敗"

    return BackOperationResult(label, finished_at)


USB_DEVICES = Path("/sys/bus/usb/devices")
BLOCK_DEVICES = Path("/sys/class/block")
USB_PORT_LAYOUT = (
    ("1f00200000.usb", 1),
    ("1f00200000.usb", 2),
    ("1f00300000.usb", 1),
    ("1f00300000.usb", 2),
)


# 同じ差込口の USB 2.0 と USB 3.0 をまとめて状態を取得する。
def get_usb_port_statuses():
    connected = {}
    for hub in USB_DEVICES.glob("usb[0-9]*"):
        controller = hub.resolve().parents[1].name
        bus_number = hub.name.removeprefix("usb")
        for port_number in (1, 2):
            device = USB_DEVICES / f"{bus_number}-{port_number}"
            if device.exists():
                key = (controller, port_number)
                connected.setdefault(key, []).append(device.resolve())

    mounted_devices = []
    if connected:
        result = subprocess.run(
            ["/usr/bin/lsblk", "--json", "--list", "--output", "KNAME,MOUNTPOINTS"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        for block in json.loads(result.stdout)["blockdevices"]:
            if any(path and path.startswith("/") for path in block["mountpoints"]):
                mounted_devices.append(
                    (BLOCK_DEVICES / block["kname"]).resolve(strict=True)
                )

    statuses = []
    for port in USB_PORT_LAYOUT:
        devices = connected.get(port, [])
        if any(
            path.is_relative_to(device)
            for device in devices
            for path in mounted_devices
        ):
            statuses.append("マウント済み")
        elif devices:
            statuses.append("接続済")
        else:
            statuses.append("未接続")

    return statuses