# Moodle overview

Checks your marked Moodle courses and e-mails you what is due and what changed.
Settings, token and snapshot live in `data/` (and `.env`). Never commit them.

## Requirements

    a free (or paid) resend account
    a moodle login from the DHBW

## Install (Linux server with Docker)

    git clone https://github.com/LegacyLightStudios/MoodleChecker.git /opt/moodle-overview
    cd /opt/moodle-overview
    ./install.sh        # or: bash install.sh, if you get "permission denied"

After an update: `git pull`, then `docker compose build`.

## Settings files (created by setup.py, can be edited by hand)

`data/.moodle_overview/moodle_url` is one line with the Moodle address.
`data/.moodle_overview/notify.json`:

    {"language": "en", "email": {"api_key": "re_...", "to": "your_resend_account_email_address@example.com"}}

## Other commands

    docker compose run --rm moodle python get_token.py        # new token
    docker compose run --rm moodle python snapshot_tool.py    # edit snapshot (tests)
