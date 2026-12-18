#!/bin/sh
# The normal run: gather from Moodle, hand the JSON to the sender.
# The Moodle address comes from MOODLE_URL or the file saved by setup.py.
# If the gatherer fails, the sender gets empty input and mails a "check FAILED" message.
URL="${MOODLE_URL:-$(cat "$HOME/.moodle_overview/moodle_url" 2>/dev/null)}"
python /app/moodle_overview.py --url "$URL" --json | python /app/notify.py
