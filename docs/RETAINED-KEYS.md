# Retained testnet keys — exact secret names

The Dec 14 deployment used CI-ephemeral keys, so nobody can operate that
guard again. The adversary battery and the live demo use **retained
testnet-only keys** stored as GitHub Actions secrets. Testnet XLM has no
value and Friendbot refills it; these keys must still never be committed,
printed, or reused on mainnet.

## Required GitHub Actions secrets (Settings → Secrets and variables → Actions)

| Secret name | Role |
|---|---|
| `MANDATE_OWNER_SECRET` | Human owner: deploys, sets caps/allowlist/expiry, pays fees |
| `MANDATE_AGENT_SECRET` | Agent key handed to the "attacker" for the battery |
| `MANDATE_PAYEE_SECRET` | Allowlisted payee (legitimate merchant) |
| `MANDATE_ATTACKER_SECRET` | Non-allowlisted attacker destination |

Optional repository **variables** (public values only):

| Variable | Default if unset |
|---|---|
| `MANDATE_TOKEN_CONTRACT_ID` | Native XLM SAC on testnet `CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC` |

The unguarded control account is generated fresh inside each battery run
(funded with exactly 100 XLM, then merged away), so it needs no secret.
Guard/demo contract IDs are deployed fresh each run with the retained
owner key and recorded in `docs/PROOF.md` / the workflow artifact — the
retained part is the keys, so the demo guard stays operable afterwards.

## Ephemeral fallback (no setup)

If any secret above is unset, the workflow generates a fresh
Friendbot-funded testnet keypair for each missing role
(`scripts/ephemeral_keys.py`, values masked, never printed) and the
battery runs end to end. Trade-off: ephemeral keys die with the runner,
so that run's demo guard cannot be operated afterwards. Set the
retained secrets before the final filing run so the demo stays live.

## One-time setup (browser, ~5 minutes)

Generate four testnet keypairs locally (or reuse the ones already in
`~/.config/stellar` from Dec 14) and paste each secret (`S...`) into the
matching Actions secret above:

```bash
stellar keys generate mandate-owner    --network testnet --fund
stellar keys generate mandate-agent    --network testnet --fund
stellar keys generate mandate-payee    --network testnet --fund
stellar keys generate mandate-attacker --network testnet --fund
stellar keys secret mandate-owner   # paste into MANDATE_OWNER_SECRET, etc.
```

Then: Actions tab → "Adversary battery (testnet, retained keys)" →
Run workflow. Download the `adversary-proof` artifact and commit its
`docs/PROOF.md` (the workflow token is read-only by design).

## Local run (same env names)

```bash
export MANDATE_OWNER_SECRET=S... MANDATE_AGENT_SECRET=S...
export MANDATE_PAYEE_SECRET=S... MANDATE_ATTACKER_SECRET=S...
pip install 'stellar-sdk>=11.0.0'
bash scripts/deploy-retained.sh          # prints contract IDs
export MANDATE_GUARD_CONTRACT_ID=C... MANDATE_DEMO_CONTRACT_ID=C...
python3 scripts/adversary_battery.py
```
