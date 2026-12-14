"""search_rag 앱 URL 라우팅 (config/urls.py에서 path("api/", include("search_rag.urls"))로 연결)."""

from django.urls import path

from search_rag.views import ChatLogListView, ChatView

urlpatterns = [
    path("chat/", ChatView.as_view(), name="chat"),
    path("chat/logs/", ChatLogListView.as_view(), name="chat-logs"),
]
