"""Root URL configuration for the Universal LLM Wiki & Dreaming backend."""

from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


def health(_request):
    """데스크톱 sidecar 기동 확인용. 인증·DB 조회 없음."""
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("api/health/", health, name="health"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/", include("wiki.urls")),
    path("api/", include("collector.urls")),
    path("api/", include("search_rag.urls")),
]
