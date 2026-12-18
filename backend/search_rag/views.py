from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from search_rag.chatbot import answer_question
from search_rag.models import ChatLog


class ChatTurnSerializer(serializers.Serializer):
    question = serializers.CharField()
    answer = serializers.CharField()


class ChatRequestSerializer(serializers.Serializer):
    question = serializers.CharField()
    retrieval_mode = serializers.ChoiceField(
        choices=ChatLog.RetrievalMode.choices, default=ChatLog.RetrievalMode.HYBRID
    )
    # 오래된 순, 최근 3턴까지. 넘으면 잘라 받지 않고 400이다
    history = ChatTurnSerializer(many=True, max_length=3, default=list)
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
