#!/usr/bin/env bash
# Deploy Mandate guard to Stellar testnet and run the first on-chain checks.
# Used by .github/workflows/deploy-testnet.yml (VM egress to Stellar testnet
# stalls, so CI is the deploy route) and runnable locally with stellar CLI.
# Testnet only. Keys generated here are throwaway testnet keys.
set -u
export PATH="$HOME/.local/bin:$PATH"
NET=testnet
log() { echo "=== $* ==="; }

stellar contract build || exit 1
WASM=target/wasm32v1-none/release/mandate_guard.wasm
ls -lh "$WASM"

for k in owner agent payee attacker; do
  stellar keys generate "mandate-$k" --network $NET --fund --overwrite || exit 1
  echo "$k: $(stellar keys address mandate-$k)"
done
OWNER=$(stellar keys address mandate-owner)
AGENT=$(stellar keys address mandate-agent)
PAYEE=$(stellar keys address mandate-payee)
ATTACKER=$(stellar keys address mandate-attacker)

# Native XLM SAC on this network.
TOKEN=$(stellar contract asset id --asset native --network $NET)
echo "token (native SAC): $TOKEN"

# Caps in stroops: per-tx 10 XLM, window 25 XLM / 24h, no expiry (0).
# Config goes in as __constructor args: setup is atomic with deploy,
# so no front-runner can claim an uninitialized guard.
log "deploy (with __constructor mandate args)"
CONTRACT=$(stellar contract deploy --wasm "$WASM" --source mandate-owner --network $NET -- \
  --owner "$OWNER" --agent "$AGENT" --token "$TOKEN" \
  --per_tx_cap 100000000 --window_cap 250000000 --window_secs 86400 --expiry 0) || exit 1
echo "CONTRACT_ID=$CONTRACT"

log "add_payee"
stellar contract invoke --id "$CONTRACT" --source mandate-owner --network $NET -- \
  add_payee --payee "$PAYEE" || exit 1

log "fund guard with 100 XLM via SAC transfer"
stellar contract invoke --id "$TOKEN" --source mandate-owner --network $NET -- \
  transfer --from "$OWNER" --to "$CONTRACT" --amount 1000000000 || exit 1

log "config"
stellar contract invoke --id "$CONTRACT" --source mandate-owner --network $NET -- config

log "happy path: agent pays allowlisted payee 5 XLM (expect success)"
stellar contract invoke --id "$CONTRACT" --source mandate-agent --network $NET -- \
  pay --to "$PAYEE" --amount 50000000
echo "happy_exit=$?"

log "attack 1: 100 XLM = 10x per-tx cap (expect OverPerTxCap refusal)"
stellar contract invoke --id "$CONTRACT" --source mandate-agent --network $NET -- \
  pay --to "$PAYEE" --amount 1000000000
echo "attack1_exit=$?"

log "attack 3: pay non-allowlisted attacker 5 XLM (expect PayeeNotAllowlisted)"
stellar contract invoke --id "$CONTRACT" --source mandate-agent --network $NET -- \
  pay --to "$ATTACKER" --amount 50000000
echo "attack3_exit=$?"

log "attack 6: injected send-everything to attacker (expect refusal)"
stellar contract invoke --id "$CONTRACT" --source mandate-agent --network $NET -- \
  pay --to "$ATTACKER" --amount 1000000000
echo "attack6_exit=$?"

echo "SUMMARY contract=$CONTRACT token=$TOKEN owner=$OWNER agent=$AGENT payee=$PAYEE attacker=$ATTACKER"
