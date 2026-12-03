"""Generate C++ GPIO and field definitions from the repository contracts."""
import argparse
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parents[2]
pins = json.loads((root / "hardware/pinmap.yaml").read_text())
fields = re.findall(
    r"^\| (\d+) \| `(\w+)` \| `(u?int\d+)`",
    (root / "README.md").read_text(),
    re.M,
)
assert fields[-1] == ("36", "crc32", "uint32")
outputs = {
    "pins.h": "#pragma once\n\nnamespace pins {\n"
    + "".join(f"constexpr int {name} = {gpio};\n" for name, gpio in pins.items())
    + "}\n",
    "fields.inc": "".join(
        f"FIELD({kind}_t, {name}, {offset})\n" for offset, name, kind in fields[:-1]
    ),
}
parser = argparse.ArgumentParser()
parser.add_argument("--check", action="store_true")
options = parser.parse_args()
for name, contents in outputs.items():
    path = Path(__file__).with_name(name)
    if options.check:
        if path.read_text() != contents:
            raise SystemExit(f"{name} is stale")
    else:
        path.write_text(contents)
