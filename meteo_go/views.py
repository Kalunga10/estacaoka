import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
from pathlib import Path

from django.db import transaction
from django.http import StreamingHttpResponse
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Estacao, RegistroMeteorologico

TZ_BRT = timezone(timedelta(hours=-3))
BATCH_SIZE = 500

CAMPOS_NUM = (
    "temp_inst_c",
    "temp_max_c",
    "temp_min_c",
    "umid_inst_pct",
    "umid_max_pct",
    "umid_min_pct",
    "pto_orvalho_inst_c",
    "pto_orvalho_max_c",
    "pto_orvalho_min_c",
    "pressao_inst_hpa",
    "pressao_max_hpa",
    "pressao_min_hpa",
    "vento_vel_ms",
    "vento_dir_graus",
    "vento_raj_ms",
    "radiacao_kj_m2",
    "chuva_mm",
)

CAMPOS_REGISTRO_UPDATE = (
    "estacao_ref",
    "estacao",
    "data_brt",
    "hora_brt",
    "data_utc",
    "hora_utc",
    *CAMPOS_NUM,
)

MAPA_COLUNAS_CSV = {
    "data": "data_brt",
    "data_brt": "data_brt",
    "hora (utc)": "hora_utc",
    "hora_utc": "hora_utc",
    "hora_brt": "hora_brt",
    "data_utc": "data_utc",
    "temp. ins. (c)": "temp_inst_c",
    "temp. max. (c)": "temp_max_c",
    "temp. min. (c)": "temp_min_c",
    "umi. ins. (%)": "umid_inst_pct",
    "umi. max. (%)": "umid_max_pct",
    "umi. min. (%)": "umid_min_pct",
    "pto orvalho ins. (c)": "pto_orvalho_inst_c",
    "pto orvalho max. (c)": "pto_orvalho_max_c",
    "pto orvalho min. (c)": "pto_orvalho_min_c",
    "pressao ins. (hpa)": "pressao_inst_hpa",
    "pressao max. (hpa)": "pressao_max_hpa",
    "pressao min. (hpa)": "pressao_min_hpa",
    "vel. vento (m/s)": "vento_vel_ms",
    "dir. vento (m/s)": "vento_dir_graus",
    "dir. vento (graus)": "vento_dir_graus",
    "dir. vento (°)": "vento_dir_graus",
    "raj. vento (m/s)": "vento_raj_ms",
    "radiacao (kj/m²)": "radiacao_kj_m2",
    "radiacao (kj/m2)": "radiacao_kj_m2",
    "chuva (mm)": "chuva_mm",
}


def _normalizar_item_colunas(item: dict) -> dict:
    normalizado = {}
    for k, v in item.items():
        chave_limpa = (k or "").replace("\ufeff", "").strip().strip('"').lower()
        chave_api = MAPA_COLUNAS_CSV.get(chave_limpa, chave_limpa)
        valor_limpo = v.strip().strip('"') if isinstance(v, str) else v
        if chave_api not in normalizado or normalizado[chave_api] in (None, ""):
            normalizado[chave_api] = valor_limpo
    return normalizado


def _dec(valor):
    if valor is None:
        return None
    texto = str(valor).strip().strip('"').replace(",", ".")
    if not texto or texto in {"-", "nan", "none", "null"}:
        return None
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None


def _parse_data_fundacao(valor):
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto or texto in {"-", "nan", "none", "null"}:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d/%m/%y",
        "%y-%m-%d",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Data de fundação inválida: '{texto}'.")


def _detectar_delimitador(amostra: str) -> str:
    primeira_linha = (amostra.splitlines() or [""])[0]
    for sep in (";", "\t", "|", ","):
        if sep in primeira_linha:
            return sep
    return ","


