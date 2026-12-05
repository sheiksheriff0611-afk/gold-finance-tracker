"""
Persistent MongoDB Atlas / MongoDB storage & synchronization layer for Gold Finance.
Mirrors all 8 application models in real time to MongoDB collections and hydrates
Django's runtime database on startup so data persists across cloud container restarts.
"""
import re
import threading
import time
from decimal import Decimal
from datetime import datetime, date
from urllib.parse import quote, unquote

from django.conf import settings
from django.db import connection, transaction
from django.utils.dateparse import parse_date, parse_datetime
from django.utils import timezone

_lock = threading.RLock()
_client = None
_is_hydrating = threading.local()
_ping_cache = {'ts': 0.0, 'ok': False}
_local_epoch = None
_last_error = ''


def _get_hydrating():
    return getattr(_is_hydrating, 'active', False)


def _set_hydrating(val):
    _is_hydrating.active = val


def _sanitize_error(err):
    msg = re.sub(r'(mongodb(?:\+srv)?://)([^/@\s]+@)', r'\1***@', str(err))
    return msg[:300]


def _normalize_mongo_uri(raw_uri):
    uri = (raw_uri or '').strip().strip('"').strip("'").strip()
    for prefix in ('MONGODB_URI=', 'MONGO_URI=', 'MONGO_URL=', 'DATABASE_URL='):
        if uri.startswith(prefix):
            uri = uri[len(prefix):].strip().strip('"').strip("'").strip()
            break
    if '://' in uri and '@' in uri:
        scheme, rest = uri.split('://', 1)
        last_at = rest.rfind('@')
        if last_at != -1:
            userinfo = rest[:last_at]
            host_and_rest = rest[last_at + 1:]
            if ':' in userinfo:
                user_part, pass_part = userinfo.split(':', 1)
                if '<db_password>' in pass_part or '<password>' in pass_part:
                    raise ValueError(
                        'Your MONGODB_URI still contains the <db_password> placeholder. Replace it with your actual MongoDB Atlas password.'
                    )
                if '<username>' in user_part:
                    raise ValueError(
                        'Your MONGODB_URI still contains the <username> placeholder. Replace it with your actual MongoDB Atlas username.'
                    )
                if any(ch in user_part + pass_part for ch in '@:/?#[] '):
                    user_part = quote(unquote(user_part), safe='')
                    pass_part = quote(unquote(pass_part), safe='')
                    uri = f"{scheme}://{user_part}:{pass_part}@{host_and_rest}"
    return uri


def get_last_error():
    return _last_error


def is_mongo_configured():
    return bool((getattr(settings, 'MONGODB_URI', '') or '').strip())


def get_mongo_db():
    global _client, _last_error
    raw_uri = getattr(settings, 'MONGODB_URI', '')
    if not raw_uri:
        return None

    with _lock:
        if _client is None:
            uri = _normalize_mongo_uri(raw_uri)
            from pymongo import MongoClient
            _client = MongoClient(
                uri,
                serverSelectionTimeoutMS=8000,
                connectTimeoutMS=8000,
                socketTimeoutMS=12000,
            )
        db_name = getattr(settings, 'MONGODB_DB_NAME', 'gold_finance_db') or 'gold_finance_db'
        return _client[db_name]


def is_mongo_connected(force=False):
    global _client, _last_error
    if not is_mongo_configured():
        _last_error = ''
        return False
    now = time.monotonic()
    if not force and (now - _ping_cache['ts']) < 15.0:
        return _ping_cache['ok']
    try:
        db = get_mongo_db()
        db.command('ping')
        _ping_cache['ts'] = now
        _ping_cache['ok'] = True
        _last_error = ''
        return True
    except Exception as e:
        _ping_cache['ts'] = now
        _ping_cache['ok'] = False
        _last_error = _sanitize_error(e)
        with _lock:
            _client = None
        return False


