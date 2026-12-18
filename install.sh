#!/usr/bin/env bash
# Builds the image from this repository and runs the setup. Run from the repo folder:
#   ./install.sh
# Safe to run again: existing settings are kept unless you decline.
set -euo pipefail
cd "$(dirname "$0")"

confirm() { local a; read -r -p "$1 [Y/n] " a; [[ ! $a =~ ^[Nn] ]]; }

command -v docker >/dev/null || { echo "Docker is not installed."; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "'docker compose' (v2) is missing."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Cannot talk to Docker. Is your user in the 'docker' group?"; exit 1; }

if [[ ! -f .env ]]; then
  TZ_NAME=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo Europe/Berlin)
  case $TZ_NAME in UTC|Etc/UTC) TZ_NAME=Europe/Berlin;; esac  # servers often run in UTC
  read -r -p "Time zone for the dates in the e-mails [$TZ_NAME]: " TZ_IN; TZ_NAME=${TZ_IN:-$TZ_NAME}
  printf 'PUID=%s\nPGID=%s\nTZ=%s\n' "$(id -u)" "$(id -g)" "$TZ_NAME" > .env
  echo "Created .env (user $(id -u):$(id -g), time zone $TZ_NAME)."
fi
mkdir -p data/.moodle_overview && chmod 700 data/.moodle_overview

docker compose build
docker compose run --rm moodle python setup.py
if confirm "Run a first check now (sends the first e-mail)?"; then
  docker compose run --rm moodle
fi

if confirm "Install a daily cron job?"; then
  read -r -p "Time (HH:MM, 24 h) [06:30]: " TIME; TIME=${TIME:-06:30}
  [[ $TIME =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] || { echo "Invalid time."; exit 1; }
  LINE="${TIME#*:} ${TIME%:*} * * * cd \"$PWD\" && docker compose run --rm -T moodle >> data/log.txt 2>&1"
  { crontab -l 2>/dev/null | grep -vF "docker compose run --rm -T moodle" || true; echo "$LINE"; } | crontab -
  echo "Cron job installed (an older one for this setup was replaced)."
fi
echo "Done. Logs: data/log.txt. Settings: data/.moodle_overview/ and .env"
