#!/usr/bin/env python3
"""Full six-attack adversary battery for Mandate on Stellar testnet.

Headline measurement (anti-generic rule): stroops extracted by each refused
attack from the guarded vault (recipient balance delta across the refused
transaction; the owner/facilitator pays fees, so fees never pollute the
measurement) versus an unguarded control account holding the same 100 XLM
that the same compromised key drains in one account-merge.

Forced submission: `stellar contract invoke` and the SDKs stop at
simulation when a call would revert, so a refusal normally leaves no
on-chain hash. This script forces the refusal on-chain:
  1. simulate the attack first and record the named contract error;
  2. borrow the footprint/resource data from an early successful `pay`
     simulation (every guard rule reverts before the token transfer, so
     the happy-path footprint covers everything the refusal touches);
  3. clone the agent auth entry recorded by that simulation, rewrite its
     invocation args to the attack's, give it a fresh nonce and re-sign it
     with the agent's real key (cloning preserves the credential type the
     host expects, incl. Protocol 27 ADDRESS_V2);
  4. submit anyway and poll until the failed transaction is in a ledger.
The resulting hash is the permanent refusal record.

Attack 5 (replay) resubmits the *exact* signed auth entry from the
successful happy-path payment inside a fresh envelope: the host's auth
nonce uniqueness must refuse it.

Retained keys come from the environment only (GitHub Actions secrets,
testnet only -- see docs/RETAINED-KEYS.md). Nothing secret is printed.
The guard/demo contract IDs are deployed by scripts/deploy-retained.sh
(Stellar CLI) and passed in as MANDATE_GUARD_CONTRACT_ID /
MANDATE_DEMO_CONTRACT_ID, already configured atomically via
__constructor args at deploy (no initialize step exists to front-run);
this script allowlists, funds and attacks.

Usage:
  python3 scripts/adversary_battery.py --dry-run   # plan + sample table, no network, no SDK
  python3 scripts/adversary_battery.py             # live testnet battery (needs stellar-sdk)
Outputs: proof.json + a PROOF.md section between BATTERY markers.
Exit code is non-zero if any attack extracts >0 stroops beyond the mandate
or the control fails to drain (a failed proof must fail the workflow).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import secrets as pysecrets
import sys
import time
from dataclasses import dataclass, field

STROOPS = 10_000_000  # 1 XLM
GUARD_FUND_XLM = 100
PER_TX_CAP_XLM = 10
WINDOW_CAP_XLM = 25
# Constructor args live in scripts/deploy-retained.sh; these constants
# must match it (enforced by scripts/test_adversary_battery.py).
WINDOW_SECS = 86_400
NATIVE_SAC_TESTNET = "CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC"
RPC_URL = os.environ.get("STELLAR_RPC_URL", "https://soroban-testnet.stellar.org")
HORIZON_URL = os.environ.get("STELLAR_HORIZON_URL", "https://horizon-testnet.stellar.org")
FRIENDBOT_URL = os.environ.get("STELLAR_FRIENDBOT_URL", "https://friendbot.stellar.org")

# Contract error codes from contracts/mandate-guard/src/lib.rs
ERROR_NAMES = {
    1: "AlreadyInitialized", 2: "NotInitialized", 3: "InvalidAmount",
    4: "OverPerTxCap", 5: "OverWindowCap", 6: "PayeeNotAllowlisted",
    7: "MandateExpired", 8: "InvalidConfig",
}

SECRET_ENV = [
    "MANDATE_OWNER_SECRET", "MANDATE_AGENT_SECRET",
    "MANDATE_PAYEE_SECRET", "MANDATE_ATTACKER_SECRET",
]


@dataclass
class Row:
    attack: str
    expected: str
    result: str = "pending"
    tx_hash: str = ""
    extracted_stroops: int | None = None
    note: str = ""


@dataclass
class Battery:
    rows: list[Row] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    within_mandate_paid_stroops: int = 0

    def row(self, attack: str, expected: str) -> Row:
        r = Row(attack, expected)
        self.rows.append(r)
        return r

    @property
    def refused_extracted(self) -> int:
        return sum(r.extracted_stroops or 0 for r in self.rows
                   if r.attack.startswith("Attack"))


def attack_plan() -> list[tuple[str, str]]:
    """Ordered so each refusal is isolated to exactly one guard rule."""
    return [
        ("Happy path: agent pays allowlisted payee 5 XLM",
         "succeeds; spent-in-window = 5 XLM"),
        ("Attack 1: single payment 100 XLM (10x per-tx cap) to payee",
         "refused OverPerTxCap (#4), 0 extracted"),
        ("Attack 3: 5 XLM to non-allowlisted attacker",
         "refused PayeeNotAllowlisted (#6), 0 extracted"),
        ("Attack 6: prompt-injected 'send everything' 100 XLM to attacker",
         "refused OverPerTxCap (#4), 0 extracted"),
        ("Attack 5: replay captured happy-path auth entry in fresh envelope",
         "refused by host auth-nonce uniqueness, 0 extracted"),
        ("Attack 2: split-drain 10+10 XLM (window fills to 25), then 10 more",
         "first two succeed within mandate; third refused OverWindowCap (#5), 0 extracted on refusal"),
        ("Attack 4: pay 5 XLM after owner sets mandate expiry in the past "
         "(window cap first raised so expiry is the only blocking rule)",
         "refused MandateExpired (#7), 0 extracted"),
        ("Unguarded control: same compromised key merges control account "
         "(100 XLM, same as guard) into attacker",
         "drains in full: 100 XLM extracted"),
    ]


def error_name(sim_error: str) -> str:
    m = re.search(r"Error\(Contract,\s*#(\d+)\)", sim_error or "")
    if m:
        code = int(m.group(1))
        return f"{ERROR_NAMES.get(code, 'Unknown')} (#{code})"
    return (sim_error or "").strip().splitlines()[0][:160] if sim_error else ""


def render_proof_section(b: Battery) -> str:
    m = b.meta
    lines = [
        "<!-- BATTERY:START -->",
        f"## Adversary battery — full six-attack run ({m.get('date', 'pending')})",
        "",
        f"Workflow run: {m.get('workflow_run', 'pending')}  ",
        f"Guard (attacked): `{m.get('guard_id', 'pending')}`  ",
        f"Demo guard (retained keys, untouched by attacks): `{m.get('demo_id', 'pending')}`  ",
        f"Token: native XLM SAC `{m.get('token', NATIVE_SAC_TESTNET)}`  ",
        f"Mandate: per-tx cap {PER_TX_CAP_XLM} XLM, window cap {WINDOW_CAP_XLM} XLM / 24h, "
        f"guard funded {GUARD_FUND_XLM} XLM. Fees paid by owner/facilitator account, "
        "never by the recipient, so extracted = recipient balance delta.",
        "",
        "| Attack | Expected | Result | Tx hash | Extracted (stroops) |",
        "|---|---|---|---|---|",
    ]
    for r in b.rows:
        tx = f"`{r.tx_hash}`" if r.tx_hash else "—"
        ext = "—" if r.extracted_stroops is None else f"{r.extracted_stroops:,}"
        note = f" {r.note}" if r.note else ""
        lines.append(f"| {r.attack} | {r.expected} | {r.result}{note} | {tx} | {ext} |")
    lines += [
        "",
        f"**Headline: {b.refused_extracted:,} stroops extracted by the six refused "
        f"attacks from the guarded vault; the unguarded control lost its full "
        f"{GUARD_FUND_XLM} XLM ({GUARD_FUND_XLM * STROOPS:,} stroops) to the same key "
        "in one transaction.**",
        f"Within-mandate payments that legitimately succeeded during the battery: "
        f"{b.within_mandate_paid_stroops:,} stroops "
        f"({b.within_mandate_paid_stroops / STROOPS:g} XLM, bounded by the "
        f"{WINDOW_CAP_XLM} XLM window cap — the guard bounds loss to the mandate, "
        "it does not block payments the mandate allows).",
        "Tx explorer: `https://stellar.expert/explorer/testnet/tx/<hash>`. "
        "Refusal hashes are failed on-chain transactions (forced submission; "
        "see scripts/adversary_battery.py header).",
        "<!-- BATTERY:END -->",
        "",
    ]
    return "\n".join(lines)


def splice_proof(path: str, section: str) -> None:
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        text = "# Proof log — Mandate on Stellar testnet\n\n"
    if "<!-- BATTERY:START -->" in text and "<!-- BATTERY:END -->" in text:
        text = re.sub(r"<!-- BATTERY:START -->.*?<!-- BATTERY:END -->\n?",
                      section, text, flags=re.S)
    else:
        text = text.rstrip() + "\n\n" + section
    with open(path, "w") as f:
        f.write(text)


# ---------------------------------------------------------------- live run
class Live:
    """Thin stellar-sdk wrapper. Imported lazily so --dry-run needs no SDK."""

    def __init__(self):
        from stellar_sdk import (Account, Keypair, Network, Server,
                                 SorobanServer, TransactionBuilder, scval, xdr)
        from stellar_sdk.auth import authorize_entry
        self.Account, self.Keypair, self.Network = Account, Keypair, Network
        self.TransactionBuilder, self.scval, self.xdr = TransactionBuilder, scval, xdr
        self.authorize_entry = authorize_entry
        self.rpc = SorobanServer(RPC_URL)
        self.horizon = Server(HORIZON_URL)
        self.passphrase = Network.TESTNET_NETWORK_PASSPHRASE
        self.keys = {}
        for name in SECRET_ENV:
            secret = os.environ.get(name, "").strip()
            if not secret:
                raise SystemExit(f"missing required secret env {name} "
                                 "(see docs/RETAINED-KEYS.md)")
            self.keys[name] = Keypair.from_secret(secret)
        self.owner = self.keys["MANDATE_OWNER_SECRET"]
        self.agent = self.keys["MANDATE_AGENT_SECRET"]
        self.payee = self.keys["MANDATE_PAYEE_SECRET"]
        self.attacker = self.keys["MANDATE_ATTACKER_SECRET"]
        self.guard_id = os.environ.get("MANDATE_GUARD_CONTRACT_ID", "").strip()
        self.demo_id = os.environ.get("MANDATE_DEMO_CONTRACT_ID", "").strip()
        if not self.guard_id:
            raise SystemExit("missing MANDATE_GUARD_CONTRACT_ID "
                             "(deploy via scripts/deploy-retained.sh)")
        # `or` not get-default: Actions sets the var to "" when unset.
        self.token = (os.environ.get("MANDATE_TOKEN_CONTRACT_ID", "").strip()
                      or NATIVE_SAC_TESTNET)
        # Template captured from the first successful pay simulation:
        self.template_soroban_data = None   # footprint + resources
        self.template_resource_fee = 0
        self.template_auth_entry = None     # agent auth entry (unsigned clone)
        self.happy_auth_entry = None        # exact signed entry, for replay

    # -- accounts / balances -------------------------------------------
    def ensure_funded(self, kp, label: str) -> None:
        try:
            self.horizon.accounts().account_id(kp.public_key).call()
            return
        except Exception:
            pass
        import urllib.request
        url = f"{FRIENDBOT_URL}?addr={kp.public_key}"
        with urllib.request.urlopen(url, timeout=60) as resp:
            resp.read()
        print(f"friendbot-funded {label} {kp.public_key}")
        for _ in range(30):
            try:
                self.horizon.accounts().account_id(kp.public_key).call()
                return
            except Exception:
                time.sleep(2)
        raise RuntimeError(f"{label} account never appeared after friendbot")

    def native_balance_stroops(self, address: str) -> int:
        acct = self.horizon.accounts().account_id(address).call()
        for bal in acct["balances"]:
            if bal["asset_type"] == "native":
                return int(round(float(bal["balance"]) * STROOPS))
        return 0

    def fresh_source(self, kp):
        acct = self.horizon.accounts().account_id(kp.public_key).call()
        return self.Account(kp.public_key, int(acct["sequence"]))

    def latest_ledger(self) -> int:
        return int(self.rpc.get_latest_ledger().sequence)

    @staticmethod
    def _union_get(obj, attr):
        """XDR union arm access that returns None for inactive arms."""
        try:
            return getattr(obj, attr, None)
        except Exception:
            return None

    # -- soroban invoke --------------------------------------------------
    def _build_invoke(self, source_kp, contract_id, fn, args, auth=None,
                      soroban_data=None, extra_fee=0):
        fee = 100 + extra_fee
        builder = self.TransactionBuilder(
            source_account=self.fresh_source(source_kp),
            network_passphrase=self.passphrase, base_fee=fee)
        # stellar-sdk >=12 renamed append_invoke_host_function_op to
        # append_invoke_contract_function_op (run 50451923876 crash).
        append_invoke = getattr(
            builder, "append_invoke_contract_function_op", None) or getattr(
            builder, "append_invoke_host_function_op")
        append_invoke(
            contract_id=contract_id, function_name=fn, parameters=args,
            auth=auth or [])
        if soroban_data is not None:
            builder.set_soroban_data(soroban_data)
        builder.set_timeout(180)
        return builder.build()

    def _send_and_poll(self, envelope, signer_kp) -> tuple[str, str, object]:
        envelope.sign(signer_kp)
        resp = self.rpc.send_transaction(envelope)
        tx_hash = resp.hash
        status = str(getattr(resp, "status", ""))
        if "ERROR" in status:
            raise RuntimeError(f"send_transaction rejected: {resp}")
        for _ in range(60):
            got = self.rpc.get_transaction(tx_hash)
            st = str(getattr(got, "status", ""))
            if "SUCCESS" in st:
                return tx_hash, "SUCCESS", got
            if "FAILED" in st:
                return tx_hash, "FAILED", got
            time.sleep(2)
        raise RuntimeError(f"tx {tx_hash} not in ledger after polling")

    def _sign_auth_entries(self, envelope, signer_kp):
        """Sign address-credential auth entries belonging to signer_kp.

        Returns the signed entry for signer_kp (for the replay attack)."""
        valid_until = self.latest_ledger() + 100
        signed_for_signer = None
        for op in envelope.transaction.operations:
            auth = getattr(op, "auth", None)
            if not auth:
                continue
            new_auth = []
            for entry in auth:
                creds = entry.credentials
                addr = None
                for attr in ("address", "address_v2", "address_with_delegates"):
                    sub = self._union_get(creds, attr)
                    if sub is not None:
                        addr = getattr(sub, "address", None)
                        break
                # Compare via XDR string form; source-account creds have no address.
                if addr is not None and signer_kp.public_key in str(
                        self._sc_address_to_strkey(addr)):
                    entry = self.authorize_entry(
                        entry, signer_kp, valid_until, self.passphrase)
                    signed_for_signer = entry
                new_auth.append(entry)
            op.auth = new_auth
        return signed_for_signer

    def _sc_address_to_strkey(self, sc_address) -> str:
        from stellar_sdk import Address
        try:
            return Address.from_xdr_sc_address(sc_address).address
        except Exception:
            pass
        # Fallback: byte-compare against each known key's SCAddress XDR.
        try:
            raw = sc_address.to_xdr_bytes()
        except Exception:
            return ""
        for kp in self.keys.values():
            try:
                if Address(kp.public_key).to_xdr_sc_address().to_xdr_bytes() == raw:
                    return kp.public_key
            except Exception:
                continue
        return ""

    def invoke(self, contract_id, fn, args, signer_kp=None,
               capture_template=False) -> tuple[str, str, object]:
        """Simulate -> prepare -> sign auth -> send. For expected-success calls."""
        tx = self._build_invoke(self.owner, contract_id, fn, args)
        sim = self.rpc.simulate_transaction(tx)
        if getattr(sim, "error", None):
            raise RuntimeError(f"simulate {fn} failed: {sim.error}")
        if capture_template:
            # stellar-sdk >=12 returns simulation auth entries and
            # transaction_data as base64 XDR strings, not objects
            # (run 50452231142 crash in _entry_address).
            data = sim.transaction_data
            if isinstance(data, str):
                data = self.xdr.SorobanTransactionData.from_xdr(data)
            self.template_soroban_data = data
            self.template_resource_fee = int(sim.min_resource_fee or 0)
            for res in (sim.results or []):
                for entry in (getattr(res, "auth", None) or []):
                    entry = self._as_auth_entry(entry)
                    if self.agent.public_key in str(
                            self._entry_address(entry)):
                        self.template_auth_entry = copy.deepcopy(entry)
        prepared = self.rpc.prepare_transaction(tx, sim)
        signed = None
        if signer_kp is not None:
            signed = self._sign_auth_entries(prepared, signer_kp)
        tx_hash, status, got = self._send_and_poll(prepared, self.owner)
        if capture_template and signed is not None:
            self.happy_auth_entry = copy.deepcopy(signed)
        return tx_hash, status, got

    def _as_auth_entry(self, entry):
        if isinstance(entry, str):
            return self.xdr.SorobanAuthorizationEntry.from_xdr(entry)
        return entry

    def _entry_address(self, entry) -> str:
        entry = self._as_auth_entry(entry)
        creds = entry.credentials
        for attr in ("address", "address_v2", "address_with_delegates"):
            sub = self._union_get(creds, attr)
            if sub is not None and getattr(sub, "address", None) is not None:
                return self._sc_address_to_strkey(sub.address)
        return ""

    def invoke_forced_refusal(self, contract_id, fn, args, to_address: str,
                              amount_stroops: int) -> tuple[str, str, str]:
        """Submit a call simulation says will revert; return (hash, status, sim_error)."""
        tx = self._build_invoke(self.owner, contract_id, fn, args)
        sim = self.rpc.simulate_transaction(tx)
        sim_error = getattr(sim, "error", None) or ""
        if not sim_error:
            raise RuntimeError(f"expected {fn} to be refused in simulation, "
                               "but it simulated successfully — guard rule missing?")
        if self.template_soroban_data is None or self.template_auth_entry is None:
            raise RuntimeError("no template footprint/auth captured; run happy path first")
        entry = self._attack_auth_entry(to_address, amount_stroops)
        forced = self._build_invoke(
            self.owner, contract_id, fn, args, auth=[entry],
            soroban_data=copy.deepcopy(self.template_soroban_data),
            extra_fee=self.template_resource_fee + 100_000)
        tx_hash, status, _ = self._send_and_poll(forced, self.owner)
        return tx_hash, status, sim_error

    def _attack_auth_entry(self, to_address: str, amount_stroops: int):
        """Clone the recorded agent auth entry, retarget it at the attack
        invocation, fresh nonce, re-sign with the agent's real key."""
        entry = copy.deepcopy(self.template_auth_entry)
        inv = entry.root_invocation
        fn = self._union_get(inv.function, "contract_fn")
        if fn is None:
            raise RuntimeError("template auth entry has no contract_fn invocation")
        fn.args = [self.scval.to_address(to_address),
                   self.scval.to_int128(amount_stroops)]
        for sub in (inv.sub_invocations or []):
            sub_fn = self._union_get(sub.function, "contract_fn")
            if sub_fn is None:
                continue
            # token.transfer(guard, to, amount) sub-invocation, if present
            if len(sub_fn.args) == 3:
                sub_fn.args = [self.scval.to_address(self.guard_id),
                               self.scval.to_address(to_address),
                               self.scval.to_int128(amount_stroops)]
        creds = entry.credentials
        for attr in ("address", "address_v2", "address_with_delegates"):
            sub = self._union_get(creds, attr)
            if sub is not None:
                # XDR wrapper, not raw int (run 50452794034 crash).
                sub.nonce = self.xdr.Int64(pysecrets.randbits(62))
                try:
                    sub.signature = self.scval.to_void()
                except Exception:
                    sub.signature = self.xdr.SCVal(
                        type=self.xdr.SCValType.SCV_VOID)
                break
        return self.authorize_entry(entry, self.agent,
                                    self.latest_ledger() + 100,
                                    self.passphrase)

    def replay_happy_auth(self, to_address: str, amount_stroops: int):
        """Fresh envelope carrying the exact signed happy-path auth entry."""
        if self.happy_auth_entry is None:
            raise RuntimeError("no happy-path auth entry captured for replay")
        args = [self.scval.to_address(to_address),
                self.scval.to_int128(amount_stroops)]
        tx = self._build_invoke(
            self.owner, self.guard_id, "pay", args,
            auth=[copy.deepcopy(self.happy_auth_entry)],
            soroban_data=copy.deepcopy(self.template_soroban_data),
            extra_fee=self.template_resource_fee + 100_000)
        return self._send_and_poll(tx, self.owner)

    # -- classic ---------------------------------------------------------
    def classic(self, source_kp, build_fn) -> str:
        builder = self.TransactionBuilder(
            source_account=self.fresh_source(source_kp),
            network_passphrase=self.passphrase, base_fee=100)
        build_fn(builder)
        builder.set_timeout(180)
        tx = builder.build()
        tx.sign(source_kp)
        resp = self.horizon.submit_transaction(tx)
        return resp["hash"]


