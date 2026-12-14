"""F01: POST /api/auth/google/ — Google 로그인."""

from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from collector.auth.google import login_with_google


class GoogleLoginRequestSerializer(serializers.Serializer):
    code = serializers.CharField()
    redirect_uri = serializers.CharField()


class GoogleLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        request=GoogleLoginRequestSerializer,
        responses={
            200: inline_serializer(
                "GoogleLoginResponse",
                {
                    "access_token": serializers.CharField(),
                    "token_type": serializers.CharField(),
                    "expires_in": serializers.IntegerField(),
                    "user": inline_serializer(
                        "GoogleLoginUser",
                        {"email": serializers.EmailField(), "name": serializers.CharField()},
                    ),
                },
            )
        },
    )
    def post(self, request: Request) -> Response:
        serializer = GoogleLoginRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(login_with_google(**serializer.validated_data))
