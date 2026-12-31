#!/usr/bin/env bash
# Install the latest stable, native release for this user. Optional Linux timer.
set -euo pipefail
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) asset=ProxyScope-Linux-X64 ;;
  Linux-aarch64|Linux-arm64) asset=ProxyScope-Linux-ARM64 ;;
  Darwin-x86_64) asset=ProxyScope-macOS-X64 ;;
  Darwin-arm64) asset=ProxyScope-macOS-ARM64 ;;
  *) echo "No matching build. Use the source distribution." >&2; exit 1 ;;
esac
dir="$HOME/.local/bin"
mkdir -p "$dir"
tmp=$(mktemp -d "$dir/.proxyscope.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
base=https://github.com/null-object-0000/ProxyScope/releases/latest/download
curl -fsSL "$base/SHA256SUMS" -o "$tmp/sums"
awk -v file="$asset" '$2==file {print}' "$tmp/sums" > "$tmp/check"
test "$(wc -l < "$tmp/check")" -eq 1
curl -fsSL "$base/$asset" -o "$tmp/$asset"
(cd "$tmp" && shasum -a 256 -c check)
chmod 755 "$tmp/$asset"
"$tmp/$asset" --help >/dev/null
if ! cmp -s "$tmp/$asset" "$dir/ProxyScope"; then
  mv -f "$tmp/$asset" "$dir/ProxyScope"
  echo "Installed $dir/ProxyScope. Restart the app to use it."
fi
if [[ ! -e "$dir/proxyscope" && ! -L "$dir/proxyscope" ]]; then ln -s ProxyScope "$dir/proxyscope"; fi
echo "Run $dir/proxyscope to open the dashboard."
if [[ ${1:-} == --auto-update && "$asset" == *Linux* ]]; then
  units="$HOME/.config/systemd/user"
  mkdir -p "$units"
  install -m 755 "$0" "$dir/proxyscope-update"
  printf '%s\n' '[Service]' 'Type=oneshot' 'ExecStart=%h/.local/bin/proxyscope-update' >"$units/proxyscope-update.service"
  printf '%s\n' '[Timer]' 'OnCalendar=weekly' 'Persistent=true' '[Install]' 'WantedBy=timers.target' >"$units/proxyscope-update.timer"
  systemctl --user daemon-reload
  systemctl --user enable --now proxyscope-update.timer
fi
