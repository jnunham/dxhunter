# Shared helpers for the DX Hunter scripts. Sourced, not run directly.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

# Use plain docker when this user may, otherwise sudo docker.
if docker info >/dev/null 2>&1; then
  DOCKER=(docker)
elif [[ $EUID -ne 0 ]] && command -v sudo >/dev/null && sudo docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
else
  DOCKER=()
fi
compose() { "${DOCKER[@]}" compose "$@"; }

env_get() { # env_get NAME DEFAULT
  local v=""
  [[ -f .env ]] && v=$(grep -E "^$1=" .env | tail -n1 | cut -d= -f2- || true)
  echo "${v:-$2}"
}
env_set() { # env_set NAME VALUE
  touch .env
  if grep -qE "^$1=" .env; then
    sed -i "s|^$1=.*|$1=$2|" .env
  else
    echo "$1=$2" >>.env
  fi
}
port_busy() { # port_busy tcp|udp PORT
  command -v ss >/dev/null || return 1
  local opt=-ltnH
  [[ $1 == udp ]] && opt=-lunH
  [[ -n "$(ss "$opt" "sport = :$2" 2>/dev/null)" ]]
}
running() { [[ -n "$(compose ps -q hunter 2>/dev/null)" ]]; }
