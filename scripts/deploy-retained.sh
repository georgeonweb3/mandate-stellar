#!/usr/bin/env bash
# Deploy guard + demo guard to Stellar testnet with RETAINED keys.
# Mandate config is passed as __constructor args in the deploy tx itself
# (atomic setup; no front-runnable initialize window). Caps here MUST
# match scripts/adversary_battery.py: per-tx 10 XLM, window 25 XLM/24h.
# Secrets come from the environment (GitHub Actions secrets, testnet only,
# see docs/RETAINED-KEYS.md). Never commit keys; this script never echoes
# a secret (no set -x, secrets only passed as --source values).
# Emits contract IDs to stdout as KEY=value and, in Actions, to $GITHUB_ENV.
set -eu
export PATH="$HOME/.local/bin:$PATH"
NET=testnet

: "${MANDATE_OWNER_SECRET:?missing MANDATE_OWNER_SECRET (see docs/RETAINED-KEYS.md)}"
: "${MANDATE_AGENT_SECRET:?missing MANDATE_AGENT_SECRET (constructor arg; see docs/RETAINED-KEYS.md)}"
# Native XLM SAC on testnet unless overridden (same default as battery).
TOKEN="${MANDATE_TOKEN_CONTRACT_ID:-CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC}"

stellar contract build
WASM=target/wasm32v1-none/release/mandate_guard.wasm
ls -lh "$WASM"

# Owner must exist/be funded before it can deploy. Friendbot is testnet-only.
# Public key is derived without printing the secret.
OWNER_PUB=$(python3 -c '
import os
from stellar_sdk import Keypair
print(Keypair.from_secret(os.environ["MANDATE_OWNER_SECRET"]).public_key)')
AGENT_PUB=$(python3 -c '
import os
from stellar_sdk import Keypair
print(Keypair.from_secret(os.environ["MANDATE_AGENT_SECRET"]).public_key)')
echo "owner: $OWNER_PUB"
echo "agent: $AGENT_PUB"
echo "token: $TOKEN"
curl -fsS "https://friendbot.stellar.org?addr=$OWNER_PUB" >/dev/null 2>&1 || true

deploy_one() {
  # stdout of `contract deploy` is the contract ID; progress goes to stderr.
  stellar contract deploy --wasm "$WASM" \
    --source "$MANDATE_OWNER_SECRET" --network "$NET" -- \
    --owner "$OWNER_PUB" --agent "$AGENT_PUB" --token "$TOKEN" \
    --per_tx_cap 100000000 --window_cap 250000000 \
    --window_secs 86400 --expiry 0
}

GUARD_ID=$(deploy_one)
echo "MANDATE_GUARD_CONTRACT_ID=$GUARD_ID"

DEMO_ID=""
if [ "${DEPLOY_DEMO:-true}" = "true" ]; then
  DEMO_ID=$(deploy_one)
  echo "MANDATE_DEMO_CONTRACT_ID=$DEMO_ID"
fi

if [ -n "${GITHUB_ENV:-}" ]; then
  {
    echo "MANDATE_GUARD_CONTRACT_ID=$GUARD_ID"
    echo "MANDATE_DEMO_CONTRACT_ID=$DEMO_ID"
  } >> "$GITHUB_ENV"
fi
