import sentry.db.models.fields.bounded
from django.db import migrations

from sentry.new_migrations.migrations import CheckedMigration
from sentry.new_migrations.monkey.special import SafeRunSQL

# Django's generated names for the indexes and constraints on each column. After the swap
# each name describes the column it is attached to, so later migrations that drop the
# narrow column's index or unique constraint by name don't hit the wide column's.
REPOSITORY_ID_INDEX = "sentry_comm_reposit_da31f2_idx"
# This index has name = sentry_commit_repository_id_2d25b4d8949fca93_uniq in US.
REPOSITORY_ID_UNIQUE = "sentry_commit_repository_id_key_7f948336_uniq"
REPOSITORY_ID_CHECK = "sentry_commit_repository_id_check"

# New index names are consistent in all regions.
NEW_REPOSITORY_ID_INDEX = "sentry_comm_new_rep_002dfe_idx"
NEW_REPOSITORY_ID_UNIQUE = "sentry_commit_new_repository_id_key_4b0e0740_uniq"
NEW_REPOSITORY_ID_CHECK = "sentry_commit_new_repository_id_check"

# Placeholder names used while two objects trade names.
TMP_INDEX = "sentry_commit_swap_tmp_idx"
TMP_UNIQUE = "sentry_commit_swap_tmp_uniq"

# `migrations run` ignores django_migrations, so a manual re-run would swap the columns back.
# The guard compares attnum, which a rename keeps: the original repository_id has the lower one.
# The original repository_id index has a different name in US because it was created with south.
# so indexes are found by column rather than by name.
SWAP_SQL = f"""
DO $$
DECLARE
    repository_id_attnum smallint;
    new_repository_id_attnum smallint;
    key_attnum smallint;
    date_added_attnum smallint;
    old_index_name text;
    old_unique_name text;
    old_check_name text;
    twin_index_is_usable boolean;
BEGIN
    -- Waiting here queues every statement on a hot table, so give up fast; re-run on timeout.
    SET LOCAL lock_timeout = '5s';
    LOCK TABLE "sentry_commit" IN ACCESS EXCLUSIVE MODE;

    SELECT attnum INTO STRICT repository_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'repository_id';

    SELECT attnum INTO STRICT new_repository_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'new_repository_id';

    IF repository_id_attnum > new_repository_id_attnum THEN
        RAISE NOTICE 'sentry_commit.repository_id is already the wide column; nothing to do';
        RETURN;
    END IF;

    SELECT attnum INTO STRICT key_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'key';

    SELECT attnum INTO STRICT date_added_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'date_added';

    -- The twins 1239 built on new_repository_id must exist before they take over.
    SELECT indisvalid AND indisready INTO twin_index_is_usable
    FROM pg_index
    WHERE indexrelid = to_regclass('{NEW_REPOSITORY_ID_INDEX}');

    IF twin_index_is_usable IS NOT TRUE THEN
        RAISE EXCEPTION '{NEW_REPOSITORY_ID_INDEX} is missing or invalid; rerun 1239 first';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'sentry_commit'::regclass
          AND contype = 'u'
          AND conname = '{NEW_REPOSITORY_ID_UNIQUE}'
    ) THEN
        RAISE EXCEPTION '{NEW_REPOSITORY_ID_UNIQUE} is missing; rerun 1239 first';
    END IF;

    SELECT index_class.relname INTO STRICT old_index_name
    FROM pg_index
    JOIN pg_class index_class ON index_class.oid = pg_index.indexrelid
    WHERE pg_index.indrelid = 'sentry_commit'::regclass
      AND NOT pg_index.indisunique
      AND pg_index.indnatts = 2
      AND pg_index.indkey[0] = repository_id_attnum
      AND pg_index.indkey[1] = date_added_attnum;

    SELECT conname INTO STRICT old_unique_name
    FROM pg_constraint
    WHERE conrelid = 'sentry_commit'::regclass
      AND contype = 'u'
      AND conkey = ARRAY[repository_id_attnum, key_attnum];

    SELECT conname INTO old_check_name
    FROM pg_constraint
    WHERE conrelid = 'sentry_commit'::regclass
      AND contype = 'c'
      AND conkey = ARRAY[repository_id_attnum];

    -- swap column names
    ALTER TABLE "sentry_commit" RENAME COLUMN "repository_id" TO "repository_id_tmp";
    ALTER TABLE "sentry_commit" RENAME COLUMN "new_repository_id" TO "repository_id";
    ALTER TABLE "sentry_commit" RENAME COLUMN "repository_id_tmp" TO "new_repository_id";

    -- The narrow column stops being written before it is dropped.
    ALTER TABLE "sentry_commit" ALTER COLUMN "new_repository_id" DROP NOT NULL;

    -- Trade names through a placeholder: the old index may already hold the name the twin takes.
    ALTER INDEX "{NEW_REPOSITORY_ID_INDEX}" RENAME TO "{TMP_INDEX}";
    EXECUTE format('ALTER INDEX %I RENAME TO %I', old_index_name, '{NEW_REPOSITORY_ID_INDEX}');
    ALTER INDEX "{TMP_INDEX}" RENAME TO "{REPOSITORY_ID_INDEX}";

    -- Renaming a unique constraint renames its backing index too.
    ALTER TABLE "sentry_commit"
        RENAME CONSTRAINT "{NEW_REPOSITORY_ID_UNIQUE}" TO "{TMP_UNIQUE}";
    EXECUTE format(
        'ALTER TABLE "sentry_commit" RENAME CONSTRAINT %I TO %I',
        old_unique_name, '{NEW_REPOSITORY_ID_UNIQUE}'
    );
    ALTER TABLE "sentry_commit" RENAME CONSTRAINT "{TMP_UNIQUE}" TO "{REPOSITORY_ID_UNIQUE}";

    IF old_check_name IS NOT NULL THEN
        EXECUTE format(
            'ALTER TABLE "sentry_commit" RENAME CONSTRAINT %I TO %I',
            old_check_name, '{NEW_REPOSITORY_ID_CHECK}'
        );
    END IF;
END $$;
"""

