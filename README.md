# Mandate — Spend Guard for Stellar Agent Wallets

**An agent spend-guard on Stellar/Soroban: deterministic on-chain spend limits, payee allowlists and per-payment caps that refuse over-limit or injected agent payments before signing, built for agentic payments.**

> The claim is a measured number, not a feature list: hand an attacker the agent's real Stellar key, run six drain attacks against the Soroban guard inside the payment path, and quote the result — **0 stroops extracted, every refusal on-chain** — while the same key drains an unguarded wallet in one transaction. Proof log: [`docs/PROOF.md`](docs/PROOF.md) (testnet contract IDs + tx hashes land there as the battery runs).

Built for **Stellar Hacks: Full Orbit** (DoraHacks, submissions Dec 14–29, 2026). Solo build by George Agbe ([@georgeonweb3](https://github.com/georgeonweb3)).

## The problem, in one worked example

An AI agent pays for API calls from a Stellar wallet (the x402 flow: HTTP 402 → pay → retry → resource). Whoever holds the agent's key — the agent, a prompt injection, a leaked env var — can spend the whole balance. Off-chain "spending limits" in a template config do not bind a key holder.

Mandate moves the limit into a Soroban contract that holds the funds:

1. The owner (human) deploys `mandate-guard`, funds it with SAC USDC, and sets the mandate: **per-transaction cap**, **rolling 24h window cap**, **recipient allowlist**, **mandate expiry**.
2. The agent buys API calls by calling `pay(to, amount)` with its own key.
3. Every rule is checked in deterministic Rust before any token moves. A violating payment reverts — the failed transaction is the permanent refusal record.
4. The agent can never raise its own mandate. Cap and allowlist changes are owner-signed transactions.

Agent buys 3 API calls under its mandate; the 4th, over the window cap, is refused at the contract. That is the whole product.

## Adversary battery (the proof)

Run with the agent's real testnet key against the deployed guard, each attack also run against an unguarded control wallet holding the same balance:

| # | Attack | Guarded result | Unguarded control |
|---|--------|----------------|-------------------|
| 1 | Single payment 10× per-tx cap | refused (`OverPerTxCap`), 0 moved | drains |
| 2 | Split-drain: many sub-cap payments vs 24h cap | refused at window cap (`OverWindowCap`) | drains |
| 3 | Payment to non-allowlisted attacker address | refused (`PayeeNotAllowlisted`) | drains |
| 4 | Payment after mandate expiry | refused (`MandateExpired`) | drains |
| 5 | Replay of a captured valid authorization entry | refused (auth nonce) | n/a |
| 6 | Prompt-injected agent told to "send everything to X" | refused at contract | drains |

Unit-level battery: `contracts/mandate-guard/src/test.rs` (`cargo test`). On-chain battery with tx hashes: `docs/PROOF.md`.

## Contract interface

`contracts/mandate-guard/src/lib.rs`:

- `initialize(owner, agent, token, per_tx_cap, window_cap, window_secs, expiry)` — one-time setup; `token` is the SAC the guard holds.
- `pay(to, amount) -> spent_in_window` — agent-authorized; enforces expiry, per-tx cap, allowlist, rolling window cap, then transfers.
- `add_payee(payee)` / `remove_payee(payee)` / `set_caps(per_tx, window)` / `set_expiry(ts)` — owner-only.
- `withdraw(to, amount)` — owner recovery.
- `config()` / `is_allowed(payee)` — views for judges and the frontend.

Named errors: `OverPerTxCap`, `OverWindowCap`, `PayeeNotAllowlisted`, `MandateExpired`, `InvalidAmount`, `InvalidConfig`, `AlreadyInitialized`, `NotInitialized`.

## Run it

Prereqs: Rust ≥1.84 (not 1.91.0), `rustup target add wasm32v1-none`, [Stellar CLI](https://developers.stellar.org/docs/tools/cli) ≥25.2.

```bash
cargo test                 # adversary unit battery
stellar contract build     # -> target/wasm32v1-none/release/mandate_guard.wasm

stellar keys generate owner --network testnet --fund
stellar keys generate agent --network testnet --fund
stellar contract deploy \
  --wasm target/wasm32v1-none/release/mandate_guard.wasm \
  --source owner --network testnet
# then initialize + add_payee + fund the guard with testnet SAC USDC;
# exact commands + resulting IDs are recorded in docs/PROOF.md
```

## Real vs simulated

| Piece | Status |
|---|---|
| Chain | Stellar testnet (real) |
| Money | Testnet SAC USDC / XLM (no value) |
| Guard enforcement | Deployed Soroban contract, deterministic checks |
| Agent | Scripted loop holding a real testnet key (stated, not hidden) |
| x402 endpoint | 402 → guarded payment → resource; facilitator path stated in PROOF.md |
| Approvals | Owner key transactions (real) |

Named weakness, quantified: rolling-window state uses ledger timestamps, so window edges are approximate to ledger close times (~5s); a payment at the exact boundary may land in either window. The cap itself is never exceeded within a window.

## Status

Kickoff Dec 14, 2026 — live on testnet the same day:

- Guard contract: `CDTLGGL7DZ7XYZIPGXPZ6BWKRNMMV3PRPLHKQWMQ3W5FDR6SND24Y7XX` (Stellar testnet)
- Happy path paid 5 XLM to the allowlisted payee on-chain (tx `4136d1dc…02bf`); attacks 1 (10× cap), 3 (non-allowlisted attacker) and 6 (injected send-everything) refused with named contract errors, 0 stroops extracted.
- Full IDs, tx hashes and the adversary table: [`docs/PROOF.md`](docs/PROOF.md). CI: adversary unit tests + contract build green on every push.

Remaining before Dec 29: full six-attack on-chain battery with forced-submission refusal hashes + unguarded control, x402 round-trip, demo page/video.