def _parse_hora_utc(hora_utc_raw: str):
    texto = (hora_utc_raw or "").strip().strip('"')
    if not texto:
        return None
    if ":" in texto:
        partes = texto.split(":")
        h = int(partes[0])
        m = int(partes[1]) if len(partes) > 1 else 0
    else:
        digitos = texto.zfill(4)
        h = int(digitos[:2])
        m = int(digitos[2:4])

    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Hora UTC inválida: '{hora_utc_raw}'.")
    return h, m


def _normalizar_hora_utc_para_brt(hora_utc_raw: str) -> str:
    parsed = _parse_hora_utc(hora_utc_raw)
    if parsed is None:
        return ""
    h, m = parsed
    dt_utc = datetime(2000, 1, 1, h, m, tzinfo=timezone.utc)
    dt_brt = dt_utc.astimezone(TZ_BRT)
    return dt_brt.strftime("%H:%M")


def _parse_data_hora_brt(item: dict):
    data_hora = item.get("data_hora_brt")
    if data_hora:
        if isinstance(data_hora, datetime):
            dt = data_hora
        else:
            texto = str(data_hora).strip()
            try:
                dt = datetime.fromisoformat(texto)
            except ValueError:
                dt = datetime.strptime(texto, "%d/%m/%Y %H:%M")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ_BRT)
        else:
            dt = dt.astimezone(TZ_BRT)
        return dt

    data_ref = (item.get("data_brt") or item.get("data") or "").strip()
    hora_brt = (item.get("hora_brt") or "").strip()
    hora_utc_raw = item.get("hora_utc") or item.get("hora (utc)") or ""

    if not data_ref:
        raise ValueError("Informe 'data_hora_brt' ou 'data_brt' e 'hora_brt' (ou 'hora_utc').")

    data_base = datetime.strptime(data_ref, "%d/%m/%Y").date()

    if hora_brt:
        hora_limpa = hora_brt.strip()
        partes = hora_limpa.split(":")
        h = int(partes[0])
        m = int(partes[1]) if len(partes) > 1 else 0
        return datetime(data_base.year, data_base.month, data_base.day, h, m, tzinfo=TZ_BRT)

    parsed_utc = _parse_hora_utc(hora_utc_raw)
    if parsed_utc is None:
        raise ValueError("Informe 'data_hora_brt' ou 'data_brt' e 'hora_brt' (ou 'hora_utc').")

    h_utc, m_utc = parsed_utc
    dt_utc = datetime(data_base.year, data_base.month, data_base.day, h_utc, m_utc, tzinfo=timezone.utc)
    dt_brt = dt_utc.astimezone(TZ_BRT)

    # Tabela do INMET rotula 0000/0100/0200 UTC com a data de referência D-0,
    # mas em BRT (UTC-3) essas horas pertencem a 21:00/22:00/23:00 de D-1.
    if h_utc < 3:
        dt_brt = dt_brt - timedelta(days=1)

    return dt_brt


def _upsert_estacao(item: dict) -> Estacao:
    codigo_wmo = (
        item.get("codigo_wmo")
        or item.get("codigo (wmo)")
        or item.get("codigo")
        or ""
    ).strip().upper()
    if not codigo_wmo:
        raise ValueError("Campo 'codigo_wmo' (ou 'codigo') é obrigatório.")

    nome = (item.get("estacao") or codigo_wmo).strip() or codigo_wmo
    uf = (item.get("uf") or "").strip().upper()[:2]
    regiao = (item.get("regiao") or "").strip()[:16]

    defaults = {
        "regiao": regiao,
        "uf": uf,
        "estacao": nome,
        "latitude": _dec(item.get("latitude")),
        "longitude": _dec(item.get("longitude")),
        "altitude": _dec(item.get("altitude")),
        "data_fundacao": _parse_data_fundacao(
            item.get("data_fundacao") or item.get("data de fundacao")
        ),
    }
    if "ativa" in item and item["ativa"] is not None:
        if isinstance(item["ativa"], bool):
            defaults["ativa"] = item["ativa"]
        else:
            defaults["ativa"] = str(item["ativa"]).strip().lower() in {
                "1",
                "true",
                "sim",
                "yes",
            }

    estacao_obj, _ = Estacao.objects.update_or_create(
        codigo_wmo=codigo_wmo,
        defaults=defaults,
    )
    return estacao_obj


