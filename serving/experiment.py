"""Run three closed-loop trials. Never attach to an existing service."""

import json
import os
from pathlib import Path
from subprocess import Popen, run
import sys
from tempfile import TemporaryDirectory
from time import sleep
from urllib.request import urlopen


def trial(output):
    env = dict(
        os.environ,
        QUEUE_CAPACITY="8",
        BATCH_SIZE="4",
        BATCH_WAIT_MS="2",
        TIMEOUT_MS="500",
    )
    proc = Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "serving.api:app",
            "--host",
            "127.0.0.1",
            "--port",
            "18741",
            "--no-access-log",
        ],
        env=env,
    )
    try:
        for _ in range(80):
            sleep(0.1)
            if proc.poll() is not None:
                raise RuntimeError("Could not start service")
            try:
                with urlopen("http://127.0.0.1:18741/ready", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                continue
        else:
            raise RuntimeError("Readiness timeout")
        sleep(0.4)
        if proc.poll() is not None:
            raise RuntimeError("Port already in use")
        run([sys.executable, "serving/load.py", str(output)], check=True)
        return json.loads(output.read_text())
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        reports = [trial(Path(temp) / f"{i}.json") for i in range(3)]
    Path(sys.argv[1] if len(sys.argv) > 1 else "local-service.json").write_text(
        json.dumps(reports, indent=2) + "\n"
    )
