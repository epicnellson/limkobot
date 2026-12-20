-- Rollback for 018_media_assets.sql. Objects in Supabase Storage are not
-- deleted by SQL; remove them from the bucket before dropping the table.

DROP INDEX IF EXISTS ux_media_assets_owner_sha256;
DROP INDEX IF EXISTS ix_media_assets_owner_kind;
DROP TABLE IF EXISTS media_assets;
