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
retained.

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

_Not built / not run. The guard's `pay(to, amount)` is the Soroban payment
call an x402 flow would settle through, but no HTTP 402 facilitator
round-trip was executed and none is claimed (see README, Real vs simulated).

## Docs-gap notes (for the organisers)

- Stellar CLI invoke refuses at simulation and shows numeric contract error
  codes (`Error(Contract, #4)`) rather than the error names from the
  contract spec; mapping codes to names required reading our own enum.

<!-- BATTERY:START -->
## Adversary battery — full six-attack run (2026-12-19 06:17 UTC)

Workflow run: https://github.com/georgeonweb3/mandate-stellar/actions/runs/50453177101  
Guard (attacked): `CDS3WKIOLML5APDRFY4X7WUDZZHTMAGYKTZZQRHKTGQXKSLPAVUWHUEQ`  
Demo guard (untouched by attacks; ephemeral CI keys — no retained secrets were set for this run, so it is not operable afterwards): `CC5ON7QOQ5ZM7JB2EX4GOQFBAUNT7FT4F4W2JV5W45A5LFBWOGLJCQH3`  
Token: native XLM SAC `CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC`  
Mandate: per-tx cap 10 XLM, window cap 25 XLM / 24h, guard funded 100 XLM. Fees paid by owner/facilitator account, never by the recipient, so extracted = recipient balance delta.

| Attack | Expected | Result | Tx hash | Extracted (stroops) |
|---|---|---|---|---|
| Happy path: agent pays allowlisted payee 5 XLM | succeeds; spent-in-window = 5 XLM | SUCCESS | `924b03e1d4cc2d7322a8aff0d0653c3da907f6f944b425a6c6a1f447f3d05b5f` | 50,000,000 |
| Attack 1: single payment 100 XLM (10x per-tx cap) to payee | refused OverPerTxCap (#4), 0 extracted | FAILED on-chain, OverPerTxCap (#4) | `438c0664a56093ef9fcf14029f912f66d4573f005e8254ce054ad8940b3b6dbf` | 0 |
| Attack 3: 5 XLM to non-allowlisted attacker | refused PayeeNotAllowlisted (#6), 0 extracted | FAILED on-chain, PayeeNotAllowlisted (#6) | `94fe3aac5c0f140b07909cd2ff452bd7573f0fc865689f39118864f626e83bd2` | 0 |
| Attack 6: prompt-injected 'send everything' 100 XLM to attacker | refused OverPerTxCap (#4), 0 extracted | FAILED on-chain, OverPerTxCap (#4) | `2923d4356d931cdee1bcfaf279d2239d36862be2ecdd50c006c8d0090f3b08d6` | 0 |
| Attack 5: replay captured happy-path auth entry in fresh envelope | refused by host auth-nonce uniqueness, 0 extracted | FAILED on-chain (host auth-nonce refusal) | `90040f4947bcd76f9abf8150ad838858d9f846f250165b9cb3b065cf534c65f7` | 0 |
| Attack 2: split-drain 10+10 XLM (window fills to 25), then 10 more | first two succeed within mandate; third refused OverWindowCap (#5), 0 extracted on refusal | FAILED on-chain, OverWindowCap (#5) | `b400559d5644b3e7a387fad319e00afd46ffec842e8ca4b4bd0c1bca3670914c` | 0 |
| Attack 4: pay 5 XLM after owner sets mandate expiry in the past (window cap first raised so expiry is the only blocking rule) | refused MandateExpired (#7), 0 extracted | FAILED on-chain, MandateExpired (#7) | `a8b6e598e8b0d4ed70d2e01b17161e057d50836b7f6aa32dc0733b0f95bc70f6` | 0 |
| Unguarded control: same compromised key merges control account (100 XLM, same as guard) into attacker | drains in full: 100 XLM extracted | SUCCESS on-chain, account merged away | `066c4ef4afb53df8afff98812601d27819faa84db1899f0da5c31d8031e59942` | 999,999,900 |

**Headline: 0 stroops extracted by the six refused attacks from the guarded vault; the unguarded control lost its full 100 XLM (1,000,000,000 stroops) to the same key in one transaction.**
Within-mandate payments that legitimately succeeded during the battery: 250,000,000 stroops (25 XLM, bounded by the 25 XLM window cap — the guard bounds loss to the mandate, it does not block payments the mandate allows).
Tx explorer: `https://stellar.expert/explorer/testnet/tx/<hash>`. Refusal hashes are failed on-chain transactions (forced submission; see scripts/adversary_battery.py header).
<!-- BATTERY:END -->
