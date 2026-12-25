BEGIN;

-- Edited and deleted messages keep their row, so reports still point to them.
ALTER TABLE "Messages" ADD COLUMN IF NOT EXISTS edited_at TIMESTAMPTZ;
ALTER TABLE "Messages" ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

COMMIT;
