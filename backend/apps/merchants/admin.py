from django.contrib import admin
from .models import Merchant, LedgerEntry


class LedgerEntryInline(admin.TabularInline):
    model = LedgerEntry
    extra = 0
    readonly_fields = ('entry_type', 'amount_paise', 'description', 'payout', 'created_at')
    can_delete = False


@admin.register(Merchant)
class MerchantAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'available_balance_display', 'held_balance_display', 'created_at')
    search_fields = ('name', 'email')
    inlines = [LedgerEntryInline]

    @admin.display(description='Available (paise)')
    def available_balance_display(self, obj):
        return obj.available_balance_paise()

    @admin.display(description='Held (paise)')
    def held_balance_display(self, obj):
        return obj.held_balance_paise()


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    list_display = ('merchant', 'entry_type', 'amount_paise', 'payout', 'description', 'created_at')
    list_filter = ('entry_type',)
    search_fields = ('merchant__name', 'description')
    readonly_fields = ('created_at',)
