#!/usr/bin/env bash
# DX Hunter installer: checks Docker, picks free ports, builds and starts.
# All station settings are entered afterwards in the browser setup wizard.
source "$(dirname "$0")/lib.sh"

if ! command -v docker >/dev/null; then
  echo "Docker is not installed."
  read -rp "Install Docker now using Docker's official script (get.docker.com)? [y/N] " a
  [[ $a =~ ^[Yy] ]] || { echo "See https://docs.docker.com/engine/install/"; exit 1; }
  curl -fsSL https://get.docker.com | sudo sh
  exec bash "$0" "$@"
fi
if [[ ${#DOCKER[@]} -eq 0 ]]; then
  echo "Docker is installed but not usable (is the service running? try: sudo systemctl start docker)"
  exit 1
fi
compose version >/dev/null 2>&1 || { echo "Docker Compose v2 plugin is missing (package docker-compose-plugin)."; exit 1; }

web=$(env_get DXH_WEB_PORT 8096)
udp=$(env_get DXH_WSJTX_PORT 2237)
if ! running; then
  while port_busy tcp "$web"; do
    read -rp "TCP port $web is in use. Web port for DX Hunter: " web
  done
  while port_busy udp "$udp"; do
    read -rp "UDP port $udp is in use. Port for WSJT-X packets: " udp
  done
fi
[[ $web == 8096 ]] || env_set DXH_WEB_PORT "$web"
[[ $udp == 2237 ]] || env_set DXH_WSJTX_PORT "$udp"

ips=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' || true)
if [[ -z "$(env_get DXH_TLS_NAMES '')" && -n "$ips" ]]; then
  env_set DXH_TLS_NAMES "$(echo "$ips" | paste -sd, -),$(hostname -s)"
fi

echo "Building and starting DX Hunter (first build takes a few minutes)…"
compose up -d --build --wait

scheme=https
[[ "$(env_get DXH_TLS on)" == off ]] && scheme=http
echo
echo "DX Hunter is running. Open one of these in your browser to run setup:"
for ip in ${ips:-127.0.0.1}; do echo "   $scheme://$ip:$web"; done
if [[ $scheme == https ]]; then
  echo
  echo "Your browser will warn about the self-signed certificate; that is expected."
  echo "Its SHA-256 fingerprint (compare it in the browser's certificate details):"
  compose exec -T hunter python -c 'from pathlib import Path; from app.bootstrap import tls_files, fingerprint; l = Path("/run/dxhunter"); print("   " + fingerprint(tls_files(Path("/data"), l if l.is_dir() else None)[1]))' || true
fi
echo
echo "WSJT-X: Settings → Reporting → UDP Server = this computer's address, port $udp"
