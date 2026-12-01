// supabase/functions/scrape-status/index.ts
// Deploy: supabase functions deploy scrape-status
//
// Cek status scraping terakhir & statistik 24 jam.
// Auth: x-cron-secret header atau Bearer service role.

import { serve } from "https://deno.land/std@0.224.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2.45.0";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SERVICE_ROLE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
const CRON_SECRET = Deno.env.get("SCRAPE_CRON_SECRET") ?? "";

function cors(): Record<string, string> {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, x-cron-secret, content-type",
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: { ...cors(), "content-type": "application/json" },
  });
}

async function handler(req: Request): Promise<Response> {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: cors() });
  }

  if (req.method !== "GET") {
    return json({ error: "Method not allowed" }, 405);
  }

  const auth = req.headers.get("authorization") ?? "";
  const cron = req.headers.get("x-cron-secret") ?? "";
  const isAuth = (SERVICE_ROLE && auth === `Bearer ${SERVICE_ROLE}`) ||
    (CRON_SECRET && cron === CRON_SECRET);
  if (!isAuth) {
    return json({ error: "Unauthorized" }, 401);
  }

  const sb = createClient(SUPABASE_URL, SERVICE_ROLE, {
    auth: { persistSession: false },
  });

  const since = new Date(Date.now() - 24 * 3600 * 1000).toISOString();

  try {
    const [lastRuns, todayCount, byStatus, bySource] = await Promise.all([
      sb.from("scrape_runs")
        .select("run_id,started_at,finished_at,status,sources_ok,sources_failed,articles_fetched,articles_saved,elapsed_seconds")
        .order("started_at", { ascending: false })
        .limit(5),
      sb.from("articles")
        .select("id", { count: "exact", head: true })
        .gte("collected_at", since),
      sb.from("articles")
        .select("curation_status")
        .gte("collected_at", since),
      sb.from("articles")
        .select("source_id")
        .gte("collected_at", since),
    ]);

    const statusAgg: Record<string, number> = {};
    for (const row of (byStatus.data ?? []) as Array<{ curation_status: string }>) {
      const s = row.curation_status ?? "unknown";
      statusAgg[s] = (statusAgg[s] ?? 0) + 1;
    }

    // Aggregate source_id → name
    const sourceIds = Array.from(
      new Set(
        ((bySource.data ?? []) as Array<{ source_id: number }>)
          .map((r) => r.source_id)
          .filter((id) => id !== null && id !== undefined),
      ),
    );

    let sourceNameById: Record<number, string> = {};
    if (sourceIds.length > 0) {
      const sourcesRes = await sb
        .from("media_sources")
        .select("id,name")
        .in("id", sourceIds);
      for (const row of (sourcesRes.data ?? []) as Array<{
        id: number;
        name: string;
      }>) {
        sourceNameById[row.id] = row.name;
      }
    }

    const sourceAgg: Record<string, number> = {};
    for (const row of (bySource.data ?? []) as Array<{ source_id: number }>) {
      const name = sourceNameById[row.source_id] ?? "unknown";
      sourceAgg[name] = (sourceAgg[name] ?? 0) + 1;
    }

    return json({
      ok: true,
      now: new Date().toISOString(),
      project: SUPABASE_URL,
      last_runs: lastRuns.data ?? [],
      last_24h: {
        articles_created: todayCount.count ?? 0,
        by_status: statusAgg,
        by_source: sourceAgg,
      },
    });
  } catch (err) {
    return json(
      {
        error: "Query gagal",
        detail: String(err).slice(0, 500),
      },
      500,
    );
  }
}

serve(handler);