BEGIN;

-- New accounts wait for an admin. Existing accounts keep their status.
ALTER TABLE "Users" ALTER COLUMN account_status SET DEFAULT 'pending';

-- The last 30-second time step whose 2FA code was accepted. Codes from this step or earlier are refused.
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS totp_last_step BIGINT;

-- The row trigger does not fire on TRUNCATE, so the audit log needs a statement trigger as well.
DROP TRIGGER IF EXISTS audit_log_no_truncate ON "AuditLog";
CREATE TRIGGER audit_log_no_truncate
BEFORE TRUNCATE ON "AuditLog"
FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_log_modification();

COMMIT;
