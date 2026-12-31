"""Build a native, single-file executable on the target OS."""

from PyInstaller.__main__ import run

assets = [
    "index.html",
    "quality-panel.html",
    "flclash_ui.html",
    "console.js",
    "quality.js",
]
run(
    [
        "--onefile",
        "--noconfirm",
        "--name",
        "ProxyScope",
        *["--add-data=" + f + ":." for f in assets],
        "scope.py",
    ]
)
