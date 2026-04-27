from django.db import models
from django.db.models import Sum, Q


class Merchant(models.Model):
    name = models.CharField(max_length=255)
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def available_balance_paise(self) -> int:
        """
        Net spendable balance: sum of ALL ledger entries including debit_held.
        debit_held has a negative amount, so it correctly reduces available funds.

        Why this beats the naive formula (credit+settled+returned only):
        Excluding debit_held means a second concurrent request can also pass the
        balance check after the first request's hold is committed — causing overdraft.
        Including debit_held here AND in the view's check-before-deduct is what
        makes the SELECT FOR UPDATE lock actually work.
        """
        result = self.ledger_entries.aggregate(total=Sum('amount_paise'))
        return result['total'] or 0

    def held_balance_paise(self) -> int:
        """
        Funds locked in payouts that are still pending or processing.
        Uses payout FK status rather than just entry_type so that
        debit_held entries for failed/completed payouts are excluded.
        """
        result = self.ledger_entries.filter(
            entry_type='debit_held',
            payout__status__in=['pending', 'processing'],
        ).aggregate(total=Sum('amount_paise'))
        return abs(result['total'] or 0)

    def __str__(self):
        return self.name


class LedgerEntry(models.Model):
    ENTRY_TYPES = [
        ('credit', 'Credit'),                      # customer payment in (+)
        ('debit_held', 'Debit Held'),              # funds locked for a payout (-)
        ('debit_settled', 'Debit Settled'),        # payout succeeded — permanent debit (-)
        ('debit_returned', 'Debit Returned'),      # payout failed — hold reversed (+)
    ]

    merchant = models.ForeignKey(
        Merchant, on_delete=models.PROTECT, related_name='ledger_entries'
    )
    payout = models.ForeignKey(
        'payouts.Payout', null=True, blank=True,
        on_delete=models.PROTECT, related_name='ledger_entries'
    )
    # Positive = money in (credit, debit_returned)
    # Negative = money out (debit_held, debit_settled)
    amount_paise = models.BigIntegerField()
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES)
    description = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['merchant', 'entry_type']),
            models.Index(fields=['payout', 'entry_type']),
        ]

    def __str__(self):
        sign = '+' if self.amount_paise >= 0 else ''
        return f"{self.merchant.name} | {self.entry_type} | {sign}{self.amount_paise}p"
