from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from search_rag.chatbot import answer_question
from search_rag.models import ChatLog


class ChatRequestSerializer(serializers.Serializer):
    question = serializers.CharField()
    retrieval_mode = serializers.ChoiceField(
        choices=ChatLog.RetrievalMode.choices, default=ChatLog.RetrievalMode.HYBRID
    )
    session_id = serializers.UUIDField(allow_null=True, default=None)


class ChatAnswerSerializer(serializers.ModelSerializer):
    chat_log_id = serializers.UUIDField(source="id")
    citations = serializers.JSONField(source="citations_json")

    class Meta:
        model = ChatLog
        fields = ["chat_log_id", "answer", "citations", "retrieval_mode", "latency_ms"]


class ChatLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatLog
        fields = [
            "id",
            "question",
            "answer",
            "citations_json",
            "retrieval_mode",
            "latency_ms",
            "created_at",
        ]


class ChatView(APIView):
    def post(self, request):
        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(ChatAnswerSerializer(answer_question(**serializer.validated_data)).data)


class ChatLogListView(generics.ListAPIView):
    serializer_class = ChatLogSerializer
    queryset = ChatLog.objects.order_by("-created_at", "-id")
