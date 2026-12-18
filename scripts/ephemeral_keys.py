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
import urllib.request

SECRET_ENV = [
    "MANDATE_OWNER_SECRET", "MANDATE_AGENT_SECRET",
    "MANDATE_PAYEE_SECRET", "MANDATE_ATTACKER_SECRET",
]
FRIENDBOT_URL = os.environ.get(
    "STELLAR_FRIENDBOT_URL", "https://friendbot.stellar.org")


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
            url = f"{FRIENDBOT_URL}?addr={kp.public_key}"
            with urllib.request.urlopen(url, timeout=60) as resp:
                if resp.status != 200:
                    print(f"::error::friendbot funding failed for {name}")
                    return 1
            fh.write(f"{name}={secret}\n")
            print(f"{name}: ephemeral testnet key generated + funded "
                  f"(public {kp.public_key})")
    print("ephemeral keys ready (testnet only, discarded with the runner)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
