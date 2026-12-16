#![no_std]
//! Mandate — a Soroban spend guard for AI agent wallets on Stellar.
//!
//! The agent holds a real key and proposes payments. This contract owns the
//! safety decision in deterministic Rust: per-transaction cap, rolling
//! window cap, recipient allowlist, and mandate expiry. A payment that
//! breaks any rule reverts before any token moves, so a compromised or
//! prompt-injected agent key cannot spend above its mandate.
//!
//! Roles:
//! - owner: the human. Sets caps / allowlist / expiry, can withdraw.
//!   The agent can never raise its own mandate.
//! - agent: the AI agent key. May only call `pay` within the mandate.

use soroban_sdk::{
    contract, contracterror, contractimpl, contracttype, symbol_short, token, Address, Env,
};

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum Error {
    AlreadyInitialized = 1,
    NotInitialized = 2,
    InvalidAmount = 3,
    OverPerTxCap = 4,
    OverWindowCap = 5,
    PayeeNotAllowlisted = 6,
    MandateExpired = 7,
    InvalidConfig = 8,
}

#[contracttype]
#[derive(Clone)]
pub enum DataKey {
    Owner,
    Agent,
    Token,
    PerTxCap,
    WindowCap,
    WindowSecs,
    Expiry,
    WindowStart,
    SpentInWindow,
    Allowlist(Address),
}

#[contract]
pub struct MandateGuard;

#[contractimpl]
impl MandateGuard {
    /// Atomic setup at deploy time. `__constructor` runs inside the
    /// deploy transaction, so there is no window between deploy and
    /// setup in which a front-runner could claim ownership (the flaw in
    /// a separate, unauthenticated `initialize` call). `token` is the
    /// SAC (Stellar Asset Contract) the guard holds and pays out (e.g.
    /// testnet USDC SAC). Caps are in the token's smallest unit.
    /// `expiry` is a ledger timestamp (seconds); 0 means no expiry.
    pub fn __constructor(
        env: Env,
        owner: Address,
        agent: Address,
        token: Address,
        per_tx_cap: i128,
        window_cap: i128,
        window_secs: u64,
        expiry: u64,
    ) -> Result<(), Error> {
        // The host runs the constructor exactly once, at deploy; this
        // check is defense-in-depth and keeps the error code stable.
        if env.storage().instance().has(&DataKey::Owner) {
            return Err(Error::AlreadyInitialized);
        }
        if per_tx_cap <= 0 || window_cap < per_tx_cap || window_secs == 0 {
            return Err(Error::InvalidConfig);
        }
        let s = env.storage().instance();
        s.set(&DataKey::Owner, &owner);
        s.set(&DataKey::Agent, &agent);
        s.set(&DataKey::Token, &token);
        s.set(&DataKey::PerTxCap, &per_tx_cap);
        s.set(&DataKey::WindowCap, &window_cap);
        s.set(&DataKey::WindowSecs, &window_secs);
        s.set(&DataKey::Expiry, &expiry);
        s.set(&DataKey::WindowStart, &env.ledger().timestamp());
        s.set(&DataKey::SpentInWindow, &0i128);
        Ok(())
    }

    // ---- owner-only mandate management ----

    pub fn add_payee(env: Env, payee: Address) -> Result<(), Error> {
        Self::require_owner(&env)?;
        env.storage()
            .instance()
            .set(&DataKey::Allowlist(payee.clone()), &true);
        env.events().publish((symbol_short!("allow"), payee), true);
        Ok(())
    }

    pub fn remove_payee(env: Env, payee: Address) -> Result<(), Error> {
        Self::require_owner(&env)?;
        env.storage()
            .instance()
            .remove(&DataKey::Allowlist(payee.clone()));
        env.events().publish((symbol_short!("allow"), payee), false);
        Ok(())
    }

    pub fn set_caps(env: Env, per_tx_cap: i128, window_cap: i128) -> Result<(), Error> {
        Self::require_owner(&env)?;
        if per_tx_cap <= 0 || window_cap < per_tx_cap {
            return Err(Error::InvalidConfig);
        }
        let s = env.storage().instance();
        s.set(&DataKey::PerTxCap, &per_tx_cap);
        s.set(&DataKey::WindowCap, &window_cap);
        Ok(())
    }

    pub fn set_expiry(env: Env, expiry: u64) -> Result<(), Error> {
        Self::require_owner(&env)?;
        env.storage().instance().set(&DataKey::Expiry, &expiry);
        Ok(())
    }

