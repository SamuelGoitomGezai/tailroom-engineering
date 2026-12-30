"""Fetch only the published, hash-pinned model. No training data needed."""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

target = Path("src/basket.bin")
with urlopen(
    "https://samuelgoitomgezai.github.io/tailroom-engineering/src/basket.bin", timeout=45
) as r:
    raw = r.read(1052673)
if (
    sha256(raw).hexdigest()
    != "9838d2da7c126b45e1c1f93f283bdd958eef9238db710fee07c48b96a18a2548"
):
    raise ValueError("Unexpected model digest")
if target.exists() and target.read_bytes() != raw:
    raise FileExistsError("Move the different local model before fetching")
target.parent.mkdir(exist_ok=True)
target.write_bytes(raw)
print("Verified EASE, 1024 items")
