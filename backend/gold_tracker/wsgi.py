"""
WSGI config for gold_tracker project.
"""
import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'gold_tracker.settings')

application = get_wsgi_application()

# Automatically run any pending migrations, hydrate from MongoDB if configured, & seed admin on boot
try:
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    if plan:
        print(f"⚡ [STARTUP] Applying {len(plan)} pending database migration(s)...")
        call_command('migrate', interactive=False)
        print("✓ [STARTUP] All migrations applied successfully.")

    from gold_tracker import mongo_store
    hydrated = False
    if mongo_store.is_mongo_configured() and mongo_store.has_mongo_users():
        print("⚡ [STARTUP] Hydrating persistent records from MongoDB...")
        hydrated = mongo_store.hydrate_from_mongo()
        if hydrated:
            print("✓ [STARTUP] MongoDB records hydrated successfully.")

    from accounts.models import User
    if not User.objects.filter(username='admin').exists():
        print("⚡ [STARTUP] Seeding admin and initial test users...")
        try:
            import seed_data
            seed_data.seed()
            print("✓ [STARTUP] Database seeded successfully.")
        except Exception as seed_err:
            print(f"Warning seeding database: {seed_err}")
            admin_user = User.objects.create_superuser('admin', 'admin@goldfinance.com', 'admin123')
            admin_user.role = 'ADMIN'
            admin_user.employee_id = 'ADM-1001'
            admin_user.status = 'ACTIVE'
            admin_user.save()
            print("✓ [STARTUP] Superuser 'admin' created directly.")

    if mongo_store.is_mongo_configured() and not hydrated:
        print("⚡ [STARTUP] Mirroring initial records into MongoDB...")
        mongo_store.push_all_to_mongo()
except Exception as e:
    print(f"Startup database initialization notice: {e}")
