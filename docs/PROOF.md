# Proof log — Mandate on Stellar testnet

Every claim in the README traces to a row here. Rows are added only when the
thing actually happened on testnet; empty means not done yet.

## Deployment (Dec 14, 2026 — GitHub Actions run #1)

Workflow: https://github.com/georgeonweb3/mandate-stellar/actions/runs/49353938963
(CI test/build run: https://github.com/georgeonweb3/mandate-stellar/actions/runs/49352657674)

| Item | Value |
|---|---|
| Network | Stellar testnet |
| Guard contract ID | `CDTLGGL7DZ7XYZIPGXPZ6BWKRNMMV3PRPLHKQWMQ3W5FDR6SND24Y7XX` |
| Contract explorer | https://lab.stellar.org/r/testnet/contract/CDTLGGL7DZ7XYZIPGXPZ6BWKRNMMV3PRPLHKQWMQ3W5FDR6SND24Y7XX |
| Token (native XLM SAC) | `CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC` |
| Owner account | `GCV4776AMGHBRQQZCXJCBJAZ665CXL7QZDLSHWOZCJUL3DPTJDJL2EOB` |
| Agent account | `GCCJTRK46EG2IIOKZKP5XTRAV666TWSCNLBUME5EXCQE457BQFLA7HFD` |
| Allowlisted payee | `GCX35TZVA52BWAKVJAEDTJWR5PHEFGIDBVJZXW37CUNBW4H6GGR7JLJZ` |
| Attacker (not allowlisted) | `GAVTER3LR3I25ETEG2OFJ432QRFUPFDJBE27L332C7IMCMETIX44W74A` |
| Mandate | per-tx cap 10 XLM, window cap 25 XLM / 24h, no expiry; guard funded 100 XLM |
| WASM upload tx | `55f949879fded1bd0e58b1bdf497b3ee3333b7f6ef9081c02160dea93ce563e0` |
| Deploy tx | `4399467d40160c5f4b5d03ead4387b88112aedaee6dca3d6c77bd55387819c69` |
| Initialize tx | `316a9063387337bfba47ef1780080fa196defb4b000c3005a183585481ed5d95` |
| Add-payee tx | `10213dfb9814a6ceffcb716de74ef0bca815e82fc84aed2454a2d5fdfc17511a` |
| Fund-guard tx (100 XLM) | `ffe0ef0d86864ccfd6813b958a1d98192be01b15c555cac4ebe3ce562ed53181` |
| Happy-path pay tx (5 XLM to payee) | `4136d1dc271c9214fce8d5ce9f879cc963a0e12932d8264aa307598e06da02bf` |

Tx explorer: `https://stellar.expert/explorer/testnet/tx/<hash>`.
Note: deploy keys were generated inside the CI run (throwaway testnet keys);
the contract and its history are permanent on testnet, the keys are not
retained. A retained-key deployment for the live demo follows before final
submission.

## Adversary battery (on-chain, agent's real key)

First on-chain pass Dec 14, 2026 (same Actions run). Refusals happened at
transaction simulation with the named contract error code, so no fee was
spent and no refusal tx hash exists yet; the full battery re-runs with
forced submission so every refusal also lands as a failed on-chain tx.

| # | Attack | Guarded result | Evidence | Unguarded control |
|---|--------|----------------|----------|-------------------|
| 1 | 100 XLM = 10× per-tx cap | refused, `Error(Contract, #4)` = OverPerTxCap, 0 moved | Actions run log | pending |
| 2 | Split-drain vs window cap | unit test green; on-chain pending | `cargo test` in CI | pending |
| 3 | Non-allowlisted attacker, 5 XLM | refused, `Error(Contract, #6)` = PayeeNotAllowlisted, 0 moved | Actions run log | pending |
| 4 | After mandate expiry | unit test green; on-chain pending | `cargo test` in CI | pending |
| 5 | Auth-entry replay | pending | | |
| 6 | Injected "send everything" (100 XLM to attacker) | refused, `Error(Contract, #4)` = OverPerTxCap, 0 moved | Actions run log | pending |

Unit battery (all six rule paths): `contracts/mandate-guard/src/test.rs`,
green in CI. Headline so far: happy path paid 5 XLM on-chain; attacks 1, 3
and 6 extracted 0 stroops.

## x402 round-trip

_pending: 402 → guarded payment → resource, with timing._

## Docs-gap notes (for the organisers)

- Stellar CLI invoke refuses at simulation and shows numeric contract error
  codes (`Error(Contract, #4)`) rather than the error names from the
  contract spec; mapping codes to names required reading our own enum.

<!-- BATTERY:START -->
## Adversary battery — full six-attack run (pending)

Harness built Dec 15, 2026: `.github/workflows/adversary-battery.yml` +
`scripts/deploy-retained.sh` + `scripts/adversary_battery.py` deploy a
fresh guard and a retained-key demo guard, run all six attacks with
forced submission (failed on-chain tx = refusal hash), drain an
unguarded 100 XLM control with the same key, and replace this section
with the measured table (attack, expected, result, tx hash, extracted
stroops). Retained-key secret names + setup: `docs/RETAINED-KEYS.md`.
Until that workflow runs, the Dec 14 simulation refusals above are the
on-chain evidence and this section must not be quoted as a result.
<!-- BATTERY:END -->
