-- Tabel log setiap run pipeline
CREATE TABLE IF NOT EXISTS public.scrape_runs (
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT NOT NULL UNIQUE,
  started_at TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ,
  elapsed_seconds NUMERIC(10,1),
  sources_total INT DEFAULT 0,
  sources_ok INT DEFAULT 0,
  sources_failed INT DEFAULT 0,
  articles_fetched INT DEFAULT 0,
  articles_saved INT DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'running'
    CHECK (status IN ('running','success','partial','failed')),
  metadata JSONB DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_scrape_runs_started
  ON public.scrape_runs (started_at DESC);
CREATE INDEX IF NOT EXISTS idx_scrape_runs_status
  ON public.scrape_runs (status);

-- RLS: hanya service_role yang boleh tulis
ALTER TABLE public.scrape_runs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "service_role_all_scrape_runs" ON public.scrape_runs;
CREATE POLICY "service_role_all_scrape_runs"
  ON public.scrape_runs FOR ALL
  USING (auth.role() = 'service_role')
  WITH CHECK (auth.role() = 'service_role');

-- Retention: hapus log > 90 hari (opsional via cron lain)