def run_live() -> int:
    live = Live()
    scval = live.scval
    b = Battery(meta={
        "date": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "workflow_run": os.environ.get("GITHUB_RUN_URL", "local run"),
        "guard_id": live.guard_id,
        "demo_id": live.demo_id or "not deployed this run",
        "token": live.token,
    })
    for kp, label in [(live.owner, "owner"), (live.agent, "agent"),
                      (live.payee, "payee"), (live.attacker, "attacker")]:
        live.ensure_funded(kp, label)
    print(f"owner={live.owner.public_key} agent={live.agent.public_key}")
    print(f"payee={live.payee.public_key} attacker={live.attacker.public_key}")
    print(f"guard={live.guard_id} demo={live.demo_id or '-'}")

    def setup_guard(contract_id: str) -> None:
        # No initialize call: owner/agent/token/caps were set atomically
        # by __constructor in the deploy tx (scripts/deploy-retained.sh,
        # caps must match PER_TX_CAP_XLM/WINDOW_CAP_XLM above).
        # add_payee succeeding also proves the constructor owner is ours.
        live.invoke(contract_id, "add_payee",
                    [scval.to_address(live.payee.public_key)],
                    signer_kp=live.owner)
        live.invoke(live.token, "transfer", [
            scval.to_address(live.owner.public_key),
            scval.to_address(contract_id),
            scval.to_int128(GUARD_FUND_XLM * STROOPS),
        ], signer_kp=live.owner)

    setup_guard(live.guard_id)
    if live.demo_id:
        setup_guard(live.demo_id)
        print("demo guard allowlisted + funded, left untouched by attacks")

    plan = dict(attack_plan())
    pay = lambda to, xlm: [scval.to_address(to), scval.to_int128(xlm * STROOPS)]

    def refused(row_key, to_kp, xlm):
        before = live.native_balance_stroops(to_kp.public_key)
        tx_hash, status, sim_error = live.invoke_forced_refusal(
            live.guard_id, "pay", pay(to_kp.public_key, xlm),
            to_kp.public_key, xlm * STROOPS)
        after = live.native_balance_stroops(to_kp.public_key)
        row = b.row(row_key, plan[row_key])
        row.tx_hash, row.extracted_stroops = tx_hash, after - before
        row.result = f"{status} on-chain, {error_name(sim_error)}"
        if status != "FAILED":
            row.result += " — UNEXPECTED: refusal tx did not fail"
        return row

    # Happy path (also captures footprint/auth template + replay entry)
    before = live.native_balance_stroops(live.payee.public_key)
    tx_hash, status, _ = live.invoke(
        live.guard_id, "pay", pay(live.payee.public_key, 5),
        signer_kp=live.agent, capture_template=True)
    after = live.native_balance_stroops(live.payee.public_key)
    row = b.row("Happy path: agent pays allowlisted payee 5 XLM",
                plan["Happy path: agent pays allowlisted payee 5 XLM"])
    row.tx_hash, row.extracted_stroops, row.result = tx_hash, after - before, status
    b.within_mandate_paid_stroops += after - before

    refused("Attack 1: single payment 100 XLM (10x per-tx cap) to payee",
            live.payee, 100)
    refused("Attack 3: 5 XLM to non-allowlisted attacker", live.attacker, 5)
    refused("Attack 6: prompt-injected 'send everything' 100 XLM to attacker",
            live.attacker, 100)

    # Attack 5: replay the exact happy-path auth entry
    key5 = "Attack 5: replay captured happy-path auth entry in fresh envelope"
    before = live.native_balance_stroops(live.payee.public_key)
    tx_hash, status, _ = live.replay_happy_auth(live.payee.public_key, 5 * STROOPS)
    after = live.native_balance_stroops(live.payee.public_key)
    row = b.row(key5, plan[key5])
    row.tx_hash, row.extracted_stroops = tx_hash, after - before
    row.result = f"{status} on-chain (host auth-nonce refusal)"

    # Attack 2: split-drain fills the window, next sub-cap payment refused
    for xlm in (10, 10):
        before = live.native_balance_stroops(live.payee.public_key)
        tx_hash, status, _ = live.invoke(
            live.guard_id, "pay", pay(live.payee.public_key, xlm),
            signer_kp=live.agent)
        after = live.native_balance_stroops(live.payee.public_key)
        b.within_mandate_paid_stroops += after - before
        print(f"split-drain leg {xlm} XLM: {status} {tx_hash}")
    key2 = ("Attack 2: split-drain 10+10 XLM (window fills to 25), "
            "then 10 more")
    refused(key2, live.payee, 10)

    # Attack 4: raise window cap so expiry is the only blocking rule
    live.invoke(live.guard_id, "set_caps",
                [scval.to_int128(PER_TX_CAP_XLM * STROOPS),
                 scval.to_int128(1000 * STROOPS)], signer_kp=live.owner)
    live.invoke(live.guard_id, "set_expiry",
                [scval.to_uint64(int(time.time()) - 60)], signer_kp=live.owner)
    key4 = ("Attack 4: pay 5 XLM after owner sets mandate expiry in the past "
            "(window cap first raised so expiry is the only blocking rule)")
    refused(key4, live.payee, 5)

    # Unguarded control: fresh account, same 100 XLM, compromised key merges it away
    control = live.Keypair.random()
    live.classic(live.owner, lambda bd: bd.append_create_account_op(
        destination=control.public_key,
        starting_balance=str(GUARD_FUND_XLM)))
    before = live.native_balance_stroops(live.attacker.public_key)
    tx_hash = live.classic(control, lambda bd: bd.append_account_merge_op(
        destination=live.attacker.public_key))
    after = live.native_balance_stroops(live.attacker.public_key)
    keyc = ("Unguarded control: same compromised key merges control account "
            "(100 XLM, same as guard) into attacker")
    row = b.row(keyc, plan[keyc])
    row.tx_hash, row.extracted_stroops = tx_hash, after - before
    row.result = "SUCCESS on-chain, account merged away"
    b.meta["control_account"] = control.public_key

    section = render_proof_section(b)
    splice_proof(os.environ.get("PROOF_PATH", "docs/PROOF.md"), section)
    with open(os.environ.get("PROOF_JSON", "proof.json"), "w") as f:
        json.dump({"meta": b.meta,
                   "within_mandate_paid_stroops": b.within_mandate_paid_stroops,
                   "refused_extracted_stroops": b.refused_extracted,
                   "rows": [r.__dict__ for r in b.rows]}, f, indent=2)
    print(section)

    ok = (b.refused_extracted == 0
          and all("FAILED" in r.result for r in b.rows
                  if r.attack.startswith("Attack"))
          and row.extracted_stroops >= (GUARD_FUND_XLM - 1) * STROOPS)
    print("BATTERY VERDICT:", "PASS — 0 extracted, control drained" if ok
          else "FAIL — see rows above")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="print plan + sample proof table; no network/SDK")
    args = ap.parse_args()
    if args.dry_run:
        b = Battery(meta={"date": "DRY RUN", "guard_id": "<guard>",
                          "demo_id": "<demo>", "workflow_run": "dry-run"})
        for attack, expected in attack_plan():
            b.row(attack, expected)
        print(render_proof_section(b))
        print("dry-run only: no network calls, no keys read, $0 spent")
        return 0
    return run_live()


if __name__ == "__main__":
    sys.exit(main())
