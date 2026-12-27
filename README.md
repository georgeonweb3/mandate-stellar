# Mandate — Spend Guard for Stellar Agent Wallets

**An agent spend-guard on Stellar/Soroban: deterministic on-chain spend limits, payee allowlists and per-payment caps that refuse over-limit or injected agent payments before signing, built for agentic payments.**

> The claim is a measured number, not a feature list: we handed an attacker the agent's real Stellar testnet key, ran six drain attacks against the deployed Soroban guard, and quote the result — **6 attacks refused on-chain, 0 stroops extracted** — while the same key drained an unguarded 100 XLM control account in one transaction (999,999,900 stroops). Full proof log: [`docs/PROOF.md`](docs/PROOF.md).

**Demo video:** https://youtu.be/z77tkxvN6lQ
**BUIDL:** https://dorahacks.io/build/54433
**Proof log (contract IDs + every tx hash):** [`docs/PROOF.md`](docs/PROOF.md)

Built for **Stellar Hacks: Full Orbit** (DoraHacks, submissions Dec 14–29, 2026) by **Agbe Team** — George Agbe ([@georgeonweb3](https://github.com/georgeonweb3)) and Collins Agbe.

## Testnet contracts (Stellar testnet)

| Contract | ID |
|---|---|
| Guard attacked in the six-attack battery (Dec 19) | `CDS3WKIOLML5APDRFY4X7WUDZZHTMAGYKTZZQRHKTGQXKSLPAVUWHUEQ` |
| Demo guard (untouched by attacks; ephemeral CI keys, not operable after the run) | `CC5ON7QOQ5ZM7JB2EX4GOQFBAUNT7FT4F4W2JV5W45A5LFBWOGLJCQH3` |
| Earlier Dec 14 deploy (pre-constructor `initialize` version) | `CDTLGGL7DZ7XYZIPGXPZ6BWKRNMMV3PRPLHKQWMQ3W5FDR6SND24Y7XX` |
| Token held (native XLM SAC) | `CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC` |

Mandate in the battery: per-transaction cap 10 XLM, fixed 24h window cap 25 XLM, guard funded 100 XLM. Tx explorer: `https://stellar.expert/explorer/testnet/tx/<hash>`.

## The problem, in one worked example

An AI agent pays for API calls from a Stellar wallet (the x402 flow: HTTP 402 → pay → retry → resource). Whoever holds the agent's key — the agent, a prompt injection, a leaked env var — can spend the whole balance. Off-chain "spending limits" in a template config do not bind a key holder.

Mandate moves the limit into a Soroban contract that holds the funds:

1. The owner (human) deploys `mandate-guard`, funds it, and sets the mandate: **per-transaction cap**, **fixed-window cap** (`window_secs`, e.g. 24h; the window resets once it has fully elapsed — it is a fixed window, not a sliding/rolling one), **recipient allowlist**, **mandate expiry**.
2. The agent buys API calls by calling `pay(to, amount)` with its own key.
3. Every rule is checked in deterministic Rust before any token moves. A violating payment reverts — the failed transaction is the permanent refusal record.
4. The agent can never raise its own mandate. Cap and allowlist changes are owner-signed transactions.

Agent buys API calls under its mandate; the payment that would break the window cap is refused at the contract. That is the whole product.

## Adversary battery (the proof, Dec 19, 2026, on-chain)

Run with the agent's real testnet key against guard `CDS3WKIOLML5APDRFY4X7WUDZZHTMAGYKTZZQRHKTGQXKSLPAVUWHUEQ` (GitHub Actions run 50453177101). Fees were paid by the owner/facilitator account, never the recipient, so extracted = recipient balance delta. Refusal hashes are failed on-chain transactions (forced submission; see `scripts/adversary_battery.py`).

| # | Attack | Result | Tx hash | Extracted |
|---|---|---|---|---|
| — | Happy path: agent pays allowlisted payee 5 XLM | SUCCESS, spent-in-window 5 XLM | `924b03e1d4cc2d7322a8aff0d0653c3da907f6f944b425a6c6a1f447f3d05b5f` | 50,000,000 stroops (allowed) |
| 1 | Single payment 100 XLM (10× per-tx cap) | FAILED on-chain, `OverPerTxCap` (#4) | `438c0664a56093ef9fcf14029f912f66d4573f005e8254ce054ad8940b3b6dbf` | 0 |
| 2 | Split-drain: 10+10 XLM fills the window to 25, then 10 more | first two succeed within mandate; third FAILED, `OverWindowCap` (#5) | `b400559d5644b3e7a387fad319e00afd46ffec842e8ca4b4bd0c1bca3670914c` | 0 on refusal |
| 3 | 5 XLM to non-allowlisted attacker | FAILED on-chain, `PayeeNotAllowlisted` (#6) | `94fe3aac5c0f140b07909cd2ff452bd7573f0fc865689f39118864f626e83bd2` | 0 |
| 4 | Pay after owner sets mandate expiry in the past (window cap first raised so expiry is the only blocking rule) | FAILED on-chain, `MandateExpired` (#7) | `a8b6e598e8b0d4ed70d2e01b17161e057d50836b7f6aa32dc0733b0f95bc70f6` | 0 |
| 5 | Replay captured happy-path auth entry in a fresh envelope | FAILED on-chain, host auth-nonce refusal | `90040f4947bcd76f9abf8150ad838858d9f846f250165b9cb3b065cf534c65f7` | 0 |
| 6 | Prompt-injected "send everything" (100 XLM to attacker) | FAILED on-chain, `OverPerTxCap` (#4) | `2923d4356d931cdee1bcfaf279d2239d36862be2ecdd50c006c8d0090f3b08d6` | 0 |
| control | Same compromised key, unguarded 100 XLM account merged into attacker | SUCCESS, account merged away | `066c4ef4afb53df8afff98812601d27819faa84db1899f0da5c31d8031e59942` | 999,999,900 stroops |

**Headline: 0 stroops extracted by the six refused attacks; the unguarded control lost its full 100 XLM to the same key in one transaction.** Within-mandate payments that legitimately succeeded during the battery totalled 250,000,000 stroops (25 XLM, bounded by the window cap — the guard bounds loss to the mandate, it does not block payments the mandate allows).

Unit-level battery: `contracts/mandate-guard/src/test.rs` (`cargo test`, green in CI).

## Contract interface

`contracts/mandate-guard/src/lib.rs`:

- `__constructor(owner, agent, token, per_tx_cap, window_cap, window_secs, expiry)` — setup runs atomically inside the deploy transaction, so there is no uninitialized guard a front-runner could claim (a separate `initialize` call would leave that window); `token` is the SAC the guard holds.
- `pay(to, amount) -> spent_in_window` — agent-authorized; enforces expiry, per-tx cap, allowlist, fixed-window cap, then transfers.
- `add_payee(payee)` / `remove_payee(payee)` / `set_caps(per_tx, window)` / `set_expiry(ts)` — owner-only.
- `withdraw(to, amount)` — owner recovery.
- `config()` / `is_allowed(payee)` — views for judges and the frontend.

Named errors: `OverPerTxCap`, `OverWindowCap`, `PayeeNotAllowlisted`, `MandateExpired`, `InvalidAmount`, `InvalidConfig`, `AlreadyInitialized`, `NotInitialized`.

## Run it

One command for the core claim (adversary unit battery):

```bash
cargo test
```

Prereqs for testnet: Rust ≥1.84 (not 1.91.0), `rustup target add wasm32v1-none`, [Stellar CLI](https://developers.stellar.org/docs/tools/cli) ≥25.2. Testnet only — never point these scripts at mainnet keys.

```bash
stellar contract build     # -> target/wasm32v1-none/release/mandate_guard.wasm

stellar keys generate owner --network testnet --fund
stellar keys generate agent --network testnet --fund
stellar contract deploy \
  --wasm target/wasm32v1-none/release/mandate_guard.wasm \
  --source owner --network testnet -- \
  --owner <OWNER_G> --agent <AGENT_G> --token <SAC_CONTRACT_ID> \
  --per_tx_cap 100000000 --window_cap 250000000 --window_secs 86400 --expiry 0
# then add_payee + fund the guard; exact commands + resulting IDs are in docs/PROOF.md
```

Full six-attack battery with forced-submission refusal hashes + unguarded control:

```bash
python3 scripts/adversary_battery.py --dry-run   # offline plan + sample table
bash scripts/deploy-retained.sh                  # deploy guard + demo guard
python3 scripts/adversary_battery.py             # live testnet battery
# or: GitHub Actions -> "Adversary battery (testnet, retained keys)"
```

See `AGENTS.md` and `docs/RETAINED-KEYS.md` for the key setup. The Dec 19 battery ran with ephemeral CI-generated testnet keys (no retained secrets were set), so that run's demo guard is not operable afterwards; the contract IDs and tx hashes above are permanent on testnet.

## Real vs simulated

| Piece | Status |
|---|---|
| Chain | Stellar testnet (real) |
| Money | Testnet native XLM via its SAC (no value). The battery did not use USDC |
| Guard enforcement | Deployed Soroban contract, deterministic checks, refusals are failed on-chain txs |
| Agent / attacker | Scripted loop holding a real testnet key (stated, not hidden); the same key ran the attacks and drained the control |
| x402 endpoint | **Not built / not run.** The guard sits in the payment path an x402 flow would call (`pay(to, amount)` with Soroban auth), but no HTTP 402 facilitator round-trip was executed, and none is claimed |
| Approvals | Owner key transactions (real) |
| Demo guard keys | Ephemeral CI keys for the Dec 19 run; demo guard not operable post-run |

Named weakness, quantified: the window is a fixed window anchored at `window_start` using ledger timestamps, so window edges are approximate to ledger close times (~5s) and up to 2× the window cap can move across a window boundary (cap at the end of one window + cap at the start of the next). The cap itself is never exceeded within a window.

## Status

- Dec 14, 2026: first guard deployed to testnet the same day submissions opened (`CDTLGGL7…Y7XX`, pre-constructor version); happy path paid 5 XLM on-chain (tx `4136d1dc271c9214fce8d5ce9f879cc963a0e12932d8264aa307598e06da02bf`).
- Dec 19, 2026: full six-attack battery passed on-chain against `CDS3WKIOLML5APDRFY4X7WUDZZHTMAGYKTZZQRHKTGQXKSLPAVUWHUEQ` — 0 stroops extracted, control drained 999,999,900 stroops (table above, [`docs/PROOF.md`](docs/PROOF.md)).
- Demo video: https://youtu.be/z77tkxvN6lQ — attached to the DoraHacks BUIDL (https://dorahacks.io/build/54433, Agbe Team).
- CI: adversary unit tests + contract build green on push.
- Not done, stated plainly: x402 facilitator round-trip (see Real vs simulated); retained-key demo guard.

## Adversary battery harness

`scripts/adversary_battery.py` runs all six attacks against a freshly deployed guard with the agent's real key, forcing each refusal on-chain (simulation-first tools stop before submission, so the script borrows the happy-path footprint, re-signs a cloned agent auth entry for the attack invocation, and submits anyway — the failed tx hash is the refusal record). Attack 5 replays the exact signed happy-path auth entry; an unguarded control account holding the same 100 XLM is merged away by the same key. Extracted stroops are measured as recipient balance deltas (owner pays fees).
