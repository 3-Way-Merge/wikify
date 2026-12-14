from pydantic import ValidationError
from rest_framework import generics, serializers

from wiki.models import WikiSchema
from wiki.schema.rules import RulesJson
from wiki.schema.services import create_schema


def pydantic_errors(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]


class WikiSchemaSerializer(serializers.ModelSerializer):
    class Meta:
        model = WikiSchema
        fields = ["id", "name", "mode", "revision", "rules_json", "created_at"]
        read_only_fields = ["id", "revision", "created_at"]

    def validate_rules_json(self, value):
        try:
            return RulesJson.model_validate(value).model_dump()
        except ValidationError as exc:
            raise serializers.ValidationError(pydantic_errors(exc)) from exc

    def create(self, validated_data):
        return create_schema(**validated_data)


class WikiSchemaListView(generics.ListCreateAPIView):
    queryset = WikiSchema.objects.order_by("created_at", "id")
    serializer_class = WikiSchemaSerializer