def _bump_epoch(db):
    global _local_epoch
    try:
        res = db['_meta'].find_one_and_update(
            {'_id': 'sync_state'},
            {'$inc': {'epoch': 1}, '$set': {'updated_at': timezone.now().isoformat()}},
            upsert=True,
            return_document=True,
        )
        if res and 'epoch' in res:
            _local_epoch = res['epoch']
    except Exception:
        pass


def _dt_to_str(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


def _parse_dt(val):
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    dt = parse_datetime(str(val))
    if dt and timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _parse_d(val):
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    return parse_date(str(val)[:10])


def _serialize_instance(instance):
    from accounts.models import User, EmployeeTarget
    from tracking.models import WorkShift, LocationPing
    from finance_collections.models import (
        CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog
    )

    if isinstance(instance, User):
        return 'users', {
            '_id': instance.id,
            'id': instance.id,
            'username': instance.username,
            'password': instance.password,
            'email': instance.email or '',
            'first_name': instance.first_name or '',
            'last_name': instance.last_name or '',
            'is_staff': bool(instance.is_staff),
            'is_superuser': bool(instance.is_superuser),
            'is_active': bool(instance.is_active),
            'date_joined': _dt_to_str(instance.date_joined),
            'last_login': _dt_to_str(instance.last_login),
            'role': instance.role,
            'employee_id': instance.employee_id,
            'phone': instance.phone or '',
            'emergency_contact': instance.emergency_contact or '',
            'pan_or_aadhaar': instance.pan_or_aadhaar or '',
            'address': instance.address or '',
            'joining_date': _dt_to_str(instance.joining_date),
            'city': instance.city or '',
            'branch': instance.branch or '',
            'profile_photo': str(instance.profile_photo) if instance.profile_photo else None,
            'assigned_coordinator_id': instance.assigned_coordinator_id,
            'status': instance.status,
            'is_working': bool(instance.is_working),
            'current_latitude': instance.current_latitude,
            'current_longitude': instance.current_longitude,
            'last_location_time': _dt_to_str(instance.last_location_time),
            'gps_enabled': bool(instance.gps_enabled),
            'device_info': instance.device_info or '',
        }

    if isinstance(instance, EmployeeTarget):
        return 'employee_targets', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'period': instance.period,
            'start_date': _dt_to_str(instance.start_date),
            'end_date': _dt_to_str(instance.end_date),
            'gold_target_grams': str(instance.gold_target_grams),
            'cash_target_amount': str(instance.cash_target_amount),
            'created_by_id': instance.created_by_id,
            'created_at': _dt_to_str(instance.created_at),
            'updated_at': _dt_to_str(instance.updated_at),
        }

    if isinstance(instance, WorkShift):
        return 'work_shifts', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'start_time': _dt_to_str(instance.start_time),
            'end_time': _dt_to_str(instance.end_time),
            'start_latitude': instance.start_latitude,
            'start_longitude': instance.start_longitude,
            'end_latitude': instance.end_latitude,
            'end_longitude': instance.end_longitude,
            'is_active': bool(instance.is_active),
            'notes': instance.notes or '',
        }

    if isinstance(instance, LocationPing):
        return 'location_pings', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'shift_id': instance.shift_id,
            'latitude': instance.latitude,
            'longitude': instance.longitude,
            'accuracy': instance.accuracy,
            'activity_type': instance.activity_type,
            'battery_level': instance.battery_level,
            'address_snapshot': instance.address_snapshot or '',
            'timestamp': _dt_to_str(instance.timestamp),
        }

    if isinstance(instance, CustomerVisit):
        return 'customer_visits', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'customer_name': instance.customer_name,
            'customer_mobile': instance.customer_mobile,
            'customer_address': instance.customer_address,
            'visit_datetime': _dt_to_str(instance.visit_datetime),
            'latitude': instance.latitude,
            'longitude': instance.longitude,
            'visit_purpose': instance.visit_purpose,
            'visit_status': instance.visit_status,
            'remarks': instance.remarks or '',
            'created_at': _dt_to_str(instance.created_at),
            'updated_at': _dt_to_str(instance.updated_at),
        }

    if isinstance(instance, GoldCollection):
        return 'gold_collections', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'customer_name': instance.customer_name,
            'customer_mobile': instance.customer_mobile,
            'customer_address': instance.customer_address,
            'jewellery_type': instance.jewellery_type,
            'jewellery_description': instance.jewellery_description or '',
            'gold_weight_grams': str(instance.gold_weight_grams),
            'gold_purity': instance.gold_purity,
            'estimated_value': str(instance.estimated_value),
            'collection_datetime': _dt_to_str(instance.collection_datetime),
            'receipt_number': instance.receipt_number,
            'latitude': instance.latitude,
            'longitude': instance.longitude,
            'jewellery_photo': str(instance.jewellery_photo) if instance.jewellery_photo else None,
            'receipt_photo': str(instance.receipt_photo) if instance.receipt_photo else None,
            'remarks': instance.remarks or '',
            'approval_status': instance.approval_status,
            'verified_by_coordinator_id': instance.verified_by_coordinator_id,
            'verified_at': _dt_to_str(instance.verified_at),
            'approved_by_admin_id': instance.approved_by_admin_id,
            'approved_at': _dt_to_str(instance.approved_at),
            'rejection_remarks': instance.rejection_remarks or '',
            'created_at': _dt_to_str(instance.created_at),
            'updated_at': _dt_to_str(instance.updated_at),
        }

    if isinstance(instance, CashCollection):
        return 'cash_collections', {
            '_id': instance.id,
            'id': instance.id,
            'employee_id': instance.employee_id,
            'customer_name': instance.customer_name,
            'customer_mobile': instance.customer_mobile,
            'customer_address': instance.customer_address or '',
            'cash_amount': str(instance.cash_amount),
            'receipt_number': instance.receipt_number,
            'collection_datetime': _dt_to_str(instance.collection_datetime),
            'latitude': instance.latitude,
            'longitude': instance.longitude,
            'payment_method': instance.payment_method,
            'receipt_photo': str(instance.receipt_photo) if instance.receipt_photo else None,
            'remarks': instance.remarks or '',
            'approval_status': instance.approval_status,
            'verified_by_coordinator_id': instance.verified_by_coordinator_id,
            'verified_at': _dt_to_str(instance.verified_at),
            'approved_by_admin_id': instance.approved_by_admin_id,
            'approved_at': _dt_to_str(instance.approved_at),
            'rejection_remarks': instance.rejection_remarks or '',
            'deposit_status': instance.deposit_status,
            'deposit_date': _dt_to_str(instance.deposit_date),
            'bank_reference': instance.bank_reference or '',
            'reconciliation_remarks': instance.reconciliation_remarks or '',
            'reconciled_by_id': instance.reconciled_by_id,
            'created_at': _dt_to_str(instance.created_at),
            'updated_at': _dt_to_str(instance.updated_at),
        }

    if isinstance(instance, CollectionApprovalLog):
        return 'collection_approval_logs', {
            '_id': instance.id,
            'id': instance.id,
            'collection_type': instance.collection_type,
            'gold_collection_id': instance.gold_collection_id,
            'cash_collection_id': instance.cash_collection_id,
            'action': instance.action,
            'actor_id': instance.actor_id,
            'previous_status': instance.previous_status,
            'new_status': instance.new_status,
            'remarks': instance.remarks or '',
            'timestamp': _dt_to_str(instance.timestamp),
        }

    return None, None


