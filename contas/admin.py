import secrets
from django.contrib import admin, messages
from django.db import transaction

from .models import ChaveAPI


@admin.register(ChaveAPI)
class ChaveAPIAdmin(admin.ModelAdmin):
    list_display = (
        "nome",
        "prefixo",
        "escopo",
        "ativa",
        "expira_em",
        "revogada_em",
        "ultimo_uso_em",
        "criado_em",
    )
    list_filter = ("escopo", "ativa")
    search_fields = ("nome", "prefixo")
    readonly_fields = (
        "prefixo",
        "chave_hash",
        "revogada_em",
        "ultimo_uso_em",
        "criado_em",
    )
    actions = (
        "acao_rotacionar_chaves",
        "acao_revogar_chaves",
        "acao_reativar_chaves",
    )

    @staticmethod
    def _gerar_chave_bruta():
        chave_bruta = f"metgo_{secrets.token_urlsafe(32)}"
        return chave_bruta, chave_bruta[:14], ChaveAPI.hash_chave(chave_bruta)

    def save_model(self, request, obj, form, change):
        chave_bruta = None
        if not change and not obj.chave_hash:
            chave_bruta, obj.prefixo, obj.chave_hash = self._gerar_chave_bruta()
        super().save_model(request, obj, form, change)
        if chave_bruta:
            self.message_user(
                request,
                f"Chave gerada (copie agora, não será exibida novamente): {chave_bruta}",
                level=messages.WARNING,
            )

    @admin.action(description="Rotacionar chaves selecionadas (revoga atual e cria nova)")
    def acao_rotacionar_chaves(self, request, queryset):
        rotacionadas = 0
        with transaction.atomic():
            for chave in queryset:
                chave_bruta, prefixo, chave_hash = self._gerar_chave_bruta()

                chave.revogar()

                ChaveAPI.objects.create(
                    nome=chave.nome,
                    escopo=chave.escopo,
                    ativa=True,
                    expira_em=chave.expira_em,
                    prefixo=prefixo,
                    chave_hash=chave_hash,
                )
                rotacionadas += 1

                self.message_user(
                    request,
                    f"Nova chave para '{chave.nome}' (copie agora, não será exibida novamente): {chave_bruta}",
                    level=messages.WARNING,
                )

        self.message_user(
            request,
            f"{rotacionadas} chave(s) rotacionada(s).",
            level=messages.INFO,
        )

    @admin.action(description="Revogar chaves selecionadas")
    def acao_revogar_chaves(self, request, queryset):
        total = 0
        for chave in queryset:
            chave.revogar()
            total += 1
        self.message_user(request, f"{total} chave(s) revogada(s).", level=messages.INFO)

    @admin.action(description="Reativar chaves selecionadas (limpa revogada_em)")
    def acao_reativar_chaves(self, request, queryset):
        atualizadas = queryset.update(ativa=True, revogada_em=None)
        self.message_user(request, f"{atualizadas} chave(s) reativada(s).", level=messages.INFO)