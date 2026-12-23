#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Empty and delete a Cloudflare Pages project, with the token of `wrangler login`.

This is step 4 of the repomatic runbook [Moving a site from Cloudflare
Pages](https://repomatic.net/cloudflare#moving-a-site-from-cloudflare-pages).

Without `--apply`, the script prints what it would delete, and changes nothing.
With it, the script deletes every deployment but production, then each custom
domain, then the project. Cloudflare refuses to delete a project that holds more
than 100 deployments (code `8000076`) or a custom domain (code `8000028`). The
site goes down at the first domain delete.

The OAuth token of `wrangler login` expires one hour after the wrangler command
that last refreshed it: run `wrangler whoami` first, or `wrangler login` once
the refresh token has lapsed too.

```{todo}
Delete this script once every site of the account serves from a Worker, and
`wrangler pages project list` answers empty.
```

Example:

    cloudflare_pages_delete.py orchard --apply
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.cloudflare.com/client/v4"

CONFIG_PATHS = (
    Path.home() / "Library/Preferences/.wrangler/config/default.toml",
    Path.home() / ".config/.wrangler/config/default.toml",
    Path.home() / ".wrangler/config/default.toml",
)
"""Where wrangler stores its login, on macOS first."""

PAGE_SIZE = 25
"""Deployments per page of the listing."""


def read_token() -> str:
    """Return the OAuth token of `wrangler login`, or stop when it expired."""
    for path in CONFIG_PATHS:
        if path.is_file():
            config = tomllib.loads(path.read_text(encoding="UTF-8"))
            break
    else:
        sys.exit("No wrangler login found: run `wrangler login` first.")
    expiry = datetime.datetime.fromisoformat(config["expiration_time"])
    if expiry <= datetime.datetime.now(datetime.UTC):
        sys.exit(
            f"The wrangler token expired at {expiry:%Y-%m-%d %H:%M} UTC: run"
            " `wrangler whoami`, or `wrangler login`, then run this again."
        )
    return str(config["oauth_token"])


def call(method: str, path: str, token: str) -> dict:
    """Send one API request, and stop on any error with what Cloudflare said."""
    request = urllib.request.Request(
        f"{API}{path}", method=method, headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode("UTF-8", "replace")
        sys.exit(f"{method} {path}: HTTP {error.code}: {body}")


def list_deployments(base: str, token: str) -> list[str]:
    """Return the ID of every deployment of the project, newest first."""
    ids: list[str] = []
    page = 1
    while True:
        result = call(
            "GET", f"{base}/deployments?per_page={PAGE_SIZE}&page={page}", token
        )
        batch = [deployment["id"] for deployment in result["result"]]
        ids.extend(batch)
        total_pages = (result.get("result_info") or {}).get("total_pages")
        if len(batch) < PAGE_SIZE or (total_pages and page >= total_pages):
            return ids
        page += 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", help="Name of the Pages project.")
    parser.add_argument(
        "--account-id", help="Needed when the login sees several accounts."
    )
    parser.add_argument(
        "--apply", action="store_true", help="Delete, instead of a dry run."
    )
    args = parser.parse_args()

    token = read_token()
    account = args.account_id
    if not account:
        accounts = call("GET", "/accounts?per_page=50", token)["result"]
        if len(accounts) != 1:
            names = ", ".join(f"{entry['name']} ({entry['id']})" for entry in accounts)
            sys.exit(f"Pass --account-id, one of: {names}.")
        account = accounts[0]["id"]

    base = f"/accounts/{account}/pages/projects/{urllib.parse.quote(args.project)}"
    project = call("GET", base, token)["result"]
    production = (project.get("canonical_deployment") or {}).get("id")
    domains = [
        entry["name"] for entry in call("GET", f"{base}/domains", token)["result"]
    ]
    deployments = list_deployments(base, token)
    others = [deployment for deployment in deployments if deployment != production]
    print(
        f"Project {args.project}: {len(deployments)} deployments,"
        f" production {production}."
    )
    print(f"Custom domains: {', '.join(domains) or 'none'}.")
    if not args.apply:
        print(
            f"Dry run: would delete {len(others)} deployments, {len(domains)}"
            " domains, then the project. Pass --apply to delete."
        )
        return

    for count, deployment in enumerate(others, 1):
        call("DELETE", f"{base}/deployments/{deployment}?force=true", token)
        if count % PAGE_SIZE == 0 or count == len(others):
            print(f"Deleted {count} of {len(others)} deployments.")
    for domain in domains:
        call("DELETE", f"{base}/domains/{urllib.parse.quote(domain)}", token)
        print(f"Deleted the domain {domain}: the site is down until the attach step.")
    call("DELETE", base, token)
    print(f"Deleted the project {args.project}.")


if __name__ == "__main__":
    main()