def sync_instance_save(instance):
    if _get_hydrating() or not is_mongo_configured():
        return
    coll_name, doc = _serialize_instance(instance)
    if not coll_name or not doc:
        return
    try:
        db = get_mongo_db()
        if db is None:
            return
        db[coll_name].replace_one({'_id': doc['_id']}, doc, upsert=True)
        _bump_epoch(db)
        _ping_cache['ts'] = time.monotonic()
        _ping_cache['ok'] = True
    except Exception as e:
        print(f"[MongoStore] Save sync warning ({coll_name}): {e}")


def sync_instance_delete(instance):
    if _get_hydrating() or not is_mongo_configured():
        return
    coll_name, doc = _serialize_instance(instance)
    if not coll_name or not doc:
        return
    try:
        db = get_mongo_db()
        if db is None:
            return
        db[coll_name].delete_one({'_id': doc['_id']})
        _bump_epoch(db)
    except Exception as e:
        print(f"[MongoStore] Delete sync warning ({coll_name}): {e}")


def sync_queryset_to_mongo(queryset):
    """Syncs bulk QuerySet updates (.update()) into MongoDB."""
    if _get_hydrating() or not is_mongo_configured():
        return
    try:
        db = get_mongo_db()
        if db is None:
            return
        for obj in queryset:
            coll_name, doc = _serialize_instance(obj)
            if coll_name and doc:
                db[coll_name].replace_one({'_id': doc['_id']}, doc, upsert=True)
        _bump_epoch(db)
    except Exception as e:
        print(f"[MongoStore] Bulk sync warning: {e}")


