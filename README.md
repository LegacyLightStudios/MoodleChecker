# Moodle overview

Checks your **starred (favourite) Moodle courses** every morning and e-mails you:

- what is **overdue**, what is **due in the next 7 days**, and what is coming **later**
- tasks that are **not yet available** ("available after ...")
- what **changed** since the last run (new, changed or removed course content, forum
  posts, assignments and quizzes)

It reads Moodle through the same web service the Moodle mobile app uses and only reads
data, it never changes anything. It runs in a Docker container on your Linux server.

## What you need

| Requirement | Notes |
|---|---|
| Linux server with **Docker** and **Docker Compose v2** | check with `docker compose version`; your user must be allowed to use Docker (group `docker`) |
| **git** | to download and update this repository |
| A Moodle account | with the courses you want watched marked with the star |
| A **free Resend account** | <https://resend.com>, used to send the e-mails (see below) |

### Resend (e-mail sending)

1. Sign up at <https://resend.com> (free account) with the e-mail address where you want
   to receive the overview.
2. In the Resend dashboard create an **API key** (permission to send e-mails is enough)
   and copy it. It starts with `re_` and is shown only once.
3. By default the program sends from Resend's test address `onboarding@resend.dev`.
   With it, Resend only delivers to **the address you registered with**, so use exactly
   that address as the recipient. To send to other addresses, verify your own domain in
   Resend and add a `"from"` entry in `notify.json` (see Settings).

## Install

Go to the folder where you want to keep the program (for example your home folder or a
folder for your services), then:

    git clone https://github.com/LegacyLightStudios/MoodleChecker.git moodle-overview
    cd moodle-overview
    ./install.sh

If you get "permission denied", run `bash install.sh`. The program, its settings and
its data all stay inside this one folder. Do not move the folder after the installation:
the cron job contains its path. If you have to move it, run `./install.sh` again from
the new place (it replaces the old cron job).

The installer asks, in this order:

1. **Time zone** for the dates in the e-mails (default Europe/Berlin; servers running in
   UTC are replaced by this default). It is saved in `.env`.
2. It then builds the Docker image and starts the setup, which asks for
   - your **Moodle address**, e.g. `https://moodle.dhbw.de`
   - the **language** of the e-mails (`en` or `de`)
   - your **Resend API key** (hidden while typing)
   - the **e-mail address** to send the overview to
   - whether to **log in to Moodle now**: you choose your organisation from a list and
     enter your Moodle username and password. Only a token is stored, not the password.
     A wrong password or a connection problem lets you try again.
3. Whether to run a **first check** now (sends the first e-mail; everything is listed as
   "first check" because there is nothing to compare with yet).
4. Whether to install a **daily cron job** and at which time.

You can run `./install.sh` again at any time; it asks before replacing existing settings.

## Daily use

Once installed, nothing needs to be done: the cron job sends the e-mail every morning.
Log of the runs: `data/log.txt`.

If the e-mail does not arrive, or arrives with the subject "Moodle check FAILED", look
into `data/log.txt` and see Troubleshooting.

### Reading the e-mail

- `[ ]` open, `[x]` already submitted (assignment) or attempted (quiz).
- **INCOMPLETE** box: one check failed for a course (for example a function your school
  disabled). The rest is still shown, but look at those courses in Moodle yourself.
- Deadlines that only appear in a PDF or in text on a course page cannot be read; new or
  edited items show up under *Changes*, so read those.

## Commands

Run all of them inside the folder you cloned (`moodle-overview`).

| Task | Command |
|---|---|
| Normal run (sends the e-mail) | `docker compose run --rm moodle` |
| Test run, keeps the snapshot unchanged | `docker compose run --rm moodle sh -c 'python moodle_overview.py --json --no-save \| python notify.py'` |
| New Moodle token (login) | `docker compose run --rm moodle python get_token.py` |
| Redo the whole setup | `docker compose run --rm moodle python setup.py` |
| Edit the snapshot to test change detection | `docker compose run --rm moodle python snapshot_tool.py` |
| Build the e-mail from the last run (no sending) | `docker compose run --rm moodle python notify.py --preview` |
| Show the installed cron job | `crontab -l` |

The preview is written to `data/.moodle_overview/preview.html`; copy it to your PC
(for example with `scp`) and open it in a browser.

### Testing change detection

