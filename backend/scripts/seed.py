#!/usr/bin/env python
"""
Seed the database with merchants and initial credit entries.
Run: python scripts/seed.py
Or:  python manage.py shell < scripts/seed.py
"""
import os
import sys
import django

# Bootstrap Django when run as a standalone script
if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')
    django.setup()

from apps.merchants.models import Merchant, LedgerEntry  # noqa: E402


MERCHANTS = [
    {'name': 'Riya Designs Studio', 'email': 'riya@riyadesigns.in'},
    {'name': 'CodeCraft Labs', 'email': 'hello@codecraftlabs.io'},
    {'name': 'Priya Content Co', 'email': 'priya@priyacontent.com'},
]

# (merchant_email, amount_paise, description)
CREDITS = [
    ('riya@riyadesigns.in',       500_000, 'Client payment: Logo design USD 600'),
    ('riya@riyadesigns.in',       350_000, 'Client payment: Brand kit USD 420'),
    ('riya@riyadesigns.in',       200_000, 'Client payment: Banner set USD 240'),
    ('hello@codecraftlabs.io', 1_000_000, 'Client payment: API project USD 1200'),
    ('hello@codecraftlabs.io',   800_000, 'Client payment: React dashboard USD 960'),
    ('priya@priyacontent.com',   250_000, 'Client payment: Blog series USD 300'),
    ('priya@priyacontent.com',   175_000, 'Client payment: Newsletter USD 210'),
]


def run():
    print("=== Seeding merchants ===")
    for data in MERCHANTS:
        merchant, created = Merchant.objects.get_or_create(
            email=data['email'], defaults={'name': data['name']}
        )
        status = 'created' if created else 'already exists'
        print(f"  {merchant.name} [{status}]")

    print("\n=== Seeding credits ===")
    for email, amount, desc in CREDITS:
        merchant = Merchant.objects.get(email=email)
        entry, created = LedgerEntry.objects.get_or_create(
            merchant=merchant,
            entry_type='credit',
            description=desc,
            defaults={'amount_paise': amount},
        )
        if created:
            print(f"  +{amount:,}p to {merchant.name}: {desc}")
        else:
            print(f"  (skipped duplicate) {merchant.name}: {desc}")

    print("\n=== Final balances ===")
    for merchant in Merchant.objects.all():
        avail = merchant.available_balance_paise()
        held = merchant.held_balance_paise()
        print(f"  {merchant.name}: available={avail:,}p  held={held:,}p")

    print("\nSeed complete.")


if __name__ == '__main__':
    run()
