#!/usr/bin/env python3
"""Write specs/module-map.tsv from the `# Ports:` lines of the sources: module, upstream file, whether all of it.
`--check` only says whether the file is up to date; `--upstream <checkout of zenoh 1.10.2>` also checks that the files exist."""
import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
a = argparse.ArgumentParser(description=__doc__)
a.add_argument("--check", action="store_true")
a.add_argument("--upstream", type=pathlib.Path)
o = a.parse_args()
rows, bad = [], []
for top in ("source", "examples"):
    for f in sorted((ROOT / top).rglob("*.loup")):
        for m in re.finditer(r"^# Ports: (\S+)( \(partial\))?$", f.read_text(), re.M):
            rows.append((str(f.relative_to(ROOT)), m[1], "partial" if m[2] else "all"))
            if o.upstream and not (o.upstream / m[1]).is_file():
                bad.append("%s: upstream has no %s" % (rows[-1][0], m[1]))
text = "module\tupstream file (zenoh 1.10.2)\tported\n" + "".join("\t".join(r) + "\n" for r in rows)
out = ROOT / "specs/module-map.tsv"
if o.check:
    if not out.is_file() or out.read_text() != text:
        bad.append("specs/module-map.tsv is out of date: run tools/gen_module_map.py")
else:
    out.write_text(text)
print("\n".join(bad) or "%d lines, fine" % len(rows))
sys.exit(1 if bad else 0)
