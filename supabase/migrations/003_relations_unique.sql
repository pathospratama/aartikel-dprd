-- supabase/migrations/003_relations_unique.sql
ALTER TABLE public.article_categories
  ADD CONSTRAINT uq_article_categories UNIQUE (article_id, category_slug);
ALTER TABLE public.article_commissions
  ADD CONSTRAINT uq_article_commissions UNIQUE (article_id, commission_code);
ALTER TABLE public.article_factions
  ADD CONSTRAINT uq_article_factions UNIQUE (article_id, faction_code);
ALTER TABLE public.article_dapils
  ADD CONSTRAINT uq_article_dapils UNIQUE (article_id, dapil_number);
ALTER TABLE public.article_members
  ADD CONSTRAINT uq_article_members UNIQUE (article_id, member_id);