    /// Owner recovery: pull funds back out of the guard.
    pub fn withdraw(env: Env, to: Address, amount: i128) -> Result<(), Error> {
        Self::require_owner(&env)?;
        if amount <= 0 {
            return Err(Error::InvalidAmount);
        }
        let token_addr: Address = Self::get(&env, &DataKey::Token)?;
        token::Client::new(&env, &token_addr).transfer(
            &env.current_contract_address(),
            &to,
            &amount,
        );
        Ok(())
    }

    // ---- the guarded payment path ----

    /// Agent proposes a payment. Every mandate rule is checked before the
    /// token transfer; any violation reverts the whole transaction, so the
    /// refusal itself is the on-chain record (failed tx hash).
    pub fn pay(env: Env, to: Address, amount: i128) -> Result<i128, Error> {
        let agent: Address = Self::get(&env, &DataKey::Agent)?;
        agent.require_auth();

        if amount <= 0 {
            return Err(Error::InvalidAmount);
        }
        let now = env.ledger().timestamp();
        let expiry: u64 = Self::get(&env, &DataKey::Expiry)?;
        if expiry != 0 && now > expiry {
            return Err(Error::MandateExpired);
        }
        let per_tx_cap: i128 = Self::get(&env, &DataKey::PerTxCap)?;
        if amount > per_tx_cap {
            return Err(Error::OverPerTxCap);
        }
        let allowed: bool = env
            .storage()
            .instance()
            .get(&DataKey::Allowlist(to.clone()))
            .unwrap_or(false);
        if !allowed {
            return Err(Error::PayeeNotAllowlisted);
        }

        // Rolling window: reset when the current window has fully elapsed.
        // Window edges are approximate to ledger close times (named weakness).
        let window_secs: u64 = Self::get(&env, &DataKey::WindowSecs)?;
        let window_cap: i128 = Self::get(&env, &DataKey::WindowCap)?;
        let mut window_start: u64 = Self::get(&env, &DataKey::WindowStart)?;
        let mut spent: i128 = Self::get(&env, &DataKey::SpentInWindow)?;
        if now >= window_start.saturating_add(window_secs) {
            window_start = now;
            spent = 0;
        }
        if spent.saturating_add(amount) > window_cap {
            return Err(Error::OverWindowCap);
        }

        let token_addr: Address = Self::get(&env, &DataKey::Token)?;
        token::Client::new(&env, &token_addr).transfer(
            &env.current_contract_address(),
            &to,
            &amount,
        );

        let s = env.storage().instance();
        s.set(&DataKey::WindowStart, &window_start);
        s.set(&DataKey::SpentInWindow, &(spent + amount));
        env.events()
            .publish((symbol_short!("pay"), to), (amount, spent + amount));
        Ok(spent + amount)
    }

    // ---- views (judge / frontend reads) ----

    pub fn is_allowed(env: Env, payee: Address) -> bool {
        env.storage()
            .instance()
            .get(&DataKey::Allowlist(payee))
            .unwrap_or(false)
    }

    /// (owner, agent, token, per_tx_cap, window_cap, window_secs, expiry,
    ///  window_start, spent_in_window)
    pub fn config(
        env: Env,
    ) -> Result<(Address, Address, Address, i128, i128, u64, u64, u64, i128), Error> {
        Ok((
            Self::get(&env, &DataKey::Owner)?,
            Self::get(&env, &DataKey::Agent)?,
            Self::get(&env, &DataKey::Token)?,
            Self::get(&env, &DataKey::PerTxCap)?,
            Self::get(&env, &DataKey::WindowCap)?,
            Self::get(&env, &DataKey::WindowSecs)?,
            Self::get(&env, &DataKey::Expiry)?,
            Self::get(&env, &DataKey::WindowStart)?,
            Self::get(&env, &DataKey::SpentInWindow)?,
        ))
    }

    fn require_owner(env: &Env) -> Result<Address, Error> {
        let owner: Address = Self::get(env, &DataKey::Owner)?;
        owner.require_auth();
        Ok(owner)
    }

    fn get<T: soroban_sdk::TryFromVal<Env, soroban_sdk::Val>>(
        env: &Env,
        key: &DataKey,
    ) -> Result<T, Error> {
        env.storage()
            .instance()
            .get(key)
            .ok_or(Error::NotInitialized)
    }
}

#[cfg(test)]
mod test;
