from pydantic import ValidationError
from rest_framework import generics, serializers
from rest_framework.views import APIView

from wiki.models import WikiSchema
from wiki.schema.rules import RulesJson
from wiki.schema.services import create_schema, start_recommendation
from wiki.views import accepted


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


class SelectedDocument(serializers.Serializer):
    source_document_id = serializers.UUIDField()
    path = serializers.ListField(child=serializers.CharField(), min_length=1, max_length=4)


class RecommendationRequest(serializers.Serializer):
    collection_job_id = serializers.UUIDField()
    documents = SelectedDocument(many=True, allow_empty=False, max_length=50)


class RecommendationView(APIView):
    def post(self, request):
        data = RecommendationRequest(data=request.data)
        data.is_valid(raise_exception=True)
        return accepted(start_recommendation(**data.validated_data))
