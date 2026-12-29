from django.utils import timezone
from rest_framework import authentication, exceptions
from .models import ChaveAPI


class ChaveAPIPrincipal:
    def __init__(self, chave: ChaveAPI):
        self.chave = chave
        self.is_authenticated = True

    @property
    def escopo(self) -> str:
        return self.chave.escopo


class ChaveAPIAuthentication(authentication.BaseAuthentication):
    keyword = "ApiKey"

    def authenticate(self, request):
        chave_bruta = (request.headers.get("X-API-KEY") or "").strip()

        if not chave_bruta:
            auth_header = (request.headers.get("Authorization") or "").strip()
            if auth_header.startswith(f"{self.keyword} "):
                chave_bruta = auth_header[len(self.keyword) + 1 :].strip()

        if not chave_bruta:
            return None

        chave_hash = ChaveAPI.hash_chave(chave_bruta)
        registro = ChaveAPI.objects.filter(chave_hash=chave_hash).first()

        if not registro or not registro.esta_valida():
            raise exceptions.AuthenticationFailed("Chave de API invalida, inativa ou expirada.")

        ChaveAPI.objects.filter(pk=registro.pk).update(ultimo_uso_em=timezone.now())
        return (ChaveAPIPrincipal(registro), registro)


class ExigirEscopoEscrita:
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            return False
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return getattr(user, "escopo", None) in (
                ChaveAPI.ESCOPO_LEITURA,
                ChaveAPI.ESCOPO_ESCRITA,
                ChaveAPI.ESCOPO_ADMIN,
            )
        return getattr(user, "escopo", None) in (
            ChaveAPI.ESCOPO_ESCRITA,
            ChaveAPI.ESCOPO_ADMIN,
        )
