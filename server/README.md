# Syriatool licensing server (Supabase, free tier — $0)

Gates the paid operations (FRP reset, bootloader unlock, …) behind a server that
signs a short-lived **voucher** for each operation. The desktop app verifies the
Ed25519 signature with the public key before it runs anything, so a cracked
client cannot forge a voucher and the gate cannot be patched out offline.

```
app  ──POST {license, machine, device, op}──▶  edge function
                                               │  check license + bind machine + debit credits (atomic)
                                               │  sign canonical voucher with Ed25519 private seed
app  ◀──────── signed voucher ────────────────┘
app: verify signature with the public key → run the operation
```

## What's here
- `supabase/migrations/0001_sryatool_licensing.sql` — tables (`sryatool_licenses`,
  `sryatool_machines`, `sryatool_operations`, `sryatool_op_prices`), RLS, and the
  atomic `sryatool_authorize_debit()` function.
- `supabase/functions/sryatool-authorize/index.ts` — the authorize + sign endpoint.

## Keys (already generated for this build)
- Public key (goes into the app): `ce3f57f8b5336d522285f7659966e15fded9986733b0cac59a45c819bb28309e`
- The matching **private seed** is in `server_keys.local` at the repo root
  (git-ignored). It goes only into the server secret below — never into the app or git.
- To rotate: generate a new pair and update both the app's public key and the
  server secrets.

## Deploy (free tier)
1. **Project** — use a Supabase project on the free tier (a new project may exceed
   the 2-project free limit on an org; pick a free one). Note its `project_id`.
2. **Schema** — apply `supabase/migrations/0001_sryatool_licensing.sql`.
3. **Secrets** (Edge Function secrets, dashboard → never in code):
   - `SRYATOOL_SIGNING_SEED` = the `SEED=` hex from `server_keys.local`
   - `SRYATOOL_SIGNING_PUB`  = the `PUB=`  hex from `server_keys.local`
   (`SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are provided automatically.)
4. **Function** — deploy `sryatool-authorize` with `verify_jwt = false` (the
   function authenticates by license, not by a Supabase user).
5. **App** — set the public key for the client, either by filling
   `PUBLIC_KEY_HEX` in `src/sryatool/core/licensing.py` at build, or by setting the
   environment variable `SRYATOOL_LICENSE_PUBKEY` to the public key above.

## App configuration (environment)

The app gates every **paid** operation (the ones that need ownership
confirmation: FRP, erase, unlock, …) behind the server. Free operations (reads,
reboots) run offline. Set these on the technician's PC (or bake them into the
build). When `SERVER` + `ID` are present the gate is active; otherwise the app
runs without licensing (development).

```
SRYATOOL_LICENSE_SERVER = https://vdgftdcjraavemwocswk.supabase.co
SRYATOOL_LICENSE_ID     = <the shop's license key, e.g. SRYA-DEMO-0001>
SRYATOOL_LICENSE_PUBKEY = ce3f57f8b5336d522285f7659966e15fded9986733b0cac59a45c819bb28309e
SRYATOOL_LICENSE_ANON   = sb_publishable_uiRzg8RpRSjv4oRfAeTUBw_CP2vwRBZ   # public gateway key
```

Flow at run time: on Start of a paid operation the app POSTs to the endpoint,
the server debits a credit and returns a signed voucher, the app verifies it and
only then runs the operation; on refusal (no credits, expired, machine limit,
unreachable) it logs the reason and does nothing.

## Issue a license (SQL)
```sql
insert into public.sryatool_licenses (id, owner, credits, max_machines)
values ('SRYA-XXXX-YYYY', 'Shop name', 100, 1);
```

## Test end to end
```bash
curl -s -X POST "$SUPABASE_URL/functions/v1/sryatool-authorize" \
  -H "Content-Type: application/json" \
  -d '{"license":"SRYA-XXXX-YYYY","machine":"<machine_id>","device":"<device_fp>","op":"mtk_erase_frp"}'
```
The app’s `sryatool.core.licensing.verify_voucher()` must accept the returned JSON
(see `tests/test_licensing.py` for the verification contract).

## Pricing
Operation costs live in `sryatool_op_prices` (reads/reboots = 0, FRP = 2, unlock =
3, …). Edit them in the dashboard; unknown operations default to 1 credit.
