#!/bin/bash
# macOS only: runs the deadline watcher every 30 min (and at login).
# Any BB_* variable set in your shell is passed along.
# Uninstall: bash scripts/install-watcher.sh --uninstall
set -euo pipefail
LABEL=io.github.blackboard-mcp.watch
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
STATE="${BB_STATE_DIR:-$HOME/.blackboard-mcp}"
LOG="$STATE/watch.log"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$PLIST"
  echo "Watcher removed."
  exit 0
fi

ENV_XML=""
while IFS='=' read -r name value; do
  ENV_XML+="    <key>$name</key><string>$value</string>"$'\n'
done < <(env | grep '^BB_' || true)

mkdir -p "$HOME/Library/LaunchAgents" "$STATE"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$STATE/venv/bin/bb-watch</string></array>
  <key>EnvironmentVariables</key>
  <dict>
$ENV_XML  </dict>
  <key>StartInterval</key><integer>1800</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF

launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Watcher running. Log: $LOG"
