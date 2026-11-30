#!/usr/bin/env bash
set -euo pipefail
umask 077
base=/opt/homelab/dxhunter
src=$(cd "$(dirname "$0")" && pwd)
[[ $EUID == 0 ]] || {
  echo "Run with sudo bash install.sh"
  exit 1
}
for cmd in docker git openssl python3 flock ss; do command -v "$cmd" >/dev/null || {
  echo "Missing $cmd. See README prerequisites."
  exit 1
}; done
docker compose version >/dev/null
docker info >/dev/null
if [[ -e "$base" && ! -f "$base/.dxhunter-install" ]]; then
  echo "Existing unrecognized $base. Installation stopped."
  exit 1
fi
install -d -m 0755 "$base"
exec 9>"$base/.install.lock"
flock -n 9 || {
  echo "Another DX Hunter operation is running"
  exit 1
}
touch "$base/.dxhunter-install"
if [[ ! -d "$base/src/.git" ]]; then
  for pair in tcp:8096 udp:2237; do
    proto=${pair%:*}
    port=${pair#*:}
    opts=-ltnH
    [[ "$proto" == udp ]] && opts=-lunH
    if [[ -n "$(ss "$opts" "sport = :$port")" ]]; then
      echo "$proto port $port is already in use. No service was stopped."
      exit 1
    fi
  done
  if [[ -n "$(docker ps -aq --filter label=com.docker.compose.project=dxhunter)" ]]; then
    echo "Compose project dxhunter already exists"
    exit 1
  fi
  git -c safe.directory="$src" -C "$src" bundle create "$base/.install.bundle" HEAD --branches
  (
    umask 022
    git clone "$base/.install.bundle" "$base/src"
  )
  rm -f "$base/.install.bundle"
elif [[ "$src" != "$base/src" && "$(git -c safe.directory="$src" -C "$src" rev-parse HEAD)" != "$(git -C "$base/src" rev-parse HEAD)" ]]; then
  echo "Already installed. Use the upgrade procedure in README."
  exit 1
fi
install -d -m 0700 -o 10001 -g 10001 "$base/data"
install -d -m 0750 -o root -g 10001 "$base/secrets"
cd "$base/secrets"
if [[ ! -s admin.password ]]; then openssl rand -hex 24 >admin.password; fi
if [[ ! -s encryption.key ]]; then
  [[ ! -e "$base/data/hunter.sqlite" ]] || {
    echo "Restore the original encryption key from backup"
    exit 1
  }
  python3 -c 'import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())' >encryption.key
fi
if [[ ! -s tls.key || ! -s tls.crt ]]; then
  ip=$(hostname -I | awk '{print $1}')
  openssl req -x509 -newkey rsa:3072 -nodes -days 825 -subj "/CN=DX Hunter" \
    -addext "subjectAltName=IP:192.168.0.254,IP:127.0.0.1,IP:$ip,DNS:$(hostname -s)" \
    -keyout tls.key -out tls.crt
fi
chown root:10001 admin.password encryption.key tls.key tls.crt
chmod 0440 admin.password encryption.key tls.key tls.crt
cd "$base/src"
docker compose up --build -d --wait
echo "Open https://192.168.0.254:8096 and sign in as admin."
echo "Verify the certificate fingerprint on first connection:"
openssl x509 -in "$base/secrets/tls.crt" -noout -fingerprint -sha256
echo "Retrieve your station password with: sudo cat $base/secrets/admin.password"
