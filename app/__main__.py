"""Start the backend and the screen together: python -m app"""

import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    # Being stopped from outside must also end both processes, so go through "finally" below.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    commands = [
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        [sys.executable, "-m", "streamlit", "run", "app/ui.py"],
    ]
    processes = [subprocess.Popen(command, cwd=ROOT) for command in commands]
    try:
        # If either one stops, for example because its port is taken, stop the other too.
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait()


if __name__ == "__main__":
    sys.exit(main())
