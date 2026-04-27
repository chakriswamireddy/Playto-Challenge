from django.contrib import admin
from .models import Payout, IdempotencyKey


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'merchant', 'amount_paise', 'status',
        'attempt_count', 'created_at', 'completed_at',
    )
    list_filter = ('status',)
    search_fields = ('merchant__name', 'bank_account_id')
    readonly_fields = ('id', 'created_at', 'updated_at', 'processing_started_at', 'completed_at')


@admin.register(IdempotencyKey)
class IdempotencyKeyAdmin(admin.ModelAdmin):
    list_display = ('key', 'merchant', 'payout', 'response_status', 'created_at', 'expires_at')
    list_filter = ('response_status',)
    search_fields = ('key', 'merchant__name')
    readonly_fields = ('created_at',)
