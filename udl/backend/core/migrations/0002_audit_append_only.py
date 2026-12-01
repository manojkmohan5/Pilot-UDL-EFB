"""The audit trail is append-only at the database level: UPDATE and DELETE are refused."""
from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION core_auditevent_readonly() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Audit events are append-only (% refused)', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER core_auditevent_readonly
    BEFORE UPDATE OR DELETE ON core_auditevent
    FOR EACH ROW EXECUTE FUNCTION core_auditevent_readonly();
"""

BACKWARD = """
DROP TRIGGER IF EXISTS core_auditevent_readonly ON core_auditevent;
DROP FUNCTION IF EXISTS core_auditevent_readonly();
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
