// supabase/functions/scrape-trigger/index.ts
// Deploy: supabase functions deploy scrape-trigger
//
// Trigger GitHub Actions workflow via API.
// Auth: x-cron-secret header atau Bearer service role.

import { serve } from "https://deno.land/std@0.224.0/http/server.ts";

const GITHUB_PAT = Deno.env.get("GITHUB_PAT") ?? "";
const GITHUB_REPO = Deno.env.get("GITHUB_REPO") ?? "";
const GITHUB_WORKFLOW_FILE = Deno.env.get("GITHUB_WORKFLOW_FILE") ?? "scrape.yml";
const CRON_SECRET = Deno.env.get("SCRAPE_CRON_SECRET") ?? "";
const SERVICE_ROLE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

interface TriggerBody {
  fetch_detail?: boolean;
  max_pages?: number;
}

function cors(): Record<string, string> {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, x-cron-secret, content-type",
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...cors(), "content-type": "application/json" },
  });
}

function authorized(req: Request): boolean {
  const auth = req.headers.get("authorization") ?? "";
  const cron = req.headers.get("x-cron-secret") ?? "";
  if (SERVICE_ROLE && auth === `Bearer ${SERVICE_ROLE}`) return true;
  if (CRON_SECRET && cron === CRON_SECRET) return true;
  return false;
}

async function handler(req: Request): Promise<Response> {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: cors() });
  }

  if (req.method !== "POST" && req.method !== "GET") {
    return json({ error: "Method not allowed" }, 405);
  }

  if (!authorized(req)) {
    return json({ error: "Unauthorized" }, 401);
  }

  if (!GITHUB_PAT || !GITHUB_REPO) {
    return json(
      {
        error: "GITHUB_PAT / GITHUB_REPO belum di-set di secrets",
        hint: "Jalankan: supabase secrets set GITHUB_PAT=... GITHUB_REPO=owner/repo",
      },
      500,
    );
  }

  let body: TriggerBody = {};
  try {
    if (req.method === "POST") {
      const text = await req.text();
      if (text) body = JSON.parse(text);
    }
  } catch {
    // body invalid → lanjut dengan default
  }

  const url =
    `https://api.github.com/repos/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW_FILE}/dispatches`;

  try {
    const ghResp = await fetch(url, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${GITHUB_PAT}`,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "aartikel-dprd-supabase-function",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: {
          fetch_detail: String(body.fetch_detail ?? true),
          max_pages: body.max_pages ? String(body.max_pages) : "",
        },
      }),
    });

    if (!ghResp.ok) {
      const detail = (await ghResp.text()).slice(0, 500);
      return json(
        {
          error: "GitHub dispatch gagal",
          status: ghResp.status,
          status_text: ghResp.statusText,
          detail,
          hint: "Cek GITHUB_PAT scope (workflow), GITHUB_REPO format (owner/repo), " +
            "dan pastikan workflow punya trigger 'workflow_dispatch'.",
        },
        502,
      );
    }

    return json({
      ok: true,
      message: "Workflow dispatched",
      repo: GITHUB_REPO,
      workflow: GITHUB_WORKFLOW_FILE,
      inputs: {
        fetch_detail: body.fetch_detail ?? true,
        max_pages: body.max_pages ?? null,
      },
      run_url:
        `https://github.com/${GITHUB_REPO}/actions/workflows/${GITHUB_WORKFLOW_FILE}`,
    });
  } catch (err) {
    return json(
      {
        error: "Exception saat dispatch",
        detail: String(err).slice(0, 500),
      },
      500,
    );
  }
}

serve(handler);