-- WAJIB: kolom link_hash UNIQUE untuk upsert idempotent
ALTER TABLE public.articles
  ADD COLUMN IF NOT EXISTS link_hash TEXT;

-- Backfill untuk baris lama
UPDATE public.articles
   SET link_hash = substr(md5(lower(trim(link))), 1, 32)
 WHERE link_hash IS NULL AND link IS NOT NULL;

-- Unique constraint → on_conflict="link_hash" bekerja
DROP INDEX IF EXISTS uq_articles_link_hash;
CREATE UNIQUE INDEX uq_articles_link_hash
  ON public.articles (link_hash)
  WHERE link_hash IS NOT NULL;

-- Index untuk query cepat
CREATE INDEX IF NOT EXISTS idx_articles_created_at
  ON public.articles (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_source_name
  ON public.articles (source_name);
CREATE INDEX IF NOT EXISTS idx_articles_curation_status
  ON public.articles (curation_status);
CREATE INDEX IF NOT EXISTS idx_articles_relevance
  ON public.articles (relevance_score DESC);