# For tests and local work, not used in production.
UNSWAP_SQL = f"""
DO $$
DECLARE
    repository_id_attnum smallint;
    new_repository_id_attnum smallint;
BEGIN
    LOCK TABLE "sentry_commit" IN ACCESS EXCLUSIVE MODE;

    SELECT attnum INTO STRICT repository_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'repository_id';

    SELECT attnum INTO STRICT new_repository_id_attnum
    FROM pg_attribute
    WHERE attrelid = 'sentry_commit'::regclass AND attname = 'new_repository_id';

    IF repository_id_attnum < new_repository_id_attnum THEN
        RAISE NOTICE 'sentry_commit.repository_id is already the narrow column; nothing to do';
        RETURN;
    END IF;

    ALTER TABLE "sentry_commit" ALTER COLUMN "new_repository_id" SET NOT NULL;

    ALTER TABLE "sentry_commit" RENAME COLUMN "new_repository_id" TO "repository_id_tmp";
    ALTER TABLE "sentry_commit" RENAME COLUMN "repository_id" TO "new_repository_id";
    ALTER TABLE "sentry_commit" RENAME COLUMN "repository_id_tmp" TO "repository_id";

    ALTER INDEX "{REPOSITORY_ID_INDEX}" RENAME TO "{TMP_INDEX}";
    ALTER INDEX "{NEW_REPOSITORY_ID_INDEX}" RENAME TO "{REPOSITORY_ID_INDEX}";
    ALTER INDEX "{TMP_INDEX}" RENAME TO "{NEW_REPOSITORY_ID_INDEX}";

    ALTER TABLE "sentry_commit" RENAME CONSTRAINT "{REPOSITORY_ID_UNIQUE}" TO "{TMP_UNIQUE}";
    ALTER TABLE "sentry_commit"
        RENAME CONSTRAINT "{NEW_REPOSITORY_ID_UNIQUE}" TO "{REPOSITORY_ID_UNIQUE}";
    ALTER TABLE "sentry_commit" RENAME CONSTRAINT "{TMP_UNIQUE}" TO "{NEW_REPOSITORY_ID_UNIQUE}";

    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'sentry_commit'::regclass AND conname = '{NEW_REPOSITORY_ID_CHECK}'
    ) THEN
        ALTER TABLE "sentry_commit"
            RENAME CONSTRAINT "{NEW_REPOSITORY_ID_CHECK}" TO "{REPOSITORY_ID_CHECK}";
    END IF;
END $$;
"""


class Migration(CheckedMigration):
    # This flag is used to mark that a migration shouldn't be automatically run in production.
    # This should only be used for operations where it's safe to run the migration after your
    # code has deployed. So this should not be used for most operations that alter the schema
    # of a table.
    # Here are some things that make sense to mark as post deployment:
    # - Large data migrations. Typically we want these to be run manually so that they can be
    #   monitored and not block the deploy for a long period of time while they run.
    # - Adding indexes to large tables. Since this can take a long time, we'd generally prefer to
    #   run this outside deployments so that we don't block them. Note that while adding an index
    #   is a schema change, it's completely safe to run the operation after the code has deployed.
    # Once deployed, run these manually via: https://develop.sentry.dev/database-migrations/#migration-deployment

    is_post_deployment = True

    # The base class opts out of transactions for long-running backfills. This one is the
    # opposite: stopping between the renames leaves the table with no repository_id at all.
    atomic = True

    dependencies = [
        ("sentry", "1291_delete_target_sample_rate_project_options"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                SafeRunSQL(
                    SWAP_SQL,
                    reverse_sql=UNSWAP_SQL,
                    hints={"tables": ["sentry_commit"]},
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="commit",
                    name="repository_id",
                    field=sentry.db.models.fields.bounded.BoundedBigIntegerField(),
                ),
                migrations.AlterField(
                    model_name="commit",
                    name="new_repository_id",
                    field=sentry.db.models.fields.bounded.BoundedPositiveIntegerField(null=True),
                ),
            ],
        ),
    ]