def has_mongo_users():
    if not is_mongo_configured():
        return False
    try:
        db = get_mongo_db()
        return db['users'].count_documents({}, limit=1) > 0
    except Exception:
        return False


def push_all_to_mongo():
    """Mirrors all local Django database records into MongoDB collections."""
    if not is_mongo_configured():
        return False
    from accounts.models import User, EmployeeTarget
    from tracking.models import WorkShift, LocationPing
    from finance_collections.models import (
        CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog
    )

    try:
        db = get_mongo_db()
        if db is None:
            return False
        models_list = [
            User, EmployeeTarget, WorkShift, LocationPing,
            CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog,
        ]
        for model in models_list:
            for obj in model.objects.all():
                coll_name, doc = _serialize_instance(obj)
                if coll_name and doc:
                    db[coll_name].replace_one({'_id': doc['_id']}, doc, upsert=True)
        _bump_epoch(db)
        _ping_cache['ts'] = time.monotonic()
        _ping_cache['ok'] = True
        return True
    except Exception as e:
        print(f"[MongoStore] Full push error: {e}")
        return False


def _reset_sqlite_sequences():
    if connection.vendor == 'sqlite':
        try:
            with connection.cursor() as cursor:
                tables = [
                    'accounts_user',
                    'accounts_employeetarget',
                    'tracking_workshift',
                    'tracking_locationping',
                    'finance_collections_customervisit',
                    'finance_collections_goldcollection',
                    'finance_collections_cashcollection',
                    'finance_collections_collectionapprovallog',
                ]
                for tbl in tables:
                    cursor.execute(f"SELECT COALESCE(MAX(id), 0) FROM {tbl}")
                    max_id = cursor.fetchone()[0]
                    cursor.execute("DELETE FROM sqlite_sequence WHERE name = %s", [tbl])
                    if max_id > 0:
                        cursor.execute(
                            "INSERT INTO sqlite_sequence (name, seq) VALUES (%s, %s)",
                            [tbl, max_id],
                        )
        except Exception as e:
            print(f"[MongoStore] Sequence reset notice: {e}")


