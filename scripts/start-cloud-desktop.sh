#!/usr/bin/env bash
set -Eeuo pipefail

: "$GITHUB_WORKSPACE"
: "$RUNNER_TEMP"
: "$PROFILE_DIR"
: "$CLOUD_DESKTOP_PASSWORD"
: "$PROFILE_ENCRYPTION_KEY"

pass_len=$(printf '%s' "$CLOUD_DESKTOP_PASSWORD" | wc -c)
key_len=$(printf '%s' "$PROFILE_ENCRYPTION_KEY" | wc -c)
if [[ $pass_len -lt 16 || "$CLOUD_DESKTOP_PASSWORD" == *:* || "$CLOUD_DESKTOP_PASSWORD" == *$'\n'* ]]; then
  echo "CLOUD_DESKTOP_PASSWORD must be at least 16 characters and must not contain ':' or newlines."
  exit 1
fi
if [[ $key_len -lt 20 ]]; then
  echo "PROFILE_ENCRYPTION_KEY must be at least 20 characters."
  exit 1
fi

export DISPLAY=:99
export SCOUT_PROFILE_DIR="$PROFILE_DIR"
export SCOUT_DATA_DIR="$PROFILE_DIR/ScoutScrape"
export SCOUT_STOP_FILE="$RUNNER_TEMP/scout-desktop-stop"
mkdir -p "$PROFILE_DIR" "$SCOUT_DATA_DIR" "$RUNNER_TEMP/scout-panel"

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  xvfb xfce4 xfce4-goodies dbus-x11 x11vnc nginx apache2-utils \
  unzip curl jq wget ca-certificates xdg-utils fonts-liberation

if ! command -v google-chrome-stable >/dev/null 2>&1 && ! command -v google-chrome >/dev/null 2>&1; then
  wget -q https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -O "$RUNNER_TEMP/google-chrome.deb"
  sudo apt-get install -y "$RUNNER_TEMP/google-chrome.deb"
fi
CHROME_BIN="$(command -v google-chrome-stable || command -v google-chrome)"

python3 -m venv "$GITHUB_WORKSPACE/.venv-cloud"
"$GITHUB_WORKSPACE/.venv-cloud/bin/pip" install --upgrade pip
"$GITHUB_WORKSPACE/.venv-cloud/bin/pip" install -r "$GITHUB_WORKSPACE/requirements-cloud.txt"

NOVNC_DIR="$RUNNER_TEMP/noVNC"
mkdir -p "$NOVNC_DIR"
curl -fsSL "https://github.com/novnc/noVNC/archive/refs/tags/v1.7.0.tar.gz" -o "$RUNNER_TEMP/novnc.tar.gz"
tar -xzf "$RUNNER_TEMP/novnc.tar.gz" -C "$RUNNER_TEMP"
cp -a "$RUNNER_TEMP/noVNC-1.7.0/." "$NOVNC_DIR/"

Xvfb :99 -screen 0 1600x1000x24 -ac +extension GLX +render -noreset >"$RUNNER_TEMP/xvfb.log" 2>&1 &
echo $! > "$RUNNER_TEMP/xvfb.pid"
sleep 2
nohup dbus-launch --exit-with-session startxfce4 >"$RUNNER_TEMP/xfce.log" 2>&1 &
echo $! > "$RUNNER_TEMP/xfce.pid"
sleep 8

mkdir -p "$HOME/Desktop/ScoutScrape-Extension" "$HOME/Desktop/ScoutScrape-Notes"
cp -a "$GITHUB_WORKSPACE/browser-scraper/." "$HOME/Desktop/ScoutScrape-Extension/"
cat > "$HOME/Desktop/ScoutScrape-Notes/INSTALL-EXTENSION.txt" <<'EOF'
SCOUTSCRAPE EXTENSION - MANUAL INSTALL

1. Open Google Chrome in this remote desktop.
2. Visit chrome://extensions
3. Turn on Developer mode.
4. Click Load unpacked.
5. Select /home/runner/Desktop/ScoutScrape-Extension
6. Pin ScoutScrape from the Extensions menu.

