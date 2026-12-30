// SryaTool licensing server — authorize one gated operation and return a signed
// voucher. Deployed as a Supabase Edge Function (Deno). Free tier, $0.
//
// Flow: the app POSTs { license, machine, device, op }. We atomically check the
// license, bind the machine within its limit, and debit the op's credit cost via
// the SECURITY DEFINER function sryatool_authorize_debit. On success we sign a
// short-lived voucher with the server's Ed25519 key and return it. The app
// verifies the signature with the matching public key (sryatool.core.licensing)
// before it runs the operation, so the gate cannot be forged or patched out.
//
// Secrets (set in the dashboard, never in code):
//   SRYATOOL_SIGNING_SEED  - 32-byte Ed25519 private seed, hex
//   SRYATOOL_SIGNING_PUB   - 32-byte Ed25519 public key, hex (same pair)
// SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are provided by the platform.

import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const VOUCHER_TTL_SECONDS = 300;
const SEP = "|";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function hexToBytes(hex: string): Uint8Array {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
  return out;
}

function b64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64std(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)); // standard base64, matches Python b64decode
}

let signingKey: CryptoKey | null = null;
async function getSigningKey(): Promise<CryptoKey> {
  if (signingKey) return signingKey;
  const seed = hexToBytes(Deno.env.get("SRYATOOL_SIGNING_SEED")!);
  const pub = hexToBytes(Deno.env.get("SRYATOOL_SIGNING_PUB")!);
  const jwk: JsonWebKey = {
    kty: "OKP", crv: "Ed25519", d: b64url(seed), x: b64url(pub), key_ops: ["sign"], ext: true,
  };
  signingKey = await crypto.subtle.importKey("jwk", jwk, { name: "Ed25519" }, false, ["sign"]);
  return signingKey;
}

async function signVoucher(canonical: string): Promise<string> {
  const key = await getSigningKey();
  const sig = new Uint8Array(
    await crypto.subtle.sign({ name: "Ed25519" }, key, new TextEncoder().encode(canonical)),
  );
  return b64std(sig);
}

function token(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const t = value.trim();
  if (!t || t.length > 128 || t.includes(SEP)) return null; // keep the canonical string unambiguous
  return t;
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return json(405, { error: "method_not_allowed" });
  let payload: Record<string, unknown>;
  try {
    payload = await req.json();
  } catch {
    return json(400, { error: "bad_json" });
  }

  const license = token(payload.license);
  const machine = token(payload.machine);
  const device = token(payload.device);
  const op = token(payload.op);
  if (!license || !machine || !device || !op) {
    return json(400, { error: "missing_fields" });
  }

  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);

  const { data: verdict, error } = await db.rpc("sryatool_authorize_debit", {
    p_license: license, p_machine: machine, p_op: op,
  });
  if (error) return json(500, { error: "db_error", detail: error.message });
  if (!verdict || verdict.ok !== true) {
    return json(402, { error: "not_authorized", reason: verdict?.reason ?? "unknown",
                       credits: verdict?.credits });
  }

  const issued = Math.floor(Date.now() / 1000);
  const expires = issued + VOUCHER_TTL_SECONDS;
  const nonce = crypto.randomUUID().replace(/-/g, "");
  const canonical = ["1", license, machine, device, op, String(issued), String(expires), nonce].join(SEP);
  const sig = await signVoucher(canonical);

  const { error: auditError } = await db.from("sryatool_operations").insert({
    license_id: license, machine, device, op, cost: verdict.cost,
    nonce, expires_at: new Date(expires * 1000).toISOString(), ok: true,
  });
  // The credit was already debited atomically by sryatool_authorize_debit, so a
  // failed audit insert must NOT deny a paid-for voucher. Surface it in the logs
  // instead of swallowing it, so the gap is visible and the row can be recovered.
  if (auditError) {
    console.error("sryatool_operations insert failed", {
      license, machine, op, nonce, detail: auditError.message,
    });
  }

  return json(200, {
    v: 1, license, machine, device, op, issued, expires, nonce, sig,
    credits: verdict.credits,
  });
});