def hydrate_from_mongo():
    """Restores all MongoDB collections into Django's local runtime database."""
    global _local_epoch
    if not is_mongo_configured():
        return False

    from accounts.models import User, EmployeeTarget
    from tracking.models import WorkShift, LocationPing
    from finance_collections.models import (
        CustomerVisit, GoldCollection, CashCollection, CollectionApprovalLog
    )

    with _lock:
        _set_hydrating(True)
        try:
            db = get_mongo_db()
            if db is None:
                return False

            meta = db['_meta'].find_one({'_id': 'sync_state'})
            user_docs = list(db['users'].find().sort('id', 1))
            if not user_docs:
                return False

            with transaction.atomic():
                # Clean dependent tables in reverse FK order so MongoDB is source of truth
                CollectionApprovalLog.objects.all().delete()
                CashCollection.objects.all().delete()
                GoldCollection.objects.all().delete()
                CustomerVisit.objects.all().delete()
                LocationPing.objects.all().delete()
                WorkShift.objects.all().delete()
                EmployeeTarget.objects.all().delete()
                User.objects.all().delete()

                # 1. Users (pass 1 without coordinator FK, pass 2 with coordinator FK)
                coord_links = {}
                for d in user_docs:
                    uid = d['id']
                    coord_links[uid] = d.get('assigned_coordinator_id')
                    User.objects.update_or_create(
                        id=uid,
                        defaults={
                            'username': d['username'],
                            'password': d['password'],
                            'email': d.get('email', ''),
                            'first_name': d.get('first_name', ''),
                            'last_name': d.get('last_name', ''),
                            'is_staff': d.get('is_staff', False),
                            'is_superuser': d.get('is_superuser', False),
                            'is_active': d.get('is_active', True),
                            'date_joined': _parse_dt(d.get('date_joined')) or timezone.now(),
                            'last_login': _parse_dt(d.get('last_login')),
                            'role': d.get('role', 'SALES_EXECUTIVE'),
                            'employee_id': d.get('employee_id'),
                            'phone': d.get('phone', ''),
                            'emergency_contact': d.get('emergency_contact', ''),
                            'pan_or_aadhaar': d.get('pan_or_aadhaar', ''),
                            'address': d.get('address', ''),
                            'joining_date': _parse_d(d.get('joining_date')),
                            'city': d.get('city', ''),
                            'branch': d.get('branch', ''),
                            'profile_photo': d.get('profile_photo') or '',
                            'assigned_coordinator_id': None,
                            'status': d.get('status', 'ACTIVE'),
                            'is_working': d.get('is_working', False),
                            'current_latitude': d.get('current_latitude'),
                            'current_longitude': d.get('current_longitude'),
                            'last_location_time': _parse_dt(d.get('last_location_time')),
                            'gps_enabled': d.get('gps_enabled', False),
                            'device_info': d.get('device_info', ''),
                        },
                    )

                valid_user_ids = {d['id'] for d in user_docs}
                for uid, cid in coord_links.items():
                    if cid and cid in valid_user_ids:
                        User.objects.filter(id=uid).update(assigned_coordinator_id=cid)

                # 2. EmployeeTargets
                for d in db['employee_targets'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = EmployeeTarget.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'period': d.get('period', 'MONTHLY'),
                            'start_date': _parse_d(d.get('start_date')),
                            'end_date': _parse_d(d.get('end_date')),
                            'gold_target_grams': Decimal(str(d.get('gold_target_grams', '0'))),
                            'cash_target_amount': Decimal(str(d.get('cash_target_amount', '0'))),
                            'created_by_id': d.get('created_by_id') if d.get('created_by_id') in valid_user_ids else None,
                        },
                    )
                    if d.get('created_at'):
                        EmployeeTarget.objects.filter(id=obj.id).update(
                            created_at=_parse_dt(d['created_at']),
                            updated_at=_parse_dt(d.get('updated_at')) or _parse_dt(d['created_at']),
                        )

                # 3. WorkShifts
                shift_ids = set()
                for d in db['work_shifts'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = WorkShift.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'end_time': _parse_dt(d.get('end_time')),
                            'start_latitude': d.get('start_latitude'),
                            'start_longitude': d.get('start_longitude'),
                            'end_latitude': d.get('end_latitude'),
                            'end_longitude': d.get('end_longitude'),
                            'is_active': d.get('is_active', False),
                            'notes': d.get('notes', ''),
                        },
                    )
                    shift_ids.add(obj.id)
                    if d.get('start_time'):
                        WorkShift.objects.filter(id=obj.id).update(start_time=_parse_dt(d['start_time']))

                # 4. LocationPings
                for d in db['location_pings'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = LocationPing.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'shift_id': d.get('shift_id') if d.get('shift_id') in shift_ids else None,
                            'latitude': d['latitude'],
                            'longitude': d['longitude'],
                            'accuracy': d.get('accuracy', 10.0),
                            'activity_type': d.get('activity_type', 'PERIODIC_PING'),
                            'battery_level': d.get('battery_level'),
                            'address_snapshot': d.get('address_snapshot', ''),
                        },
                    )
                    if d.get('timestamp'):
                        LocationPing.objects.filter(id=obj.id).update(timestamp=_parse_dt(d['timestamp']))

                # 5. CustomerVisits
                for d in db['customer_visits'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = CustomerVisit.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'customer_name': d['customer_name'],
                            'customer_mobile': d['customer_mobile'],
                            'customer_address': d['customer_address'],
                            'visit_datetime': _parse_dt(d.get('visit_datetime')) or timezone.now(),
                            'latitude': d.get('latitude'),
                            'longitude': d.get('longitude'),
                            'visit_purpose': d.get('visit_purpose', 'GOLD_COLLECTION'),
                            'visit_status': d.get('visit_status', 'COMPLETED'),
                            'remarks': d.get('remarks', ''),
                        },
                    )
                    if d.get('created_at'):
                        CustomerVisit.objects.filter(id=obj.id).update(
                            created_at=_parse_dt(d['created_at']),
                            updated_at=_parse_dt(d.get('updated_at')) or _parse_dt(d['created_at']),
                        )

                # 6. GoldCollections
                gold_ids = set()
                for d in db['gold_collections'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = GoldCollection.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'customer_name': d['customer_name'],
                            'customer_mobile': d['customer_mobile'],
                            'customer_address': d['customer_address'],
                            'jewellery_type': d.get('jewellery_type', 'BANGLES'),
                            'jewellery_description': d.get('jewellery_description', ''),
                            'gold_weight_grams': Decimal(str(d.get('gold_weight_grams', '0'))),
                            'gold_purity': d.get('gold_purity', '22K'),
                            'estimated_value': Decimal(str(d.get('estimated_value', '0'))),
                            'collection_datetime': _parse_dt(d.get('collection_datetime')) or timezone.now(),
                            'receipt_number': d['receipt_number'],
                            'latitude': d.get('latitude'),
                            'longitude': d.get('longitude'),
                            'jewellery_photo': d.get('jewellery_photo') or '',
                            'receipt_photo': d.get('receipt_photo') or '',
                            'remarks': d.get('remarks', ''),
                            'approval_status': d.get('approval_status', 'PENDING'),
                            'verified_by_coordinator_id': d.get('verified_by_coordinator_id') if d.get('verified_by_coordinator_id') in valid_user_ids else None,
                            'verified_at': _parse_dt(d.get('verified_at')),
                            'approved_by_admin_id': d.get('approved_by_admin_id') if d.get('approved_by_admin_id') in valid_user_ids else None,
                            'approved_at': _parse_dt(d.get('approved_at')),
                            'rejection_remarks': d.get('rejection_remarks', ''),
                        },
                    )
                    gold_ids.add(obj.id)
                    if d.get('created_at'):
                        GoldCollection.objects.filter(id=obj.id).update(
                            created_at=_parse_dt(d['created_at']),
                            updated_at=_parse_dt(d.get('updated_at')) or _parse_dt(d['created_at']),
                        )

                # 7. CashCollections
                cash_ids = set()
                for d in db['cash_collections'].find():
                    if d.get('employee_id') not in valid_user_ids:
                        continue
                    obj, _ = CashCollection.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'employee_id': d['employee_id'],
                            'customer_name': d['customer_name'],
                            'customer_mobile': d['customer_mobile'],
                            'customer_address': d.get('customer_address', ''),
                            'cash_amount': Decimal(str(d.get('cash_amount', '0'))),
                            'receipt_number': d['receipt_number'],
                            'collection_datetime': _parse_dt(d.get('collection_datetime')) or timezone.now(),
                            'latitude': d.get('latitude'),
                            'longitude': d.get('longitude'),
                            'payment_method': d.get('payment_method', 'CASH_HANDOVER'),
                            'receipt_photo': d.get('receipt_photo') or '',
                            'remarks': d.get('remarks', ''),
                            'approval_status': d.get('approval_status', 'PENDING'),
                            'verified_by_coordinator_id': d.get('verified_by_coordinator_id') if d.get('verified_by_coordinator_id') in valid_user_ids else None,
                            'verified_at': _parse_dt(d.get('verified_at')),
                            'approved_by_admin_id': d.get('approved_by_admin_id') if d.get('approved_by_admin_id') in valid_user_ids else None,
                            'approved_at': _parse_dt(d.get('approved_at')),
                            'rejection_remarks': d.get('rejection_remarks', ''),
                            'deposit_status': d.get('deposit_status', 'IN_HAND'),
                            'deposit_date': _parse_dt(d.get('deposit_date')),
                            'bank_reference': d.get('bank_reference', ''),
                            'reconciliation_remarks': d.get('reconciliation_remarks', ''),
                            'reconciled_by_id': d.get('reconciled_by_id') if d.get('reconciled_by_id') in valid_user_ids else None,
                        },
                    )
                    cash_ids.add(obj.id)
                    if d.get('created_at'):
                        CashCollection.objects.filter(id=obj.id).update(
                            created_at=_parse_dt(d['created_at']),
                            updated_at=_parse_dt(d.get('updated_at')) or _parse_dt(d['created_at']),
                        )

                # 8. CollectionApprovalLogs
                for d in db['collection_approval_logs'].find():
                    gid = d.get('gold_collection_id') if d.get('gold_collection_id') in gold_ids else None
                    cid = d.get('cash_collection_id') if d.get('cash_collection_id') in cash_ids else None
                    obj, _ = CollectionApprovalLog.objects.update_or_create(
                        id=d['id'],
                        defaults={
                            'collection_type': d.get('collection_type', 'GOLD'),
                            'gold_collection_id': gid,
                            'cash_collection_id': cid,
                            'action': d.get('action', 'SUBMITTED'),
                            'actor_id': d.get('actor_id') if d.get('actor_id') in valid_user_ids else None,
                            'previous_status': d.get('previous_status', ''),
                            'new_status': d.get('new_status', ''),
                            'remarks': d.get('remarks', ''),
                        },
                    )
                    if d.get('timestamp'):
                        CollectionApprovalLog.objects.filter(id=obj.id).update(timestamp=_parse_dt(d['timestamp']))

            _reset_sqlite_sequences()
            _local_epoch = meta.get('epoch') if meta else 0
            _ping_cache['ts'] = time.monotonic()
            _ping_cache['ok'] = True
            return True
        except Exception as e:
            print(f"[MongoStore] Hydration error: {e}")
            return False
        finally:
            _set_hydrating(False)


def sync_if_remote_changed():
    """If another worker or external process modified MongoDB, re-hydrate locally."""
    global _local_epoch
    if not is_mongo_configured() or _local_epoch is None:
        return
    try:
        db = get_mongo_db()
        if db is None:
            return
        meta = db['_meta'].find_one({'_id': 'sync_state'})
        remote_epoch = meta.get('epoch') if meta else None
        if remote_epoch is not None and remote_epoch != _local_epoch:
            hydrate_from_mongo()
    except Exception:
        pass
