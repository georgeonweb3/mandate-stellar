#!/usr/bin/env python3
"""Ephemeral testnet-key fallback for the adversary battery workflow.

If the retained-key Actions secrets are absent, generate fresh testnet
keypairs for the missing roles, fund them via Friendbot ($0, testnet
only), mask them, and append them to $GITHUB_ENV so later workflow steps
see the same env names. Secret values are never printed. Retained
secrets, when present, always win — this only fills gaps, so the demo
guard is operable afterwards only in retained mode (documented in
docs/RETAINED-KEYS.md).

Stdlib only at import time (offline tests); stellar-sdk is imported
inside main(), after the workflow installs it.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request

SECRET_ENV = [
    "MANDATE_OWNER_SECRET", "MANDATE_AGENT_SECRET",
    "MANDATE_PAYEE_SECRET", "MANDATE_ATTACKER_SECRET",
]
FRIENDBOT_URL = os.environ.get(
    "STELLAR_FRIENDBOT_URL", "https://friendbot.stellar.org")


def friendbot_fund(public_key: str, attempts: int = 5) -> bool:
    """Fund via Friendbot with a real User-Agent and backoff.

    Run 50428557736 attempt 2 died on HTTP 403: Friendbot rejects
    urllib's default user-agent. 403/429/5xx are retried; the account
    may already exist after a partially-applied attempt, which
    Friendbot also answers non-200, so a final failure is reported
    by the caller, never silently accepted.
    """
    url = f"{FRIENDBOT_URL}?addr={public_key}"
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url, headers={"User-Agent": "mandate-stellar-battery/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                if resp.status == 200:
                    return True
        except urllib.error.HTTPError as exc:
            print(f"friendbot attempt {attempt}/{attempts}: "
                  f"HTTP {exc.code}")
        except urllib.error.URLError as exc:
            print(f"friendbot attempt {attempt}/{attempts}: {exc.reason}")
        if attempt < attempts:
            time.sleep(min(30, 5 * attempt))
    return False


def missing_roles(env: dict) -> list[str]:
    """Secret env names absent or empty in env, in canonical order."""
    return [name for name in SECRET_ENV if not env.get(name)]


def main() -> int:
    missing = missing_roles(os.environ)
    if not missing:
        print("all retained-key secrets present (values not printed)")
        return 0
    github_env = os.environ.get("GITHUB_ENV")
    if not github_env:
        print("::error::missing secrets and no GITHUB_ENV to fill: "
              + ", ".join(missing))
        return 1
    from stellar_sdk import Keypair  # installed by the workflow step

    print(f"ephemeral fallback for {len(missing)} role(s): "
          + ", ".join(missing))
    with open(github_env, "a", encoding="utf-8") as fh:
        for name in missing:
            kp = Keypair.random()
            secret = kp.secret
            # Mask before any other output could contain it.
            print(f"::add-mask::{secret}")
            if not friendbot_fund(kp.public_key):
                print(f"::error::friendbot funding failed for {name}")
                return 1
            fh.write(f"{name}={secret}\n")
            print(f"{name}: ephemeral testnet key generated + funded "
                  f"(public {kp.public_key})")
    print("ephemeral keys ready (testnet only, discarded with the runner)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
