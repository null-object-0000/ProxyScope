"""Discover local Clash-compatible controllers without changing client settings."""

import os
import sys
from pathlib import Path


def config_files(home, platform):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    if platform == "win32":
        data = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
    elif platform == "darwin":
        data = home / "Library/Application Support"
    for root in dict.fromkeys((data, config)):
        if not platform.startswith("linux"):
            yield "FlClash", root / "com.follow.clash/config.yaml"
        for folder in (
            "io.github.clash-verge-rev.clash-verge-rev",
            "com.github.zzzgydi.clash-verge",
        ):
            for file in ("clash-verge.yaml", "config.yaml"):
                yield "Clash Verge", root / folder / file
        for folder in ("mihomo-party", "clash-party"):
            yield "Clash Party", root / folder / "work/config.yaml"
    for folder, name in (("mihomo", "Mihomo"), ("clash", "Clash")):
        yield name, config / folder / "config.yaml"


def candidates(app, home, platform):
    if platform.startswith("linux") and (app / "shared_preferences.json").is_file():
        yield "flclash"
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml:
        for name, path in config_files(home, platform):
            try:
                if not path.is_file() or path.stat().st_size > 16 * 1024**2:
                    continue
                config = yaml.load(
                    path.read_bytes(),
                    Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader),
                )
                if not isinstance(config, dict) or not isinstance(
                    config.get("external-controller"), str
                ):
                    continue
                source = dict(
                    name=name,
                    controller=config["external-controller"],
                    _token=str(config.get("secret") or ""),
                )
                proxy = config.get("mixed-port") or config.get("port")
                if type(proxy) == int and 0 < proxy <= 65535:
                    source["proxy_port"] = proxy
                yield source
            except (OSError, ValueError, yaml.YAMLError, RecursionError):
                continue
    # Never send credentials to guessed ports.
    for port in (9090, 9097):
        yield dict(name=f"Clash API {port}", controller=f"127.0.0.1:{port}")


def discover(app, settings, get):
    ports = set()
    names = set()
    found = []
    for source in candidates(app, Path.home(), sys.platform):
        try:
            port, token, _ = settings(source)
            if not 0 < port <= 65535 or port in ports:
                continue
            version = get(port, token, "/version", timeout=1)
            if not isinstance(version, dict) or not isinstance(
                version.get("version"), str
            ):
                continue
            snapshot = get(port, token, "/connections", timeout=1)
            if (
                not isinstance(snapshot, dict)
                or "connections" not in snapshot
                or not isinstance(snapshot["connections"], (list, type(None)))
            ):
                continue
        except Exception:
            # Missing credentials, stale configs and unrelated services are common.
            continue
        if source != "flclash":
            if source["name"] in names:
                source["name"] += f" ({port})"
            names.add(source["name"])
        ports.add(port)
        found.append(source)
        if source != "flclash" and not source.get("proxy_port"):
            try:
                config = get(port, token, "/configs", timeout=1)
                proxy = config.get("mixed-port") or config.get("port")
                if type(proxy) == int and 0 < proxy <= 65535:
                    source["proxy_port"] = proxy
            except Exception:
                pass
    return found
