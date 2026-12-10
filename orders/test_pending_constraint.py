from django.db import IntegrityError, transaction
from django.test import TestCase
from django.test import TransactionTestCase
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from unittest import skipUnless

from accounts.models import User
from .models import Order


class PendingOrderConstraintTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('09123450001')
        self.other = User.objects.create_user('09123450002')

    def create(self, number, status='pending', user=None):
        return Order.objects.create(user=user or self.user, order_number=number,
                                    original_price=100, total_price=100, status=status)

    def test_database_rejects_second_pending_order(self):
        self.create('first')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create('second')
        self.create('other-user', user=self.other)

    def test_multiple_completed_orders_and_reuse_after_payment(self):
        first = self.create('first')
        Order.objects.filter(pk=first.pk).update(status='paid')
        self.create('second')
        self.create('third', status='paid')
        self.create('fourth', status='cancelled')
        first.refresh_from_db()
        self.assertIsNone(first.pending_user_key)

    def test_queryset_update_cannot_bypass_constraint(self):
        self.create('first')
        second = self.create('second', status='paid')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.filter(pk=second.pk).update(status='pending')

    def test_user_change_cannot_bypass_constraint(self):
        self.create('first')
        second = self.create('second', user=self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.filter(pk=second.pk).update(user=self.user)


@skipUnless(connection.vendor == 'mysql', 'Historical partial constraint is unenforced on MySQL only')
class PendingMigrationSafetyTests(TransactionTestCase):
    def test_existing_duplicates_stop_migration_without_changing_orders(self):
        self.assertTrue(connection.settings_dict['NAME'].startswith('test_'))
        old = [('orders', '0006_order_tracking_code')]
        new = [('orders', '0007_mysql_pending_uniqueness')]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        User = apps.get_model('accounts', 'User')
        Order = apps.get_model('orders', 'Order')
        user = User.objects.create(phone_number='09123450003', password='test-only')
        kwargs = dict(user_id=user.pk, original_price=100, total_price=100)
        Order.objects.create(order_number='duplicate-first', **kwargs)
        second = Order.objects.create(order_number='duplicate-second', **kwargs)
        try:
            with self.assertRaisesRegex(RuntimeError, 'Duplicate pending orders'):
                MigrationExecutor(connection).migrate(new)
            self.assertEqual(Order.objects.filter(user_id=user.pk, status='pending').count(), 2)
        finally:
            # Disposable test database only: restore schema for subsequent tests.
            Order.objects.filter(pk=second.pk).delete()
            MigrationExecutor(connection).migrate(new)
