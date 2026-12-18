#!/usr/bin/env python3
"""Logs in through SimpleSAML and saves the Moodle token for moodle_overview.py.

    python get_token.py --url https://moodle.example.edu
"""
import argparse, base64, getpass, re, secrets, sys
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests

from moodle_overview import HOME, default_url, load, save_private


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.forms, self.links = [], []
        self.form = self.select = self.option = self.button = None
        self.feed(text)
        # SimpleSAML puts a language menu on every page; it is not what we want.
        self.forms = [f for f in self.forms if "language" not in f["selects"]]

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "a":
            self.links.append(a.get("href", ""))
        elif tag == "form":
            self.form = {"action": a.get("action", ""), "method": a.get("method", "get"),
                         "data": {}, "types": {}, "selects": {}, "buttons": []}
            self.forms.append(self.form)
        elif self.form is None:
            return
        elif (tag == "button" and a.get("type", "submit") == "submit") or (
                tag == "input" and a.get("type", "").lower() == "submit"):
            entry = [a.get("name", ""), a.get("value", ""),
                     a.get("value", "") if tag == "input" else ""]
            self.form["buttons"].append(entry)
            if tag == "button":
                self.button = entry
        elif tag == "input" and a.get("name"):
            kind = a.get("type", "text").lower()
            self.form["types"][a["name"]] = kind
            if kind not in ("checkbox", "radio") or "checked" in a:
                self.form["data"][a["name"]] = a.get("value", "")
        elif tag == "select":
            self.select = self.form["selects"].setdefault(a.get("name"), [])
        elif tag == "option" and self.select is not None:
            self.option = [a.get("value", ""), ""]
            self.select.append(self.option)

    def handle_data(self, data):
        if self.option:
            self.option[1] += data
        elif self.button:
            self.button[2] += data

    def handle_endtag(self, tag):
        if tag == "button":
            self.button = None
        if tag in ("option", "select"):
            self.option = None
        if tag == "select":
            self.select = None
        if tag == "form":
            self.form = None


def follow(session, method, url, data=None):
    """Follows redirects by hand, so the moodlemobile:// one can be caught."""
    for _ in range(20):
        if url.startswith("moodlemobile://"):
            return url, None
        if not url.startswith("https://"):
            sys.exit("Refusing to continue over an unencrypted connection.")
        kw = {"data": data} if method == "post" else {"params": data}
        r = session.request(method, url, allow_redirects=False, timeout=30, **kw)
        if r.status_code not in (301, 302, 303, 307, 308):
            r.raise_for_status()
            return r.url, r
        url = urljoin(r.url, r.headers["Location"])
        if r.status_code not in (307, 308):
            method, data = "get", None
    sys.exit("Too many redirects.")


def submit_data(form, button=None):
    data = dict(form["data"])
    button = button or next(iter(form["buttons"]), None)
    if button and button[0]:
        data[button[0]] = button[1]
    return data


def choose(options):
    options = [(v, t.strip()) for v, t in options if v]
    for number, (_, text) in enumerate(options, 1):
        print(f"  {number}) {text}")
    while True:
        answer = input("Organisation number: ")
        if answer.isdigit() and 0 < int(answer) <= len(options):
            return options[int(answer) - 1][0]


def get_token(base):
    session = requests.Session()
    launch = (f"{base}/admin/tool/mobile/launch.php?service=moodle_mobile_app"
              f"&passport={secrets.randbelow(10**9)}&urlscheme=moodlemobile")
    url, r = follow(session, "get", launch)
    sent_password = relaunched = False
    for _ in range(10):
        text = unescape(r.text) if r is not None else url
        found = re.search(r"moodlemobile://token=([A-Za-z0-9+/=]+)", text)
        if found:
            return base64.b64decode(found[1]).decode().split(":::")[1]
        page = Page(r.text)
        # Never give the password to Moodle's own local login form.
        local = urlsplit(url).path.endswith("/login/index.php")
        login = next((f for f in page.forms if "password" in f["types"].values()
                      and (f["selects"] or not local)), None)
        # Separate organisation selection page (dropdown or one button each).
        discovery = None
        if "multiauth" in url or "disco" in url:
            discovery = next((f for f in page.forms
                              if f["selects"] or f["buttons"]), None)
        saml = next((f for f in page.forms
                     if {"SAMLRequest", "SAMLResponse"} & f["data"].keys()), None)
        sso = next((h for h in page.links
                    if re.search(r"/auth/(saml2|shibboleth)/", h)), None)
        if login:
            if sent_password:
                sys.exit("Login failed. Check username, password and organisation.")
            target = urljoin(url, login["action"] or url)
            print(f"Login page: {urlsplit(target).hostname}")
            data = submit_data(login)
            for name, options in login["selects"].items():
                data[name] = choose(options)
            user_field = next(n for n, k in login["types"].items() if k in ("text", "email"))
            pass_field = next(n for n, k in login["types"].items() if k == "password")
            data[user_field] = input("Username: ")
            data[pass_field] = getpass.getpass()
            url, r = follow(session, login["method"].lower(), target, data)
            sent_password = True
        elif discovery:
            data = dict(discovery["data"])
            if discovery["selects"]:
                data = submit_data(discovery)
                for name, options in discovery["selects"].items():
                    data[name] = choose(options)
            else:
                buttons = discovery["buttons"]
                index = choose([(str(i), b[2] or b[1] or b[0])
                                for i, b in enumerate(buttons)])
                data = submit_data(discovery, buttons[int(index)])
            url, r = follow(session, discovery["method"].lower(),
                            urljoin(url, discovery["action"] or url), data)
        elif saml:
            url, r = follow(session, saml["method"].lower(),
                            urljoin(url, saml["action"]), saml["data"])
        elif sso and not sent_password:
            url, r = follow(session, "get", urljoin(url, sso))
        elif sent_password and not relaunched:
            url, r = follow(session, "get", launch)  # logged in now, ask again
            relaunched = True
        else:
            break
    for f in Page(r.text).forms if r is not None else []:  # names only, no values
        print(f"form: {f['method']} fields={f['types']} "
              f"dropdowns={list(f['selects'])} buttons={[b[0] for b in f['buttons']]}")
    sys.exit(f"Stuck at {url.split('?')[0]} (wrong password, two-factor "
             "prompt, or an unexpected page).")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default=default_url())
    url = p.parse_args().url
    if not url:
        sys.exit("No Moodle address. Use --url, set MOODLE_URL or run setup.py.")
    base = url.rstrip("/")
    token = get_token(base)
    tokens = load(HOME / "token.json")
    tokens[base] = token
    save_private(HOME / "token.json", tokens)
    print("Token saved. You can run moodle_overview.py now.")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as error:
        sys.exit(f"Connection problem: {type(error).__name__}")