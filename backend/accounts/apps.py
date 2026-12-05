from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'accounts'

    def ready(self):
        from django.db.models.signals import post_save, post_delete
        from .models import User, EmployeeTarget
        from tracking.models import WorkShift, LocationPing
        from finance_collections.models import (
            CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog
        )
        from gold_tracker.mongo_store import sync_instance_save, sync_instance_delete

        def _on_save(sender, instance, **kwargs):
            sync_instance_save(instance)

        def _on_delete(sender, instance, **kwargs):
            sync_instance_delete(instance)

        tracked_models = [
            User, EmployeeTarget, WorkShift, LocationPing,
            CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog,
        ]
        for model in tracked_models:
            post_save.connect(_on_save, sender=model, dispatch_uid=f"mongo_save_{model.__name__}")
            post_delete.connect(_on_delete, sender=model, dispatch_uid=f"mongo_del_{model.__name__}")
