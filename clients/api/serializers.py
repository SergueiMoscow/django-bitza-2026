from rest_framework import serializers

from rent.models import Contact, Contract, Payment


class ClientLoginSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    password = serializers.CharField(max_length=255, trim_whitespace=False)


class ClientChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(max_length=255, trim_whitespace=False)
    new_password = serializers.CharField(max_length=255, trim_whitespace=False, min_length=4)


class ClientContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ['id', 'surname', 'name', 'email', 'phone']


class ClientContractSerializer(serializers.ModelSerializer):
    room = serializers.SerializerMethodField()

    class Meta:
        model = Contract
        fields = ['number', 'room', 'date_begin', 'date_end', 'price', 'deposit', 'pay_day', 'status']

    def get_room(self, obj):
        return {'shortname': obj.room.shortname, 'name': obj.room.name}


class ClientPaymentSerializer(serializers.ModelSerializer):
    type_label = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = ['date', 'type', 'type_label', 'amount', 'total', 'concept']

    def get_type_label(self, obj):
        return {
            'Alq': 'Аренда',
            'Ele': 'Электричество',
        }.get(obj.type, obj.type)
