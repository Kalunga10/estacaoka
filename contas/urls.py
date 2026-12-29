from django.urls import path
from .views import (
    GerarChaveView,
    ListarChavesView,
    PerfilUsuarioView,
    RegistrarUsuarioView,
    RevogarChaveView,
    ValidarChaveView,
)

urlpatterns = [
    path("contas/registrar/", RegistrarUsuarioView.as_view(), name="contas-registrar"),
    path("contas/perfil/", PerfilUsuarioView.as_view(), name="contas-perfil"),
    path("contas/validar/", ValidarChaveView.as_view(), name="contas-validar-chave"),
    path("contas/gerar/", GerarChaveView.as_view(), name="contas-gerar-chave"),
    path("contas/chaves/", ListarChavesView.as_view(), name="contas-listar-chaves"),
    path("contas/chaves/<int:pk>/revogar/", RevogarChaveView.as_view(), name="contas-revogar-chave"),
]