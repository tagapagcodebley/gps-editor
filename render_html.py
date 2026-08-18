"""
Injects editor_data.json / meta.json (built by build_data.py) into
route_editor_shell.html to produce route_editor.html -- the file you
actually open in a browser.

Run build_data.py first.
"""
import json, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))

data_path = os.path.join(BASE, "editor_data.json")
meta_path = os.path.join(BASE, "meta.json")
if not (os.path.exists(data_path) and os.path.exists(meta_path)):
    print("editor_data.json / meta.json not found -- run build_data.py first.")
    sys.exit(1)

data = open(data_path, encoding="utf-8").read()
meta = open(meta_path, encoding="utf-8").read()

shell = open(os.path.join(BASE, "route_editor_shell.html"), encoding="utf-8").read()
shell = shell.replace("__DATA_PLACEHOLDER__", data)
shell = shell.replace("__META_PLACEHOLDER__", meta)

out_path = os.path.join(BASE, "route_editor.html")
open(out_path, "w", encoding="utf-8").write(shell)
print("wrote route_editor.html", len(shell), "bytes")
