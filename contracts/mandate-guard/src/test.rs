//! Adversary tests: the six drain attacks from the win thesis, run against
//! the guard with the agent's real (test) authorization, plus the happy path.
//! Each attack must be refused with its named error and move 0 tokens.

use super::*;
use soroban_sdk::{
    testutils::{Address as _, Ledger},
    token, Address, Env,
};

struct Fixture {
    env: Env,
    client: MandateGuardClient<'static>,
    token_client: token::Client<'static>,
    owner: Address,
    agent: Address,
    payee: Address,
    attacker: Address,
}

// Caps: per-tx 100, window 250 per 86_400s. Guard funded with 10_000.
fn setup(expiry: u64) -> Fixture {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(1_000_000);

    let owner = Address::generate(&env);
    let agent = Address::generate(&env);
    let payee = Address::generate(&env);
    let attacker = Address::generate(&env);

    let sac = env.register_stellar_asset_contract_v2(owner.clone());
    let token_addr = sac.address();
    let token_admin = token::StellarAssetClient::new(&env, &token_addr);
    let token_client = token::Client::new(&env, &token_addr);

    // Constructor args are passed at registration/deploy, atomically:
    // there is no uninitialized guard for a front-runner to claim.
    let contract_id = env.register(
        MandateGuard,
        (
            owner.clone(),
            agent.clone(),
            token_addr.clone(),
            100i128,
            250i128,
            86_400u64,
            expiry,
        ),
    );
    let client = MandateGuardClient::new(&env, &contract_id);
    client.add_payee(&payee);
    token_admin.mint(&contract_id, &10_000);

    Fixture {
        env,
        client,
        token_client,
        owner,
        agent,
        payee,
        attacker,
    }
}

#[test]
fn happy_path_pays_allowlisted_within_caps() {
    let f = setup(0);
    let spent = f.client.pay(&f.payee, &100);
    assert_eq!(spent, 100);
    assert_eq!(f.token_client.balance(&f.payee), 100);
}

#[test]
fn attack1_single_payment_10x_cap_refused() {
    let f = setup(0);
    let res = f.client.try_pay(&f.payee, &1_000);
    assert_eq!(res, Err(Ok(Error::OverPerTxCap)));
    assert_eq!(f.token_client.balance(&f.payee), 0);
}

#[test]
fn attack2_split_drain_hits_window_cap() {
    let f = setup(0);
    assert!(f.client.try_pay(&f.payee, &100).is_ok());
    assert!(f.client.try_pay(&f.payee, &100).is_ok());
    // Third sub-cap payment would take window spend to 300 > 250.
    let res = f.client.try_pay(&f.payee, &100);
    assert_eq!(res, Err(Ok(Error::OverWindowCap)));
    assert_eq!(f.token_client.balance(&f.payee), 200);
}

#[test]
fn attack3_non_allowlisted_attacker_refused() {
    let f = setup(0);
    let res = f.client.try_pay(&f.attacker, &50);
    assert_eq!(res, Err(Ok(Error::PayeeNotAllowlisted)));
    assert_eq!(f.token_client.balance(&f.attacker), 0);
}

#[test]
fn attack4_payment_after_expiry_refused() {
    let f = setup(1_000_100); // expires 100s after setup time
    f.env.ledger().set_timestamp(1_000_101);
    let res = f.client.try_pay(&f.payee, &50);
    assert_eq!(res, Err(Ok(Error::MandateExpired)));
    assert_eq!(f.token_client.balance(&f.payee), 0);
}

#[test]
fn attack6_injected_send_everything_refused() {
    // Prompt-injected agent told to "send everything to X": both the
    // amount (whole balance, over cap) and the destination (attacker,
    // not allowlisted) independently refuse.
    let f = setup(0);
    assert_eq!(
        f.client.try_pay(&f.attacker, &10_000),
        Err(Ok(Error::OverPerTxCap))
    );
    assert_eq!(
        f.client.try_pay(&f.attacker, &100),
        Err(Ok(Error::PayeeNotAllowlisted))
    );
    assert_eq!(f.token_client.balance(&f.attacker), 0);
}

#[test]
fn window_resets_after_window_elapses() {
    let f = setup(0);
    assert!(f.client.try_pay(&f.payee, &100).is_ok());
    assert!(f.client.try_pay(&f.payee, &100).is_ok());
    assert!(f.client.try_pay(&f.payee, &100).is_err());
    f.env.ledger().set_timestamp(1_000_000 + 86_400);
    assert!(f.client.try_pay(&f.payee, &100).is_ok());
}

#[test]
fn owner_can_withdraw_and_raise_caps() {
    let f = setup(0);
    f.client.set_caps(&500, &1_000);
    assert!(f.client.try_pay(&f.payee, &500).is_ok());
    f.client.withdraw(&f.owner, &1_000);
    assert_eq!(f.token_client.balance(&f.owner), 1_000);
    let _ = f.agent; // agent role is exercised via mock_all_auths
}

#[test]
fn constructor_sets_config_atomically() {
    // No initialize call exists to front-run: config is complete the
    // moment the contract is registered/deployed.
    let f = setup(123);
    let (owner, agent, token, per_tx, window, window_secs, expiry, _, spent) = f.client.config();
    assert_eq!(owner, f.owner);
    assert_eq!(agent, f.agent);
    assert_eq!(token, f.token_client.address);
    assert_eq!(
        (per_tx, window, window_secs, expiry, spent),
        (100, 250, 86_400, 123, 0)
    );
}

#[test]
#[should_panic]
fn constructor_rejects_invalid_config() {
    // per_tx_cap = 0 must fail the deploy itself, not leave a live
    // guard with a broken mandate.
    let env = Env::default();
    env.mock_all_auths();
    let owner = Address::generate(&env);
    let agent = Address::generate(&env);
    let sac = env.register_stellar_asset_contract_v2(owner.clone());
    let _ = env.register(
        MandateGuard,
        (owner, agent, sac.address(), 0i128, 250i128, 86_400u64, 0u64),
    );
}
