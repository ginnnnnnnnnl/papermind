from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.response import Response


@api_view(["POST"])
@permission_classes([AllowAny])
def register_view(request):
    """
    POST /api/auth/register/ {"username", "email", "password"}

    Uses Django's built-in password hashing (PBKDF2 by default) --
    see Section 5.3.1 of the proposal. Passwords are never stored or
    logged in plaintext.
    """
    username = request.data.get("username", "").strip()
    email = request.data.get("email", "").strip()
    password = request.data.get("password", "")

    if not username or not password:
        return Response({"detail": "username and password are required."}, status=400)
    if User.objects.filter(username=username).exists():
        return Response({"detail": "username already taken."}, status=400)

    try:
        validate_password(password)
    except DjangoValidationError as exc:
        return Response({"detail": list(exc.messages)}, status=400)

    if email:
        from django.core.validators import validate_email
        from rest_framework import serializers
        from .serializers import normalise_email
        try:
            validate_email(email)
            email = normalise_email(email)
        except (DjangoValidationError, serializers.ValidationError) as exc:
            msgs = exc.messages if hasattr(exc, "messages") else exc.detail
            return Response({"detail": [str(m) for m in msgs]}, status=400)

    user = User.objects.create_user(username=username, email=email, password=password)
    return Response({"id": user.id, "username": user.username}, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """POST /api/auth/logout/ {"refresh"} -- revoke the refresh token server-side."""
    try:
        token = RefreshToken(request.data.get("refresh", ""))
        if str(token.get("user_id")) != str(request.user.id):  # can't revoke others' tokens
            return Response({"detail": "Invalid token."}, status=400)
        token.blacklist()
    except TokenError:
        return Response({"detail": "Invalid token."}, status=400)
    return Response(status=205)
