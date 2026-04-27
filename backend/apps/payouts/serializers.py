from rest_framework import serializers
from .models import Payout


class PayoutCreateSerializer(serializers.Serializer):
    merchant_id = serializers.IntegerField()
    amount_paise = serializers.IntegerField(min_value=1)
    bank_account_id = serializers.CharField(max_length=255, min_length=1)

    def validate_amount_paise(self, value):
        if value <= 0:
            raise serializers.ValidationError("amount_paise must be a positive integer.")
        return value


class PayoutSerializer(serializers.ModelSerializer):
    merchant_id = serializers.IntegerField(source='merchant.id', read_only=True)
    merchant_name = serializers.CharField(source='merchant.name', read_only=True)

    class Meta:
        model = Payout
        fields = [
            'id',
            'merchant_id',
            'merchant_name',
            'amount_paise',
            'bank_account_id',
            'status',
            'attempt_count',
            'processing_started_at',
            'completed_at',
            'failure_reason',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields
