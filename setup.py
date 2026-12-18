#!/usr/bin/env python3
"""First-time setup: asks a few questions and writes the settings files.

Writes into the data folder (inside the container: /data/.moodle_overview):
  moodle_url   the Moodle address, one line
  notify.json  language and Resend e-mail settings
  token.json   the Moodle token (only if you let it log in)
Nothing else is changed. You can also create these files by hand.
"""
import getpass, sys

import requests

from moodle_overview import HOME, load, save_private


def ask(question, default=""):
    answer = input(f"{question}{f' [{default}]' if default else ''}: ").strip()
    return answer or default


def yes(question, default=True):
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not answer else answer.startswith("y")


def main():
    HOME.mkdir(mode=0o700, exist_ok=True)
    url_file, conf_file = HOME / "moodle_url", HOME / "notify.json"

    old_url = url_file.read_text().strip() if url_file.exists() else "https://moodle.dhbw.de"
    url = ask("Moodle address", old_url).rstrip("/")
    if not url.startswith("https://"):
        sys.exit("The address must start with https://")
    url_file.write_text(url + "\n", encoding="utf-8")

    if conf_file.exists() and yes("notify.json exists. Keep it?"):
        pass
    else:
        language = ask("Language of the e-mails (en/de)", "en")
        if language not in ("en", "de"):
            sys.exit("Choose en or de.")
        key = getpass.getpass("Resend API key (input hidden): ").strip()
        to = ask("Send the overview to (e-mail address)")
        if not key or "@" not in to:
            sys.exit("API key and a valid e-mail address are required.")
        save_private(conf_file, {"language": language,
                                 "email": {"api_key": key, "to": to}})

    if yes("Log in to Moodle and fetch the token now?"):
        from get_token import get_token
        token = None
        while token is None:
            try:
                token = get_token(url)
            except SystemExit as e:  # get_token reports problems this way
                problem = e.code if isinstance(e.code, str) else "Login failed."
            except requests.RequestException as e:
                problem = f"Connection problem: {type(e).__name__}"
            if token is None:
                print(f"\n{problem}")
                if not yes("Try again?"):
                    break
        if token:
            tokens = load(HOME / "token.json")
            tokens[url] = token
            save_private(HOME / "token.json", tokens)
            print("Token saved.")
        else:
            print("No token saved. Later: docker compose run --rm moodle python get_token.py")
    print(f"Setup finished. Files are in {HOME}")


if __name__ == "__main__":
    main()
