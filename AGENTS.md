# How to run

Mandate is a Soroban spend guard for AI agent wallets on Stellar. One command
to demo the core claim (adversary unit battery):

```bash
cargo test
```

Full testnet demo (deploy with `__constructor` mandate args + happy path + attacks 1/3/6):

```bash
bash scripts/deploy-testnet.sh
```

Prereqs: Rust >= 1.84 (not 1.91.0), `rustup target add wasm32v1-none`,
Stellar CLI >= 25.2. No environment variables or secrets are required;
the deploy script generates throwaway testnet keys and funds them via
Friendbot. Testnet only — never point it at mainnet keys.

Full six-attack battery with forced-submission refusal hashes +
unguarded control (retained testnet keys from env/Actions secrets,
see `docs/RETAINED-KEYS.md`):

```bash
python3 scripts/adversary_battery.py --dry-run   # offline plan + sample table
bash scripts/deploy-retained.sh                  # deploy guard + demo guard
python3 scripts/adversary_battery.py             # live testnet battery
# or: GitHub Actions -> "Adversary battery (testnet, retained keys)"
```

Layout: `contracts/mandate-guard/` (contract + tests), `scripts/`
(deploy/adversary), `docs/PROOF.md` (contract IDs + tx hashes as they land).
