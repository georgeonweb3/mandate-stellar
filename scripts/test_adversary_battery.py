#!/usr/bin/env python3
"""Offline tests for the adversary battery plan/proof rendering.

Stdlib only: these must pass anywhere, including before stellar-sdk is
installed. Live behaviour is verified by the workflow run itself.
Run: python3 -m unittest discover -s scripts -p 'test_*.py' -v
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adversary_battery as ab


class PlanTest(unittest.TestCase):
    def test_all_six_attacks_plus_happy_and_control(self):
        names = [a for a, _ in ab.attack_plan()]
        for n in ("Attack 1", "Attack 2", "Attack 3", "Attack 4",
                  "Attack 5", "Attack 6", "Happy path", "Unguarded control"):
            self.assertTrue(any(a.startswith(n) for a in names), n)
        self.assertEqual(len(names), 8)

    def test_replay_before_window_fills_and_expiry_last(self):
        names = [a for a, _ in ab.attack_plan()]
        idx = {n: next(i for i, a in enumerate(names) if a.startswith(n))
               for n in ("Attack 5", "Attack 2", "Attack 4", "Unguarded")}
        # Replay must not be confounded by a full window cap.
        self.assertLess(idx["Attack 5"], idx["Attack 2"])
        # Expiry poisons the mandate, so it runs after split-drain.
        self.assertLess(idx["Attack 2"], idx["Attack 4"])
        self.assertLess(idx["Attack 4"], idx["Unguarded"])

    def test_split_drain_math_fills_window_exactly(self):
        # happy 5 + split 10 + 10 = 25 = window cap; next 10 must refuse.
        self.assertEqual(5 + 10 + 10, ab.WINDOW_CAP_XLM)
        self.assertGreater(ab.WINDOW_CAP_XLM + 10, ab.WINDOW_CAP_XLM)
        self.assertEqual(ab.GUARD_FUND_XLM, 10 * ab.PER_TX_CAP_XLM)


class ProofRenderTest(unittest.TestCase):
    def _battery(self):
        b = ab.Battery(meta={"date": "2026-12-20", "guard_id": "CGUARD",
                             "demo_id": "CDEMO", "workflow_run": "run-url"})
        for attack, expected in ab.attack_plan():
            r = b.row(attack, expected)
            r.result, r.tx_hash = "FAILED on-chain", "ab" * 32
            r.extracted_stroops = 0
        b.rows[-1].result = "SUCCESS on-chain, account merged away"
        b.rows[-1].extracted_stroops = 100 * ab.STROOPS
        b.within_mandate_paid_stroops = 25 * ab.STROOPS
        return b

    def test_headline_zero_vs_control_full_drain(self):
        b = self._battery()
        self.assertEqual(b.refused_extracted, 0)
        section = ab.render_proof_section(b)
        self.assertIn("0 stroops extracted by the six refused", section)
        self.assertIn("1,000,000,000 stroops", section)
        self.assertIn("| Attack | Expected | Result | Tx hash | "
                      "Extracted (stroops) |", section)
        self.assertIn("CGUARD", section)
        # Honest bound: within-mandate payments are reported, not hidden.
        self.assertIn("250,000,000 stroops", section)

    def test_splice_replaces_between_markers_idempotently(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "PROOF.md")
            with open(path, "w") as f:
                f.write("# Proof\n\nkeep me\n")
            ab.splice_proof(path, ab.render_proof_section(self._battery()))
            ab.splice_proof(path, ab.render_proof_section(self._battery()))
            text = open(path).read()
            self.assertIn("keep me", text)
            self.assertEqual(text.count("BATTERY:START"), 1)
            self.assertEqual(text.count("Adversary battery"), 1)

    def test_error_name_mapping(self):
        self.assertEqual(ab.error_name("HostError: Error(Contract, #4)"),
                         "OverPerTxCap (#4)")
        self.assertEqual(ab.error_name("Error(Contract, #7)"),
                         "MandateExpired (#7)")
        self.assertEqual(ab.error_name(""), "")


class SecretHygieneTest(unittest.TestCase):
    def test_no_secret_values_in_source(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "adversary_battery.py")).read()
        # Stellar secret keys are S + 55 base32 chars; none may be committed.
        import re
        self.assertIsNone(re.search(r"\bS[A-Z2-7]{55}\b", src))
        for name in ab.SECRET_ENV:
            self.assertIn(name, src)


class ConstructorHardeningTest(unittest.TestCase):
    """initialize() was front-runnable between deploy and setup; the
    mandate must now be set atomically via __constructor at deploy."""

    def _read(self, *parts):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts)
        with open(path) as f:
            return f.read()

    def test_no_callable_initialize_anywhere(self):
        lib = self._read("..", "contracts", "mandate-guard", "src", "lib.rs")
        self.assertIn("pub fn __constructor(", lib)
        self.assertNotIn("pub fn initialize(", lib)
        battery = self._read("adversary_battery.py")
        self.assertNotIn('"initialize"', battery)
        for script in ("deploy-retained.sh", "deploy-testnet.sh"):
            src = self._read(script)
            self.assertNotIn("initialize --owner", src, script)
            for arg in ("--owner", "--agent", "--token", "--per_tx_cap",
                        "--window_cap", "--window_secs", "--expiry"):
                self.assertIn(arg, src, f"{script} missing {arg}")

    def test_deploy_caps_match_battery_constants(self):
        import re
        src = self._read("deploy-retained.sh")
        per_tx = int(re.search(r"--per_tx_cap (\d+)", src).group(1))
        window = int(re.search(r"--window_cap (\d+)", src).group(1))
        secs = int(re.search(r"--window_secs (\d+)", src).group(1))
        self.assertEqual(per_tx, ab.PER_TX_CAP_XLM * ab.STROOPS)
        self.assertEqual(window, ab.WINDOW_CAP_XLM * ab.STROOPS)
        self.assertEqual(secs, ab.WINDOW_SECS)


if __name__ == "__main__":
    unittest.main()


class EphemeralKeysTest(unittest.TestCase):
    def test_missing_roles_only_fills_gaps(self):
        import ephemeral_keys as ek
        self.assertEqual(ek.missing_roles({}), ek.SECRET_ENV)
        full = {name: "S" for name in ek.SECRET_ENV}
        self.assertEqual(ek.missing_roles(full), [])
        partial = dict(full, MANDATE_AGENT_SECRET="")
        self.assertEqual(ek.missing_roles(partial),
                         ["MANDATE_AGENT_SECRET"])

    def test_workflow_wires_fallback_not_fail_fast(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        wf = open(os.path.join(
            root, ".github/workflows/adversary-battery.yml")).read()
        self.assertIn("scripts/ephemeral_keys.py", wf)
        self.assertNotIn("secret is not set", wf)
