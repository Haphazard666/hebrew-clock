"""One-time Google Tasks sign-in: prints a refresh token for .env.

Standalone (stdlib + httpx only), so it also runs in an older hebclk image:

  curl -fsSL <raw url of this file> | docker run --rm -i -p 127.0.0.1:8099:8099 \
      --env-file /srv/hebclk/.env hebclk-local:<tag> python -
  ssh -L 8099:127.0.0.1:8099 <dell>      # on the laptop, then open the printed URL

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (OAuth client type "Desktop
app") in the environment. Scope is read-only Tasks. Copy the printed
GOOGLE_REFRESH_TOKEN line into .env by hand.
"""
from __future__ import annotations

import http.server
import os
import secrets
import sys
import urllib.parse

import httpx

CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")

SCOPE = "https://www.googleapis.com/auth/tasks.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PORT = 8099
REDIRECT = f"http://localhost:{PORT}/"


def main() -> int:
    if not (CLIENT_ID and CLIENT_SECRET):
        print("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set", file=sys.stderr)
        return 2
    state = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state or "code" not in q:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"bad or missing code/state")
                return
            result["code"] = q["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. Go back to the terminal.")

        def log_message(self, *a):  # keep the code out of the log
            pass

    srv = http.server.HTTPServer(("0.0.0.0", PORT), Handler)
    print("Open this URL in the browser (with the ssh tunnel up):\n")
    print(url + "\n")
    while "code" not in result:
        srv.handle_request()
    srv.server_close()

    r = httpx.post(TOKEN_URL, data={
        "code": result["code"],
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "redirect_uri": REDIRECT,
        "grant_type": "authorization_code",
    }, timeout=15)
    if r.status_code != 200:
        print(f"token exchange failed: {r.status_code} {r.text}", file=sys.stderr)
        return 1
    tok = r.json().get("refresh_token")
    if not tok:
        print("no refresh_token returned (remove the app's access in your Google account and retry)",
              file=sys.stderr)
        return 1
    print("\nAdd this line to /srv/hebclk/.env:\n")
    print(f"GOOGLE_REFRESH_TOKEN={tok}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
