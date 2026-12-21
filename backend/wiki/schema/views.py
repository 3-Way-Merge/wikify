from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from pydantic import ValidationError
from rest_framework import generics, serializers
from rest_framework.response import Response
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
    # 이름별 최신 revision만 보인다. 쿼리셋에서 걸러야 페이지네이션 count가 맞다
    queryset = WikiSchema.objects.exclude(
        Exists(WikiSchema.objects.filter(name=OuterRef("name"), revision__gt=OuterRef("revision")))
    ).order_by("created_at", "id")
    serializer_class = WikiSchemaSerializer


class WikiSchemaDetailView(APIView):
    def put(self, request, schema_id):
        """기존 행은 고치지 않고 같은 name·mode로 revision+1 새 행을 만든다."""
        current = get_object_or_404(WikiSchema, pk=schema_id)
        serializer = WikiSchemaSerializer(
            data={
                "name": current.name,
                "mode": current.mode,
                # JSON 배열·스칼라 본문도 500이 아니라 400으로 끝나게 한다
                "rules_json": (
                    request.data.get("rules_json") if isinstance(request.data, dict) else None
                ),
            }
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class SelectedDocument(serializers.Serializer):
    source_document_id = serializers.UUIDField()
    path = serializers.ListField(child=serializers.CharField(), min_length=1, max_length=4)


class RecommendationRequest(serializers.Serializer):
    collection_job_id = serializers.UUIDField()
    documents = SelectedDocument(many=True, allow_empty=False)


class RecommendationView(APIView):
    def post(self, request):
        data = RecommendationRequest(data=request.data)
        data.is_valid(raise_exception=True)
        return accepted(start_recommendation(**data.validated_data))
