from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .auth import ChaveAPIPrincipal
from .models import ChaveAPI
from .serializers import RegistroUsuarioSerializer

User = get_user_model()


def _eh_admin(request) -> bool:
    user = getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    if isinstance(user, ChaveAPIPrincipal):
        return user.escopo == ChaveAPI.ESCOPO_ADMIN
    return getattr(user, "escopo", None) == ChaveAPI.ESCOPO_ADMIN


class RegistrarUsuarioView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = RegistroUsuarioSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        user = serializer.save()
        return Response(
            {
                "id": user.id,
                "username": user.username,
                "email": user.email,
            },
            status=status.HTTP_201_CREATED,
        )


class PerfilUsuarioView(APIView):
    def get(self, request):
        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            return Response({"detail": "Não autenticado."}, status=status.HTTP_401_UNAUTHORIZED)

        if isinstance(user, User):
            return Response(
                {
                    "tipo": "usuario",
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "is_staff": user.is_staff,
                    "is_superuser": user.is_superuser,
                },
                status=status.HTTP_200_OK,
            )

        chave = getattr(request, "auth", None)
        return Response(
            {
                "tipo": "chave_api",
                "id": getattr(chave, "id", None),
                "nome": getattr(chave, "nome", None),
                "prefixo": getattr(chave, "prefixo", None),
                "escopo": getattr(user, "escopo", None),
            },
            status=status.HTTP_200_OK,
        )


class ValidarChaveView(APIView):
    def get(self, request):
        chave = getattr(request, "auth", None)
        if not isinstance(chave, ChaveAPI) or not chave.esta_valida():
            return Response(
                {"valida": False, "detail": "Chave de API inválida, inativa ou expirada."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response(
            {
                "valida": True,
                "id": chave.id,
                "nome": chave.nome,
                "prefixo": chave.prefixo,
                "escopo": chave.escopo,
                "expira_em": chave.expira_em.isoformat() if chave.expira_em else None,
            },
            status=status.HTTP_200_OK,
        )


class GerarChaveView(APIView):
    def post(self, request):
        if not _eh_admin(request):
            return Response(
                {"detail": "Apenas admin (usuário staff/superuser ou chave admin) pode gerar chaves."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nome = (request.data.get("nome") or "").strip()
        escopo = (request.data.get("escopo") or ChaveAPI.ESCOPO_ESCRITA).strip()
        expira_raw = request.data.get("expira_em")

        if not nome:
            return Response({"detail": "Informe o campo 'nome'."}, status=status.HTTP_400_BAD_REQUEST)
        if escopo not in (
            ChaveAPI.ESCOPO_LEITURA,
            ChaveAPI.ESCOPO_ESCRITA,
            ChaveAPI.ESCOPO_ADMIN,
        ):
            return Response(
                {"detail": "Escopo inválido. Use: leitura, escrita ou admin."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expira_em = None
        if expira_raw:
            expira_em = parse_datetime(str(expira_raw).strip())
            if expira_em is None:
                return Response(
                    {"detail": "Data 'expira_em' inválida. Use formato ISO 8601."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if timezone.is_naive(expira_em):
                expira_em = timezone.make_aware(expira_em, timezone.get_current_timezone())

        obj, chave_bruta = ChaveAPI.gerar_chave(nome=nome, escopo=escopo, expira_em=expira_em)
        return Response(
            {
                "id": obj.id,
                "nome": obj.nome,
                "prefixo": obj.prefixo,
                "escopo": obj.escopo,
                "expira_em": obj.expira_em.isoformat() if obj.expira_em else None,
                "api_key": chave_bruta,
            },
            status=status.HTTP_201_CREATED,
        )


class ListarChavesView(APIView):
    def get(self, request):
        if not _eh_admin(request):
            return Response(
                {"detail": "Apenas admin pode listar chaves."},
                status=status.HTTP_403_FORBIDDEN,
            )

        total_geral = ChaveAPI.objects.count()
        qs = ChaveAPI.objects.all()[:200]
        chaves = [
            {
                "id": c.id,
                "nome": c.nome,
                "prefixo": c.prefixo,
                "escopo": c.escopo,
                "ativa": c.ativa,
                "valida": c.esta_valida(),
                "expira_em": c.expira_em.isoformat() if c.expira_em else None,
                "revogada_em": c.revogada_em.isoformat() if c.revogada_em else None,
                "ultimo_uso_em": c.ultimo_uso_em.isoformat() if c.ultimo_uso_em else None,
                "criado_em": c.criado_em.isoformat(),
            }
            for c in qs
        ]
        return Response(
            {
                "total": total_geral,
                "retornados": len(chaves),
                "chaves": chaves,
            },
            status=status.HTTP_200_OK,
        )


class RevogarChaveView(APIView):
    def post(self, request, pk: int):
        if not _eh_admin(request):
            return Response(
                {"detail": "Apenas admin pode revogar chaves."},
                status=status.HTTP_403_FORBIDDEN,
            )

        chave = ChaveAPI.objects.filter(pk=pk).first()
        if not chave:
            return Response({"detail": "Chave não encontrada."}, status=status.HTTP_404_NOT_FOUND)

        chave.revogar()
        return Response(
            {
                "id": chave.id,
                "nome": chave.nome,
                "prefixo": chave.prefixo,
                "ativa": chave.ativa,
                "revogada_em": chave.revogada_em.isoformat() if chave.revogada_em else None,
            },
            status=status.HTTP_200_OK,
        )