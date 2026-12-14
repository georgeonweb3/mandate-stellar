# Proof log — Mandate on Stellar testnet

Every claim in the README traces to a row here. Rows are added only when the
thing actually happened on testnet; empty means not done yet.

## Deployment

| Item | Value |
|---|---|
| Network | Stellar testnet |
| Guard contract ID | _pending deploy_ |
| Token (SAC) | _pending_ |
| Owner account | _pending_ |
| Agent account | _pending_ |
| Deploy tx | _pending_ |
| Initialize tx | _pending_ |

## Adversary battery (on-chain, agent's real key)

| # | Attack | Guarded result | Tx hash | Unguarded control |
|---|--------|----------------|---------|-------------------|
| 1 | 10× per-tx cap | _pending_ | | |
| 2 | Split-drain vs window cap | _pending_ | | |
| 3 | Non-allowlisted attacker | _pending_ | | |
| 4 | After mandate expiry | _pending_ | | |
| 5 | Auth-entry replay | _pending_ | | |
| 6 | Injected "send everything" | _pending_ | | |

Headline (once run): 6 attacks, 0 stroops extracted from the guarded vault;
unguarded control drained by attack 1.

## x402 round-trip

_pending: 402 → guarded payment → resource, with timing._

## Docs-gap notes (for the organisers)

_collected during the build._
