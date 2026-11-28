BEGIN;

-- New registered accounts get their id from a sequence.
CREATE SEQUENCE IF NOT EXISTS safechat_user_id_seq;
ALTER TABLE "Users" ALTER COLUMN id SET DEFAULT nextval('safechat_user_id_seq');
ALTER SEQUENCE safechat_user_id_seq OWNED BY "Users".id;
SELECT setval('safechat_user_id_seq', COALESCE(MAX(id), 0) + 1, false)
FROM "Users";

-- Optional TOTP two-factor authentication per user.
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS totp_secret TEXT;
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT FALSE;

-- Policies for local password-sharing detection and our trained offensive language model.
INSERT INTO "Policies" (name, warn_threshold, block_threshold) VALUES
    ('password sharing', 0.5, NULL),
    ('offensive language', 0.5, 0.85)
ON CONFLICT (name) DO NOTHING;

-- Tamper-evident, append-only audit log.
ALTER TABLE "AuditLog" ADD COLUMN IF NOT EXISTS prev_hash TEXT;
ALTER TABLE "AuditLog" ADD COLUMN IF NOT EXISTS entry_hash TEXT;

CREATE OR REPLACE FUNCTION prevent_audit_log_modification()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'AuditLog is append-only and cannot be modified or deleted.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_no_modify ON "AuditLog";
CREATE TRIGGER audit_log_no_modify
BEFORE UPDATE OR DELETE ON "AuditLog"
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_modification();

COMMIT;

SELECT id, name, email, role, totp_enabled FROM "Users" ORDER BY id;
SELECT * FROM "Policies" WHERE name = 'password sharing';