def _preparar_registro(item: dict, cache_estacoes: dict, contexto: dict = None):
    ctx = contexto or {}
    item_norm = _normalizar_item_colunas(item)

    codigo = (item_norm.get("codigo") or ctx.get("codigo") or "").strip().upper()
    if not codigo:
        raise ValueError("Campo 'codigo' é obrigatório.")

    dt_brt = _parse_data_hora_brt(item_norm)
    nome_estacao = (item_norm.get("estacao") or ctx.get("estacao") or "-").strip() or "-"
    uf_limpa = (item_norm.get("uf") or ctx.get("uf") or "").strip().upper()[:2]
    regiao_limpa = (item_norm.get("regiao") or ctx.get("regiao") or "").strip()[:16]

    estacao_obj = cache_estacoes.get(codigo)
    if estacao_obj is None:
        nome_limpo = nome_estacao if nome_estacao != "-" else codigo
        estacao_obj, created = Estacao.objects.get_or_create(
            codigo_wmo=codigo,
            defaults={
                "regiao": regiao_limpa,
                "uf": uf_limpa,
                "estacao": nome_limpo,
                "ativa": True,
            },
        )
        if not created:
            campos_atualizar = []
            if nome_estacao != "-" and estacao_obj.estacao in {"", codigo}:
                estacao_obj.estacao = nome_estacao
                campos_atualizar.append("estacao")
            if uf_limpa and not estacao_obj.uf:
                estacao_obj.uf = uf_limpa
                campos_atualizar.append("uf")
            if regiao_limpa and not estacao_obj.regiao:
                estacao_obj.regiao = regiao_limpa
                campos_atualizar.append("regiao")
            if campos_atualizar:
                campos_atualizar.append("atualizado_em")
                estacao_obj.save(update_fields=campos_atualizar)
        cache_estacoes[codigo] = estacao_obj

    hora_utc_raw = (item_norm.get("hora_utc") or item_norm.get("hora (utc)") or "").strip()
    veio_de_utc = not (item_norm.get("hora_brt") or "").strip() and bool(hora_utc_raw)

    data_brt_calc = (
        dt_brt.strftime("%d/%m/%Y")
        if veio_de_utc
        else (item_norm.get("data_brt") or item_norm.get("data") or dt_brt.strftime("%d/%m/%Y")).strip()
    )
    hora_brt_calc = (
        dt_brt.strftime("%H:%M")
        if veio_de_utc
        else ((item_norm.get("hora_brt") or "").strip() or dt_brt.strftime("%H:%M"))
    )

    valores = {
        "estacao_ref": estacao_obj,
        "estacao": estacao_obj.estacao if nome_estacao == "-" else nome_estacao,
        "data_brt": data_brt_calc,
        "hora_brt": hora_brt_calc,
        "data_utc": (item_norm.get("data_utc") or "").strip() or "-",
        "hora_utc": hora_utc_raw,
    }
    for campo in CAMPOS_NUM:
        valores[campo] = _dec(item_norm.get(campo))

    return codigo, dt_brt, valores


