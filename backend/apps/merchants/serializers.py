from rest_framework import serializers
from .models import Merchant, LedgerEntry


class MerchantSerializer(serializers.ModelSerializer):
    available_balance_paise = serializers.SerializerMethodField()
    held_balance_paise = serializers.SerializerMethodField()

    class Meta:
        model = Merchant
        fields = ['id', 'name', 'email', 'available_balance_paise', 'held_balance_paise', 'created_at']

    def get_available_balance_paise(self, obj):
        return obj.available_balance_paise()

    def get_held_balance_paise(self, obj):
        return obj.held_balance_paise()


class LedgerEntrySerializer(serializers.ModelSerializer):
    payout_id = serializers.UUIDField(source='payout.id', default=None, read_only=True)

    class Meta:
        model = LedgerEntry
        fields = ['id', 'entry_type', 'amount_paise', 'description', 'payout_id', 'created_at']
        read_only_fields = fields
