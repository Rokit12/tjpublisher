from django.db import migrations

CATEGORIES = ["Fiction", "Short stories", "Romance", "Business", "Biography", "Children", "Faith", "Farming", "Food", "School"]


def add_categories(apps, schema_editor):
    Category = apps.get_model("store", "Category")
    for position, name in enumerate(CATEGORIES, 1):
        Category.objects.create(name=name, position=position)


def lock_activity(apps, schema_editor):
    """Make the activity log append-only in the database itself."""
    if schema_editor.connection.vendor == "sqlite":
        for action in ("UPDATE", "DELETE"):
            schema_editor.execute(f"CREATE TRIGGER activity_no_{action.lower()} BEFORE {action} ON store_activity BEGIN SELECT RAISE(ABORT, 'activity is read-only'); END")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE FUNCTION activity_read_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'activity is read-only' USING ERRCODE = 'integrity_constraint_violation'; END $$")
        schema_editor.execute("CREATE TRIGGER activity_no_change BEFORE UPDATE OR DELETE ON store_activity FOR EACH ROW EXECUTE FUNCTION activity_read_only()")


def unlock_activity(apps, schema_editor):
    if schema_editor.connection.vendor == "sqlite":
        for action in ("update", "delete"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS activity_no_{action}")
    elif schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER IF EXISTS activity_no_change ON store_activity")
        schema_editor.execute("DROP FUNCTION IF EXISTS activity_read_only()")


class Migration(migrations.Migration):
    dependencies = [("store", "0001_initial")]
    operations = [
        migrations.RunPython(add_categories, migrations.RunPython.noop),
        migrations.RunPython(lock_activity, unlock_activity),
    ]
