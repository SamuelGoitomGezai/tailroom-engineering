"""Build one offline interactive report from validated local records."""

import json
import sys
from pathlib import Path

from serving.network_report import ARCHIVE, read

if __name__ == "__main__":
    runs = read(sys.argv[1] if len(sys.argv) > 1 else ARCHIVE)
    template = Path(__file__).with_name("network_view.html").read_text()
    payload = json.dumps(runs, separators=(",", ":"), allow_nan=False).replace(
        "<", r"\u003c"
    )
    print(template.replace("__RECORDS__", payload))
