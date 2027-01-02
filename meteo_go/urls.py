from django.urls import path
from .views import (
    Esp32SalvarView,
    ExportarCsvGOView,
    ImportarCsvGOView,
    ListaEstacoesGOView,
    ListaRegistrosGOView,
    SalvarEstacoesGOView,
    SalvarRegistrosGOView,
)

urlpatterns = [
    path("meteo/go/", ListaRegistrosGOView.as_view(), name="meteo-go-lista"),
    path("meteo/go/salvar/", SalvarRegistrosGOView.as_view(), name="meteo-go-salvar"),
    path("meteo/go/esp32/salvar/", Esp32SalvarView.as_view(), name="meteo-go-esp32-salvar"),
    path("meteo/go/importar-csv/", ImportarCsvGOView.as_view(), name="meteo-go-importar-csv"),
    path("meteo/go/exportar-csv/", ExportarCsvGOView.as_view(), name="meteo-go-exportar-csv"),
    path("meteo/go/estacoes/", ListaEstacoesGOView.as_view(), name="meteo-go-estacoes-lista"),
    path("meteo/go/estacoes/salvar/", SalvarEstacoesGOView.as_view(), name="meteo-go-estacoes-salvar"),
]