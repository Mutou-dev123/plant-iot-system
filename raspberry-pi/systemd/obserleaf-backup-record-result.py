#!/usr/bin/python3 -I
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


RESULT_DIR = Path("/var/lib/obserleaf/backup-results")
RESULT_FILES = {
    "backup": "backup.json",
    "unmount": "unmount.json",
}


# サービスの終了情報を保存し、書き込みが済んだファイルを公開する。
def record_result(operation):
    destination = RESULT_DIR / RESULT_FILES[operation]
    result = {
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "service_result": os.environ.get("SERVICE_RESULT", "unknown"),
        "exit_code": os.environ.get("EXIT_CODE"),
        "exit_status": os.environ.get("EXIT_STATUS"),
    }

    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=RESULT_DIR, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(result, temporary)
            temporary.write("\n")
            os.fchmod(temporary.fileno(), 0o644)

        temporary_path.replace(destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=RESULT_FILES)
    record_result(parser.parse_args().operation)
