from rest_framework import serializers


class RepairAgreementPrintSerializer(serializers.Serializer):
    with_seal = serializers.BooleanField(default=False, label="С печатью")
    agreement_date = serializers.DateField(label="Дата соглашения")
    agreement_claimant = serializers.IntegerField(
        min_value=1, max_value=2**63 - 1, label="Потерпевший"
    )