1. `docker compose run --rm moodle python snapshot_tool.py`: choose a course, forget or
   alter some entries or add a fake one, then save with `w`.
2. Run the test command from the table (the one with `--no-save`).
3. The e-mail should list the forgotten entries as NEW, altered ones as CHANGED and the
   fake one as REMOVED. Because of `--no-save` you can repeat step 2 as often as you like.

## Settings

Everything lives in the folder `data/.moodle_overview/` and in `.env`. You can edit the
files by hand.

| File | Content |
|---|---|
| `.env` | `PUID`/`PGID` (user running the container), `TZ` (time zone for dates) |
| `data/.moodle_overview/moodle_url` | your Moodle address, one line |
| `data/.moodle_overview/notify.json` | language and e-mail settings |
| `data/.moodle_overview/token.json` | your Moodle token (like a password) |
| `data/.moodle_overview/snapshot_*.json` | what Moodle looked like at the last run |

`notify.json`:

    {
      "language": "en",
      "email": {"api_key": "re_...", "to": "you@example.com"}
    }

- `language`: `en` or `de`. It only affects the texts written by this program; task
  names and Moodle's own texts stay as your school wrote them.
- Optional in `email`: `"from": "Moodle <moodle@your-verified-domain.com>"` once you have
  verified a domain at Resend.

Change the time zone in `.env` (for example `TZ=Europe/Berlin`); no rebuild is needed.
The time of the daily run is set in the cron job (`crontab -e`) and uses the server's own
time zone (`timedatectl`).

## Updating

    cd moodle-overview        # the folder you installed into
    git pull
    docker compose build

Your settings, token and snapshot in `data/` are not touched.

## Troubleshooting

| Problem | What to do |
|---|---|
| **Moodle check FAILED** e-mail | Run `docker compose run --rm moodle sh -c 'python moodle_overview.py --json \| head -c 300'` and read the error. Most often the token expired: run `python get_token.py` as shown above. |
| "Token expired or invalid" | Get a new token (command above). Its lifetime is set by your school (often weeks). |
| Login in the setup fails | Check username, password and organisation and try again. If it says **Stuck at ...**, send the `form:` lines and that message to the maintainer (without your password). |
| No e-mail at all | Check `data/log.txt` for `email failed: ...`. With the test sender, the recipient must be your Resend account address. Check the spam folder. |
| Times are off by an hour | Set `TZ` in `.env` (e.g. `Europe/Berlin`). Check with `docker compose run --rm moodle date`. If it still shows UTC, run `git pull` and `docker compose build`. |
| Cron job runs at the wrong time | It uses the server's time zone (`timedatectl`). Adjust the entry in `crontab -e`. |
| `permission denied` when saving files | `data/` must belong to the user in `.env` (`PUID`/`PGID`): `sudo chown -R $(id -u):$(id -g) data`. |
| INCOMPLETE box in the e-mail | One kind of data could not be read for that course; the message under the box names it. Check that course in Moodle. |

## Security and privacy

- `data/` holds your Moodle token and your Resend API key as readable text. Keep it on
  the server (the installer restricts the permissions) and **never commit `data/` or `.env`**;
  `.gitignore` excludes both.
- Task and course names of your overview are sent through Resend's servers.
- Your Moodle password is only used during the login and is not stored.
- The container runs as a normal user with a read-only file system and no extra
  privileges; it needs only outgoing internet access.

## Uninstall

    crontab -e                       # delete the line containing "docker compose run --rm -T moodle"
    cd moodle-overview               # the folder you installed into
    docker compose down
    docker image rm moodle-overview
    cd .. && rm -rf moodle-overview  # also deletes your settings and token

## How it works

| File | Purpose |
|---|---|
| `moodle_overview.py` | collects data from Moodle, compares it with the last snapshot, outputs JSON |
| `notify.py` | turns the JSON into the HTML/text e-mail and sends it (channels are listed in `CHANNELS`) |
| `get_token.py` | logs in through the school's single sign-on and saves a Moodle token |
| `setup.py` | asks the setup questions and writes the settings files |
| `snapshot_tool.py` | edits the snapshot to test change detection |
| `morning.sh` | the daily command: collector piped into the sender |
| `install.sh`, `Dockerfile`, `docker-compose.yml` | installation and container setup |

The collector and the sender are separate on purpose: `moodle_overview.py --json` can be
piped into any other program that reads the JSON.
