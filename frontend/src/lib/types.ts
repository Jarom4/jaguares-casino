export type Mfa = { enrolled: boolean; required: boolean; recovery_codes_left: number; totp: boolean; webauthn: number };

export type SecurityKey = {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  user_verified: boolean;
  backed_up: boolean;
  transports: string[];
};

export type Me = {
  id: string;
  email: string;
  alias: string;
  avatar_key: string;
  status: string;
  roles: string[];
  permissions: string[];
  email_verified: boolean;
  age_confirmed_at: string;
  mfa: Mfa;
  auth_level: "full" | "mfa_pending" | "mfa_enroll_required";
  session_expires_at: string;
  csrf_token: string;
};

export type SessionInfo = {
  id: string;
  current: boolean;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  ip: string | null;
  user_agent: string | null;
  auth_level: string;
};

export type AdminUser = {
  id: string;
  email: string;
  alias: string | null;
  status: string;
  roles: string[];
  email_verified: boolean;
  mfa_enrolled: boolean;
  created_at: string;
  last_login_at: string | null;
};

export type AuditVerify = {
  ok: boolean;
  streams: { stream_id: string; ok: boolean; events: number; first_bad_seq: number | null; reason: string | null }[];
  checkpoints_ok: boolean;
  checkpoints_reason: string | null;
};

// ------------------------------------------------------------------------------------------------ billetera (H2)
export type WalletBalances = { available: number; reserved: number; surplus: number; net_worth: number };

export type BonusState = { amount: number; eligible: boolean; reason: "cooldown" | "no_headroom" | null; available_at: string | null };

export type RechargeState = {
  amount: number;
  eligible: boolean;
  reason: "has_funds" | "open_bets" | "cooldown" | "weekly_limit" | null;
  available_at: string | null;
  used_in_window: number;
  max_in_window: number;
  cooldown_hours: number;
};

export type Wallet = WalletBalances & {
  funds_cap: number;
  headroom: number;
  max_release: number;
  open_reservations: number;
  version: number;
  server_time: string;
  bonus: BonusState;
  recharge: RechargeState;
};

export type Movement = {
  id: string;
  seq: number;
  type: string;
  created_at: string;
  reservation_id: string | null;
  delta: { available: number; reserved: number; surplus: number };
  after: { available: number; reserved: number; surplus: number };
};

export type History = { items: Movement[]; next_before: number | null };

export type WalletStats = {
  transactions: number;
  bonuses_claimed: number;
  recharges_used: number;
  surplus_releases: number;
  refunds: number;
  total_reserved: number;
  bets_settled_won: number;
  bets_settled_lost: number;
  total_staked_settled: number;
  total_paid_out: number;
  net_result: number;
  surplus_from_prizes: number;
  surplus_released: number;
};

export type OperationResult = { transaction_id: string; type: string; replayed: boolean; amount: number; wallet: WalletBalances };

export type RankingRow = { rank: number; alias: string; avatar: string; net_worth: number };
export type Ranking = { items: RankingRow[]; me: { rank: number | null; net_worth: number | null; visible: boolean }; server_time: string };

/** Depósito de PRUEBA con Stripe (modo prueba: no se cobra dinero real). */
export type Deposit = {
  id: string;
  amount_mxn: number;
  credits: number;
  status: "created" | "open" | "paid" | "expired" | "failed";
  created_at: string;
  paid_at: string | null;
};

export type Deposits = {
  test_mode: boolean;
  configured: boolean;
  min_mxn: number;
  max_mxn: number;
  daily_max_mxn: number;
  used_today_mxn: number;
  credits_per_mxn: number;
  items: Deposit[];
};

export type ChipPurchase = {
  id: string;
  amount_mxn: number;
  chips: number;
  status: "pendiente" | "acreditada" | "rechazada" | "devuelta";
  chips_removed: number;
  created_at: string;
  credited_at: string | null;
};

export type ChipPurchases = {
  enabled: boolean;
  test_mode: boolean;
  chips_per_mxn: number;
  packages: { amount_mxn: number; chips: number }[];
  daily_max_mxn: number;
  used_today_mxn: number;
  items: ChipPurchase[];
};