The extension source folder is also available in the repository under browser-scraper/.
EOF
cat > "$HOME/Desktop/ScoutScrape-Notes/README-SESSION.txt" <<'EOF'
This is a temporary cloud desktop powered by a GitHub Actions runner.
Your Chrome profile is encrypted and uploaded when the session ends.
Use the dashboard Stop session button to end cleanly and save the profile.
Avoid entering highly sensitive information into websites on a temporary runner.
EOF

nohup "$CHROME_BIN" \
  --user-data-dir="$PROFILE_DIR" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --no-first-run --no-default-browser-check \
  --disable-dev-shm-usage --start-maximized \
  "chrome://newtab" >"$RUNNER_TEMP/chrome.log" 2>&1 &
echo $! > "$RUNNER_TEMP/chrome.pid"

for attempt in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:9222/json/version >/dev/null 2>&1; then break; fi
  sleep 1
done
if ! curl -fsS http://127.0.0.1:9222/json/version >/dev/null 2>&1; then
  echo "Chrome DevTools endpoint did not start. See chrome.log."
  exit 1
fi

nohup "$GITHUB_WORKSPACE/.venv-cloud/bin/python" "$GITHUB_WORKSPACE/scripts/agent.py" >"$RUNNER_TEMP/agent.log" 2>&1 &
echo $! > "$RUNNER_TEMP/agent.pid"

x11vnc -display :99 -localhost -nopw -forever -shared -rfbport 5900 -noxdamage -repeat >"$RUNNER_TEMP/x11vnc.log" 2>&1 &
echo $! > "$RUNNER_TEMP/x11vnc.pid"
nohup "$GITHUB_WORKSPACE/.venv-cloud/bin/websockify" \
  --web "$NOVNC_DIR" 127.0.0.1:6081 127.0.0.1:5900 >"$RUNNER_TEMP/websockify.log" 2>&1 &
echo $! > "$RUNNER_TEMP/websockify.pid"

cp "$GITHUB_WORKSPACE/index.html" "$RUNNER_TEMP/scout-panel/index.html"
cat > "$RUNNER_TEMP/nginx-scout.conf" <<EOF
server {
    listen 127.0.0.1:6080;
    server_name _;
    auth_basic "ScoutScrape Private Cloud Desktop";
    auth_basic_user_file /etc/nginx/scout-desktop.htpasswd;
    client_max_body_size 10m;

    location /api/ {
        proxy_pass http://127.0.0.1:8787/api/;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_read_timeout 120s;
    }
    location /files/ {
        proxy_pass http://127.0.0.1:8787/files/;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
    }
    location /websockify {
        proxy_pass http://127.0.0.1:6081/websockify;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
        proxy_buffering off;
    }
    location ^~ /novnc/ {
        proxy_pass http://127.0.0.1:6081/;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_read_timeout 3600s;
    }
    location / {
        proxy_pass http://127.0.0.1:8080/;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
    }
}
EOF
sudo install -m 600 /dev/null /etc/nginx/scout-desktop.htpasswd
printf 'scout:%s\n' "$(openssl passwd -apr1 "$CLOUD_DESKTOP_PASSWORD")" | sudo tee /etc/nginx/scout-desktop.htpasswd >/dev/null
sudo cp "$RUNNER_TEMP/nginx-scout.conf" /etc/nginx/sites-available/default
sudo nginx -t
sudo systemctl restart nginx

nohup python3 -m http.server 8080 --bind 127.0.0.1 --directory "$RUNNER_TEMP/scout-panel" >"$RUNNER_TEMP/panel.log" 2>&1 &
echo $! > "$RUNNER_TEMP/panel.pid"

curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb" -o "$RUNNER_TEMP/cloudflared.deb"
sudo dpkg -i "$RUNNER_TEMP/cloudflared.deb"
TUNNEL_URL=""
# Quick Tunnels can be temporarily rate-limited by Cloudflare (HTTP 429).
# Retry provisioning with increasing delays instead of failing on the first response.
for tunnel_attempt in 1 2 3 4; do
  : > "$RUNNER_TEMP/cloudflared.log"
  nohup cloudflared tunnel --no-autoupdate --url http://127.0.0.1:6080 >"$RUNNER_TEMP/cloudflared.log" 2>&1 &
  echo $! > "$RUNNER_TEMP/cloudflared.pid"

  for attempt in $(seq 1 60); do
    TUNNEL_URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$RUNNER_TEMP/cloudflared.log" | head -n 1 || true)"
    if [[ -n "$TUNNEL_URL" ]]; then break; fi
    if ! kill -0 "$(cat "$RUNNER_TEMP/cloudflared.pid")" 2>/dev/null; then break; fi
    sleep 2
  done
  if [[ -n "$TUNNEL_URL" ]]; then break; fi

  echo "Cloudflare Quick Tunnel attempt $tunnel_attempt/4 did not get a URL."
  tail -n 20 "$RUNNER_TEMP/cloudflared.log" || true
  kill "$(cat "$RUNNER_TEMP/cloudflared.pid")" 2>/dev/null || true
  if [[ "$tunnel_attempt" -lt 4 ]]; then
    wait_seconds=$((tunnel_attempt * 20))
    echo "Waiting ${wait_seconds}s before retry..."
    sleep "$wait_seconds"
  fi
done
if [[ -z "$TUNNEL_URL" ]]; then
  echo "Cloudflare Quick Tunnel could not be provisioned after 4 attempts. Cloudflare returned a rate-limit or provisioning error (often HTTP 429)."
  echo "Wait before starting another run, or configure a named Cloudflare Tunnel and provide its token as a repository secret."
  tail -n 100 "$RUNNER_TEMP/cloudflared.log" || true
  exit 1
fi

for attempt in $(seq 1 30); do
  if curl -fsS -u "scout:$CLOUD_DESKTOP_PASSWORD" "$TUNNEL_URL/api/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
if ! curl -fsS -u "scout:$CLOUD_DESKTOP_PASSWORD" "$TUNNEL_URL/api/health" >/dev/null 2>&1; then
  echo "Cloud desktop health check failed. Capturing local service diagnostics..."
  echo "--- Agent direct health (127.0.0.1:8787) ---"
  curl -sS --max-time 8 -i http://127.0.0.1:8787/api/health || true
  echo
  echo "--- Nginx health (127.0.0.1:6080) ---"
  curl -sS --max-time 8 -u "scout:$CLOUD_DESKTOP_PASSWORD" -i http://127.0.0.1:6080/api/health || true
  echo
  echo "--- Public tunnel health ---"
  curl -sS --max-time 12 -u "scout:$CLOUD_DESKTOP_PASSWORD" -i "$TUNNEL_URL/api/health" || true
  echo
  echo "--- Agent log ---"; tail -n 120 "$RUNNER_TEMP/agent.log" || true
  echo "--- Nginx error log ---"; sudo tail -n 80 /var/log/nginx/error.log || true
  echo "--- Panel log ---"; tail -n 60 "$RUNNER_TEMP/panel.log" || true
  echo "--- Chrome log ---"; tail -n 60 "$RUNNER_TEMP/chrome.log" || true
  echo "--- Cloudflared log ---"; tail -n 80 "$RUNNER_TEMP/cloudflared.log" || true
  exit 1
fi

{
  echo "## ScoutScrape Cloud Desktop"
  echo
  echo "**Session URL:** $TUNNEL_URL"
  echo
  echo "**Login:** \`scout\`"
  echo
  echo "**Password:** use the \`CLOUD_DESKTOP_PASSWORD\` Actions secret (not printed here)."
  echo
  echo "**Restore:** profile auto-restored from the latest successful session artifact, when available."
  echo
  echo "**Manual extension install:** inside remote Chrome, open \`chrome://extensions\` → Developer mode → Load unpacked → \`/home/runner/Desktop/ScoutScrape-Extension\`."
  echo
  echo "This runner is temporary. Use **Stop session** in the dashboard to close Chrome and save an encrypted profile artifact."
} >> "$GITHUB_STEP_SUMMARY"

echo "tunnel_url=$TUNNEL_URL" >> "$GITHUB_OUTPUT"
echo "Cloud desktop is ready at $TUNNEL_URL"
