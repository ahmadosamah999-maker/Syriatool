-- SryaTool licensing schema (Supabase / Postgres).
-- Tables live in the public schema with an sryatool_ prefix so the edge function
-- reaches them through PostgREST with no "exposed schema" configuration. Row-level
-- security is ON with no policies, so the anon/publishable key can read nothing;
-- only the service role (used by the edge function) and the SECURITY DEFINER
-- function below may touch these rows.

-- Prices in credits, per operation key (reads/reboots are free; FRP/unlock cost).
create table if not exists public.sryatool_op_prices (
  op   text primary key,
  cost integer not null default 1
);

create table if not exists public.sryatool_licenses (
  id           text primary key,                       -- the license key the shop enters
  owner        text,                                   -- shop / technician name
  status       text    not null default 'active',      -- active | suspended | revoked
  credits      integer not null default 0,
  max_machines integer not null default 1,
  expires_at   timestamptz,                            -- null = no expiry
  note         text,
  created_at   timestamptz not null default now()
);

create table if not exists public.sryatool_machines (
  license_id text not null references public.sryatool_licenses(id) on delete cascade,
  machine    text not null,                            -- client machine_id()
  bound_at   timestamptz not null default now(),
  primary key (license_id, machine)
);

create table if not exists public.sryatool_operations (
  id         bigint generated always as identity primary key,
  license_id text not null,
  machine    text not null,
  device     text not null,                            -- device fingerprint (hashed)
  op         text not null,
  cost       integer not null,
  nonce      text not null,
  issued_at  timestamptz not null default now(),
  expires_at timestamptz not null,
  ok         boolean not null default true
);
create index if not exists sryatool_operations_license_time
  on public.sryatool_operations (license_id, issued_at desc);

alter table public.sryatool_op_prices  enable row level security;
alter table public.sryatool_licenses   enable row level security;
alter table public.sryatool_machines   enable row level security;
alter table public.sryatool_operations enable row level security;

-- Seed default prices (adjust in the dashboard any time). Unknown ops fall back
-- to cost 1 in the function below.
insert into public.sryatool_op_prices (op, cost) values
  ('read_info', 0), ('partition_map', 0), ('memory_test', 0), ('save_report', 0),
  ('full_backup', 0), ('backup_nvram', 0), ('backup_efs', 0),
  ('reboot_system', 0), ('reboot_recovery', 0), ('fastboot_reboot', 0), ('fastboot_getvar_all', 0),
  ('mtk_clear_cache', 1), ('spd_clear_cache', 1), ('qcom_clear_cache', 1),
  ('mtk_fix_logo_hang', 1), ('spd_reset_data', 1), ('qcom_reset_data', 1),
  ('mtk_erase_frp', 2), ('spd_erase_frp', 2), ('qcom_erase_frp', 2),
  ('adb_frp_reset', 2), ('fastboot_erase_frp', 2), ('fastboot_erase_config', 2),
  ('mtk_unlock_bootloader', 3), ('mtk_lock_bootloader', 1),
  ('fastboot_unlock_bootloader', 3)
on conflict (op) do nothing;

-- Atomic authorize+debit: check the license, bind the machine within its limit,
-- and debit the operation's cost, all in one transaction. Returns a JSON verdict.
create or replace function public.sryatool_authorize_debit(
  p_license text, p_machine text, p_op text
) returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_cost        integer;
  v_lic         public.sryatool_licenses%rowtype;
  v_count       integer;
  v_new_credits integer;
begin
  select cost into v_cost from public.sryatool_op_prices where op = p_op;
  if v_cost is null then v_cost := 1; end if;

  select * into v_lic from public.sryatool_licenses where id = p_license for update;
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'no_license');
  end if;
  if v_lic.status <> 'active' then
    return jsonb_build_object('ok', false, 'reason', 'inactive');
  end if;
  if v_lic.expires_at is not null and v_lic.expires_at < now() then
    return jsonb_build_object('ok', false, 'reason', 'license_expired');
  end if;

  if not exists (
    select 1 from public.sryatool_machines
    where license_id = p_license and machine = p_machine
  ) then
    select count(*) into v_count from public.sryatool_machines where license_id = p_license;
    if v_count >= v_lic.max_machines then
      return jsonb_build_object('ok', false, 'reason', 'machine_limit');
    end if;
    insert into public.sryatool_machines(license_id, machine) values (p_license, p_machine);
  end if;

  if v_lic.credits < v_cost then
    return jsonb_build_object('ok', false, 'reason', 'insufficient_credits', 'credits', v_lic.credits);
  end if;

  update public.sryatool_licenses
     set credits = credits - v_cost
   where id = p_license
   returning credits into v_new_credits;

  return jsonb_build_object('ok', true, 'cost', v_cost, 'credits', v_new_credits);
end;
$$;

revoke all on function public.sryatool_authorize_debit(text, text, text) from public, anon, authenticated;
grant execute on function public.sryatool_authorize_debit(text, text, text) to service_role;
