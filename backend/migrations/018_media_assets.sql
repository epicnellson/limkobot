-- Private media assets (Part C1): files attached to menu items or documents.

CREATE TABLE IF NOT EXISTS media_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_type VARCHAR(40) NOT NULL,
    owner_id VARCHAR(120) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    storage_path VARCHAR(500) NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    attachable BOOLEAN NOT NULL DEFAULT TRUE,
    visibility VARCHAR(16) NOT NULL DEFAULT 'student',
    whatsapp_media_id VARCHAR(200) NULL,
    media_id_cached_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_media_assets_kind CHECK (kind IN ('image', 'document')),
    CONSTRAINT ck_media_assets_visibility
        CHECK (visibility IN ('student', 'internal'))
);

CREATE INDEX IF NOT EXISTS ix_media_assets_owner_kind
    ON media_assets (owner_type, owner_id, kind);

CREATE UNIQUE INDEX IF NOT EXISTS ux_media_assets_owner_sha256
    ON media_assets (owner_type, owner_id, sha256);
