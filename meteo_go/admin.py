from django.contrib import admin
from django.db.models import Count

from .models import Estacao, RegistroMeteorologico


@admin.register(Estacao)
class EstacaoAdmin(admin.ModelAdmin):
    list_display = (
        "codigo_wmo",
        "estacao",
        "uf",
        "regiao",
        "latitude",
        "longitude",
        "altitude",
        "data_fundacao",
        "ativa",
        "total_registros",
    )
    list_filter = ("uf", "regiao", "ativa")
    search_fields = ("codigo_wmo", "estacao", "uf", "regiao")
    ordering = ("uf", "codigo_wmo")
    readonly_fields = ("criado_em", "atualizado_em")
    list_per_page = 50

    fieldsets = (
        (
            "Identificação",
            {
                "fields": ("codigo_wmo", "estacao", "regiao", "uf", "ativa"),
            },
        ),
        (
            "Geografia e Fundação",
            {
                "fields": ("latitude", "longitude", "altitude", "data_fundacao"),
            },
        ),
        (
            "Auditoria",
            {
                "fields": ("criado_em", "atualizado_em"),
            },
        ),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(_total_registros=Count("registros"))

    @admin.display(description="Registros", ordering="_total_registros")
    def total_registros(self, obj):
        return obj._total_registros


@admin.register(RegistroMeteorologico)
class RegistroMeteorologicoAdmin(admin.ModelAdmin):
    list_display = (
        "codigo",
        "estacao",
        "estacao_ref",
        "data_brt",
        "hora_brt",
        "temp_inst_c",
        "umid_inst_pct",
        "pressao_inst_hpa",
        "vento_vel_ms",
        "chuva_mm",
    )
    list_filter = ("estacao_ref__uf", "estacao_ref__regiao", "codigo", "hora_brt")
    search_fields = (
        "codigo",
        "estacao",
        "estacao_ref__codigo_wmo",
        "estacao_ref__estacao",
    )
    ordering = ("-data_hora_brt", "codigo")
    autocomplete_fields = ("estacao_ref",)
    readonly_fields = ("criado_em", "atualizado_em")
    list_per_page = 100
    date_hierarchy = "data_hora_brt"

    fieldsets = (
        (
            "Estação e Data/Hora",
            {
                "fields": (
                    "estacao_ref",
                    "codigo",
                    "estacao",
                    "data_hora_brt",
                    "data_brt",
                    "hora_brt",
                    "data_utc",
                    "hora_utc",
                ),
            },
        ),
        (
            "Temperatura e Orvalho",
            {
                "fields": (
                    ("temp_inst_c", "temp_max_c", "temp_min_c"),
                    ("pto_orvalho_inst_c", "pto_orvalho_max_c", "pto_orvalho_min_c"),
                ),
            },
        ),
        (
            "Umidade e Pressão",
            {
                "fields": (
                    ("umid_inst_pct", "umid_max_pct", "umid_min_pct"),
                    ("pressao_inst_hpa", "pressao_max_hpa", "pressao_min_hpa"),
                ),
            },
        ),
        (
            "Vento, Radiação e Chuva",
            {
                "fields": (
                    ("vento_vel_ms", "vento_dir_graus", "vento_raj_ms"),
                    ("radiacao_kj_m2", "chuva_mm"),
                ),
            },
        ),
        (
            "Auditoria",
            {
                "fields": ("criado_em", "atualizado_em"),
            },
        ),
    )