def _persistir_lote_registros(registros_preparados: list, batch_size: int = BATCH_SIZE) -> int:
    """Faz upsert em lotes usando bulk_create / bulk_update para evitar OOM e timeouts."""
    if not registros_preparados:
        return 0

    dedup = {}
    for codigo, dt_brt, valores in registros_preparados:
        dedup[(codigo, dt_brt)] = valores

    total_salvos = 0
    chaves = list(dedup.keys())

    for i in range(0, len(chaves), batch_size):
        lote_chaves = chaves[i : i + batch_size]
        codigos_lote = list({c for c, _ in lote_chaves})
        dts_lote = list({d for _, d in lote_chaves})

        existentes = {
            (r.codigo, r.data_hora_brt): r
            for r in RegistroMeteorologico.objects.filter(
                codigo__in=codigos_lote,
                data_hora_brt__in=dts_lote,
            ).only("id", "codigo", "data_hora_brt")
        }

        para_criar = []
        para_atualizar = []

        for chave in lote_chaves:
            codigo, dt_brt = chave
            valores = dedup[chave]
            existente = existentes.get(chave)
            if existente:
                for campo, val in valores.items():
                    setattr(existente, campo, val)
                para_atualizar.append(existente)
            else:
                para_criar.append(
                    RegistroMeteorologico(
                        codigo=codigo,
                        data_hora_brt=dt_brt,
                        **valores,
                    )
                )

        with transaction.atomic():
            if para_criar:
                RegistroMeteorologico.objects.bulk_create(
                    para_criar,
                    batch_size=batch_size,
                    ignore_conflicts=True,
                )
            if para_atualizar:
                RegistroMeteorologico.objects.bulk_update(
                    para_atualizar,
                    fields=CAMPOS_REGISTRO_UPDATE,
                    batch_size=batch_size,
                )

        total_salvos += len(lote_chaves)

    return total_salvos


class ListaEstacoesGOView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = Estacao.objects.order_by("uf", "codigo_wmo")
        codigo = (
            request.query_params.get("codigo_wmo")
            or request.query_params.get("codigo")
            or ""
        ).strip()
        uf = (request.query_params.get("uf") or "").strip()
        regiao = (request.query_params.get("regiao") or "").strip()
        if codigo:
            qs = qs.filter(codigo_wmo__iexact=codigo)
        if uf:
            qs = qs.filter(uf__iexact=uf)
        if regiao:
            qs = qs.filter(regiao__iexact=regiao)

        estacoes = [
            {
                "id": e.id,
                "regiao": e.regiao,
                "uf": e.uf,
                "estacao": e.estacao,
                "codigo_wmo": e.codigo_wmo,
                "latitude": str(e.latitude) if e.latitude is not None else None,
                "longitude": str(e.longitude) if e.longitude is not None else None,
                "altitude": str(e.altitude) if e.altitude is not None else None,
                "data_fundacao": e.data_fundacao.isoformat() if e.data_fundacao else None,
                "ativa": e.ativa,
            }
            for e in qs
        ]
        return Response({"total": len(estacoes), "estacoes": estacoes})


class SalvarEstacoesGOView(APIView):
    def post(self, request):
        payload = request.data
        if isinstance(payload, dict):
            if isinstance(payload.get("estacoes"), list):
                itens = payload["estacoes"]
            elif isinstance(payload.get("estacao_obj"), dict):
                itens = [payload["estacao_obj"]]
            else:
                itens = (
                    [payload]
                    if ("codigo_wmo" in payload or "codigo" in payload)
                    else []
                )
        elif isinstance(payload, list):
            itens = payload
        else:
            itens = []

        if not itens:
            return Response(
                {
                    "detail": "Envie um objeto ou lista com 'codigo_wmo' (ou 'codigo') e 'estacao'."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        salvos = 0
        erros = []
        for idx, item in enumerate(itens):
            if not isinstance(item, dict):
                erros.append({"indice": idx, "erro": "Item deve ser um objeto JSON."})
                continue
            item_limpo = {
                str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
                for k, v in item.items()
            }
            try:
                with transaction.atomic():
                    _upsert_estacao(item_limpo)
                salvos += 1
            except Exception as exc:
                erros.append(
                    {
                        "indice": idx,
                        "codigo_wmo": item_limpo.get("codigo_wmo"),
                        "erro": str(exc),
                    }
                )

        http_status = (
            status.HTTP_400_BAD_REQUEST
            if (erros and salvos == 0)
            else status.HTTP_200_OK
        )
        return Response(
            {
                "modo": "estacoes_json",
                "recebidos": len(itens),
                "salvos": salvos,
                "erros": erros,
            },
            status=http_status,
        )


class ListaRegistrosGOView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = RegistroMeteorologico.objects.select_related("estacao_ref").order_by(
            "-data_hora_brt", "codigo"
        )

        codigo = (request.query_params.get("codigo") or "").strip()
        uf = (request.query_params.get("uf") or "").strip()
        regiao = (request.query_params.get("regiao") or "").strip()
        data_brt = (request.query_params.get("data_brt") or "").strip()
        hora_brt = (request.query_params.get("hora_brt") or "").strip()

        if codigo:
            qs = qs.filter(codigo__iexact=codigo)
        if uf:
            qs = qs.filter(estacao_ref__uf__iexact=uf)
        if regiao:
            qs = qs.filter(estacao_ref__regiao__iexact=regiao)
        if data_brt:
            qs = qs.filter(data_brt=data_brt)
        if hora_brt:
            qs = qs.filter(hora_brt=hora_brt)

        limite_raw = request.query_params.get("limite", "200")
        try:
            limite = max(1, min(int(limite_raw), 2000))
        except ValueError:
            limite = 200

        total = qs.count()
        registros = [
            {
                "id": r.id,
                "codigo": r.codigo,
                "estacao": r.estacao,
                "estacao_ref": (
                    {
                        "codigo_wmo": r.estacao_ref.codigo_wmo,
                        "regiao": r.estacao_ref.regiao,
                        "uf": r.estacao_ref.uf,
                        "latitude": (
                            str(r.estacao_ref.latitude)
                            if r.estacao_ref.latitude is not None
                            else None
                        ),
                        "longitude": (
                            str(r.estacao_ref.longitude)
                            if r.estacao_ref.longitude is not None
                            else None
                        ),
                        "altitude": (
                            str(r.estacao_ref.altitude)
                            if r.estacao_ref.altitude is not None
                            else None
                        ),
                    }
                    if r.estacao_ref
                    else None
                ),
                "data_hora_brt": r.data_hora_brt.isoformat(),
                "data_brt": r.data_brt,
                "hora_brt": r.hora_brt,
                "data_utc": r.data_utc,
                "hora_utc": r.hora_utc,
                **{
                    campo: (
                        str(getattr(r, campo))
                        if getattr(r, campo) is not None
                        else None
                    )
                    for campo in CAMPOS_NUM
                },
            }
            for r in qs[:limite]
        ]
        return Response({"total": total, "retornados": len(registros), "registros": registros})


class SalvarRegistrosGOView(APIView):
    def _extrair_contexto(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        post = request.POST if hasattr(request, "POST") else {}
        qp = request.query_params if hasattr(request, "query_params") else {}

        def _peg(chave):
            return data.get(chave) or post.get(chave) or qp.get(chave) or ""

        codigo = (_peg("codigo") or _peg("codigo_wmo") or "").strip().upper()
        regiao = (_peg("regiao") or "").strip()
        uf = (_peg("uf") or "").strip().upper()[:2]
        estacao = (_peg("estacao") or "").strip()

        if codigo:
            estacao_obj = Estacao.objects.filter(codigo_wmo__iexact=codigo).first()
            if estacao_obj:
                estacao = estacao or estacao_obj.estacao
                uf = uf or estacao_obj.uf
                regiao = regiao or estacao_obj.regiao

        return {
            "codigo": codigo,
            "regiao": regiao,
            "uf": uf,
            "estacao": estacao,
        }

    def post(self, request):
        contexto = self._extrair_contexto(request)

        arquivo = request.FILES.get("arquivo") or request.FILES.get("file")
        if arquivo:
            conteudo = arquivo.read().decode("utf-8-sig", errors="replace")
            return self._salvar_csv_texto(conteudo, origem="upload", contexto=contexto)

        payload = request.data

        if isinstance(payload, dict):
            caminho_raw = (
                payload.get("caminho") or payload.get("arquivo_path") or ""
            ).strip()
            conteudo_raw = (
                payload.get("conteudo") or payload.get("csv") or payload.get("texto")
            )

            if caminho_raw:
                caminho = Path(caminho_raw)
                if not caminho.exists() or not caminho.is_file():
                    return Response(
                        {"detail": f"Arquivo não encontrado: {caminho}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if caminho.suffix.lower() not in (".csv", ".txt"):
                    return Response(
                        {"detail": "Use arquivo .csv ou .txt."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                conteudo = caminho.read_text(encoding="utf-8-sig", errors="replace")
                return self._salvar_csv_texto(conteudo, origem="caminho", contexto=contexto)

            if isinstance(conteudo_raw, str) and conteudo_raw.strip():
                return self._salvar_csv_texto(conteudo_raw, origem="texto", contexto=contexto)

            if isinstance(payload.get("registro"), dict):
                itens = [payload["registro"]]
            elif isinstance(payload.get("registros"), list):
                itens = payload["registros"]
            else:
                itens = [payload] if ("codigo" in payload or contexto["codigo"]) else []
        elif isinstance(payload, list):
            itens = payload
        else:
            itens = []

        if not itens:
            return Response(
                {
                    "detail": (
                        "Envie um objeto manual (com 'codigo', 'data_brt', 'hora_brt'), "
                        "'registros' (lista), 'registro' (objeto), 'caminho' (.csv/.txt), "
                        "'conteudo' (texto) ou 'arquivo' (multipart)."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        cache_estacoes = {}
        preparados = []
        erros = []

        for idx, item in enumerate(itens):
            if not isinstance(item, dict):
                erros.append({"indice": idx, "erro": "Item deve ser um objeto JSON."})
                continue
            item_limpo = _normalizar_item_colunas(item)
            try:
                preparados.append(_preparar_registro(item_limpo, cache_estacoes, contexto))
            except Exception as exc:
                erros.append(
                    {
                        "indice": idx,
                        "codigo": item_limpo.get("codigo") or contexto.get("codigo"),
                        "erro": str(exc),
                    }
                )

        salvos = _persistir_lote_registros(preparados, batch_size=BATCH_SIZE)

        http_status = (
            status.HTTP_400_BAD_REQUEST
            if (erros and salvos == 0)
            else status.HTTP_200_OK
        )
        return Response(
            {
                "modo": "json",
                "recebidos": len(itens),
                "salvos": salvos,
                "erros": erros,
            },
            status=http_status,
        )

    def _salvar_csv_texto(self, conteudo: str, origem: str, contexto: dict = None):
        if not conteudo or not conteudo.strip():
            return Response(
                {"detail": "Conteúdo CSV/TXT vazio."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        delimitador = _detectar_delimitador(conteudo)
        leitor = csv.DictReader(io.StringIO(conteudo), delimiter=delimitador)

        cache_estacoes = {}
        preparados = []
        erros = []
        salvos = 0

        for linha_num, linha in enumerate(leitor, start=2):
            linha_limpa = _normalizar_item_colunas(linha)
            if not any(v not in (None, "") for v in linha_limpa.values()):
                continue
            try:
                preparados.append(_preparar_registro(linha_limpa, cache_estacoes, contexto))
            except Exception as exc:
                erros.append({"linha": linha_num, "erro": str(exc)})

            if len(preparados) >= BATCH_SIZE:
                salvos += _persistir_lote_registros(preparados, batch_size=BATCH_SIZE)
                preparados.clear()

        if preparados:
            salvos += _persistir_lote_registros(preparados, batch_size=BATCH_SIZE)
            preparados.clear()

        http_status = (
            status.HTTP_400_BAD_REQUEST
            if (erros and salvos == 0)
            else status.HTTP_200_OK
        )
        return Response(
            {
                "modo": "csv_txt",
                "origem": origem,
                "delimitador": delimitador,
                "salvos": salvos,
                "erros": erros,
            },
            status=http_status,
        )


class ImportarCsvGOView(SalvarRegistrosGOView):
    pass


class ExportarCsvGOView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = RegistroMeteorologico.objects.select_related("estacao_ref").order_by(
            "data_hora_brt", "codigo"
        )
        codigo = (request.query_params.get("codigo") or "").strip()
        uf = (request.query_params.get("uf") or "").strip()
        regiao = (request.query_params.get("regiao") or "").strip()
        data_brt = (request.query_params.get("data_brt") or "").strip()

        if codigo:
            qs = qs.filter(codigo__iexact=codigo)
        if uf:
            qs = qs.filter(estacao_ref__uf__iexact=uf)
        if regiao:
            qs = qs.filter(estacao_ref__regiao__iexact=regiao)
        if data_brt:
            qs = qs.filter(data_brt=data_brt)

        colunas = [
            "codigo",
            "estacao",
            "uf",
            "regiao",
            "data_hora_brt",
            "data_brt",
            "hora_brt",
            "data_utc",
            "hora_utc",
            *CAMPOS_NUM,
        ]

        def gerar_linhas():
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=colunas)
            writer.writeheader()
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

            for r in qs.iterator(chunk_size=1000):
                linha = {
                    "codigo": r.codigo,
                    "estacao": r.estacao,
                    "uf": r.estacao_ref.uf if r.estacao_ref else "",
                    "regiao": r.estacao_ref.regiao if r.estacao_ref else "",
                    "data_hora_brt": r.data_hora_brt.isoformat(),
                    "data_brt": r.data_brt,
                    "hora_brt": r.hora_brt,
                    "data_utc": r.data_utc,
                    "hora_utc": r.hora_utc,
                }
                for campo in CAMPOS_NUM:
                    val = getattr(r, campo)
                    linha[campo] = "" if val is None else str(val)
                writer.writerow(linha)
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

        filename = f"registros_meteo_{uf.lower() or 'brasil'}.csv"
        response = StreamingHttpResponse(gerar_linhas(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class Esp32SalvarView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        item = request.data if isinstance(request.data, dict) else {}

        codigo = (
            item.get("codigo")
            or item.get("codigo_wmo")
            or "ESP32_TESTE"
        ).strip().upper()
        estacao_nome = (item.get("estacao") or "Estacao Teste DHT11").strip() or codigo
        uf = (item.get("uf") or "GO").strip().upper()[:2]
        regiao = (item.get("regiao") or "CO").strip()[:16]

        try:
            with transaction.atomic():
                estacao_obj, _ = Estacao.objects.update_or_create(
                    codigo_wmo=codigo,
                    defaults={
                        "estacao": estacao_nome,
                        "uf": uf,
                        "regiao": regiao,
                        "ativa": True,
                    },
                )

                try:
                    dt_brt = _parse_data_hora_brt(item)
                except ValueError:
                    dt_brt = datetime.now(TZ_BRT)

                data_brt = (item.get("data_brt") or dt_brt.strftime("%d/%m/%Y")).strip()
                hora_brt = (item.get("hora_brt") or dt_brt.strftime("%H:%M")).strip()
                temp_inst = _dec(item.get("temp_inst_c"))
                umid_inst = _dec(item.get("umid_inst_pct"))

                valores = {
                    "estacao_ref": estacao_obj,
                    "estacao": estacao_nome,
                    "data_brt": data_brt,
                    "hora_brt": hora_brt,
                    "data_utc": "-",
                    "hora_utc": "",
                    "temp_inst_c": temp_inst,
                    "umid_inst_pct": umid_inst,
                }
                for campo in CAMPOS_NUM:
                    valores.setdefault(campo, None)

                salvos = _persistir_lote_registros(
                    [(codigo, dt_brt, valores)],
                    batch_size=1,
                )
        except Exception as exc:
            return Response(
                {"ok": False, "erro": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "ok": True,
                "salvos": salvos,
                "codigo": codigo,
                "data_hora_brt": dt_brt.isoformat(),
                "temp_inst_c": str(temp_inst) if temp_inst is not None else None,
                "umid_inst_pct": str(umid_inst) if umid_inst is not None else None,
            },
            status=status.HTTP_200_OK,
        )