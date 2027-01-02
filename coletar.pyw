import base64
import csv
import io
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

BASE_API = "https://apitempo.inmet.gov.br"
HEADERS = {"User-Agent": "Mozilla/5.0"}

PASTA_SAIDA = Path(r"C:\laac\dados")
PASTA_SAIDA.mkdir(parents=True, exist_ok=True)
ARQUIVO_CONFIG_UI = PASTA_SAIDA / "coletor_pyside_config.json"
ARQUIVO_CACHE_ESTACOES = PASTA_SAIDA / "cache_estacoes_br.json"
CACHE_ESTACOES_TTL_SEG = 24 * 3600  # 24 horas

TZ_UTC = timezone.utc
TZ_BRT = timezone(timedelta(hours=-3))  # Horário de Brasília

REGIOES_UFS = {
    "TODAS": [
        "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
        "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
        "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
    ],
    "Norte": ["AC", "AM", "AP", "PA", "RO", "RR", "TO"],
    "Nordeste": ["AL", "BA", "CE", "MA", "PB", "PE", "PI", "RN", "SE"],
    "Centro-Oeste": ["DF", "GO", "MS", "MT"],
    "Sudeste": ["ES", "MG", "RJ", "SP"],
    "Sul": ["PR", "RS", "SC"],
}

CABECALHO_TABELA = [
    "Data_UTC",
    "Hora_UTC",
    "Temp_Inst_C",
    "Temp_Max_C",
    "Temp_Min_C",
    "Umid_Inst_pct",
    "Umid_Max_pct",
    "Umid_Min_pct",
    "Pto_Orvalho_Inst_C",
    "Pto_Orvalho_Max_C",
    "Pto_Orvalho_Min_C",
    "Pressao_Inst_hPa",
    "Pressao_Max_hPa",
    "Pressao_Min_hPa",
    "Vento_Vel_ms",
    "Vento_Dir_graus",
    "Vento_Raj_ms",
    "Radiacao_Kj_m2",
    "Chuva_mm",
]

CABECALHO_FINAL = [
    "Codigo",
    "Estacao",
    "Data_Hora_BRT",
    "Data_BRT",
    "Hora_BRT",
] + CABECALHO_TABELA

MAPA_CAMPOS_NUM = [
    (7, "temp_inst_c"),
    (8, "temp_max_c"),
    (9, "temp_min_c"),
    (10, "umid_inst_pct"),
    (11, "umid_max_pct"),
    (12, "umid_min_pct"),
    (13, "pto_orvalho_inst_c"),
    (14, "pto_orvalho_max_c"),
    (15, "pto_orvalho_min_c"),
    (16, "pressao_inst_hpa"),
    (17, "pressao_max_hpa"),
    (18, "pressao_min_hpa"),
    (19, "vento_vel_ms"),
    (20, "vento_dir_graus"),
    (21, "vento_raj_ms"),
    (22, "radiacao_kj_m2"),
    (23, "chuva_mm"),
]

CHAVES_NUM_API = [chave for _, chave in MAPA_CAMPOS_NUM]


class ApiBloqueadaError(RuntimeError):
    """Bloqueia coleta/envio quando a API retorna erro de autenticação ou HTTP inválido."""

    def __init__(self, status_code: int, corpo: str, etapa: str = "API"):
        self.status_code = status_code
        self.corpo = (corpo or "").strip()
        self.etapa = etapa
        super().__init__(
            f"Bloqueado por erro na {etapa} (HTTP {status_code}): {self.corpo[:240]}"
        )


def _verificar_resposta_api(status_code: int, corpo: str, etapa: str = "API") -> None:
    if 200 <= status_code < 300:
        return
    if status_code in (401, 403):
        raise ApiBloqueadaError(
            status_code,
            f"Chave/credencial inválida ou expirada. {corpo}",
            etapa=etapa,
        )
    raise ApiBloqueadaError(status_code, corpo, etapa=etapa)


def listar_todas_estacoes_inmet() -> list[dict]:
    if ARQUIVO_CACHE_ESTACOES.exists():
        idade = time.time() - ARQUIVO_CACHE_ESTACOES.stat().st_mtime
        if idade < CACHE_ESTACOES_TTL_SEG:
            try:
                estacoes = json.loads(ARQUIVO_CACHE_ESTACOES.read_text(encoding="utf-8"))
                return sorted(estacoes, key=lambda x: x["codigo"])
            except Exception:
                pass

    ultimo_erro = None
    for tentativa in range(1, 4):
        try:
            r = requests.get(f"{BASE_API}/estacoes/T", headers=HEADERS, timeout=30)
            r.raise_for_status()
            estacoes = [
                {
                    "codigo": e["CD_ESTACAO"].strip(),
                    "nome": (e.get("DC_NOME") or "").strip(),
                    "estado": (e.get("SG_ESTADO") or "").strip().upper(),
                }
                for e in r.json()
                if e.get("CD_ESTACAO") and e.get("SG_ESTADO")
            ]
            try:
                ARQUIVO_CACHE_ESTACOES.write_text(
                    json.dumps(estacoes, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
            return sorted(estacoes, key=lambda x: x["codigo"])
        except Exception as exc:
            ultimo_erro = exc
            if tentativa < 3:
                time.sleep(2 * tentativa)
    raise ultimo_erro


def filtrar_estacoes(estacoes: list[dict], regiao: str, estado: str) -> list[dict]:
    if estado and estado != "TODOS":
        return [e for e in estacoes if e.get("estado") == estado]
    if regiao and regiao != "TODAS":
        ufs = set(REGIOES_UFS.get(regiao, []))
        return [e for e in estacoes if e.get("estado") in ufs]
    return estacoes


def utc_para_brt(data_str: str, hora_str: str) -> datetime:
    data_limpa = data_str.strip()
    hora_limpa = "".join(ch for ch in hora_str if ch.isdigit())[:4].zfill(4)
    for fmt in ("%d/%m/%Y %H%M", "%Y-%m-%d %H%M"):
        try:
            dt_utc = datetime.strptime(f"{data_limpa} {hora_limpa}", fmt).replace(tzinfo=TZ_UTC)
            return dt_utc.astimezone(TZ_BRT)
        except ValueError:
            continue
    raise ValueError(f"Data/hora UTC inválida: {data_str!r} {hora_str!r}")


def aguardar_tabela_estabilizar(driver, timeout: float = 12.0) -> None:
    fim = time.time() + timeout
    ultimo_total = -1
    estavel = 0
    while time.time() < fim:
        total = len(driver.find_elements(By.CSS_SELECTOR, "table tbody tr"))
        if total > 0 and total == ultimo_total:
            estavel += 1
            if estavel >= 2:
                return
        else:
            estavel = 0
            ultimo_total = total
        time.sleep(0.8)


def extrair_estacao_hoje_alvo(
    driver,
    wait,
    codigo: str,
    nome: str,
    data_alvo_brt: str,
    horas_alvo: set[int] | None = None,
) -> tuple[list[list[str]], list[str]]:
    url = f"https://tempo.inmet.gov.br/TabelaEstacoes/{codigo}"
    driver.get(url)

    tabela = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "table")))
    wait.until(lambda d: len(d.find_elements(By.CSS_SELECTOR, "table tbody tr")) > 0)
    aguardar_tabela_estabilizar(driver, timeout=12.0)

    linhas_tr = tabela.find_elements(By.CSS_SELECTOR, "tbody tr")
    if not linhas_tr:
        linhas_tr = tabela.find_elements(By.CSS_SELECTOR, "tr")

    resultado = []
    vistas_na_tabela = []

    for tr in linhas_tr:
        celulas = [c.text.strip() for c in tr.find_elements(By.CSS_SELECTOR, "th, td")]
        if not celulas or len(celulas) < 2:
            continue
        if celulas[0].lower().startswith("data") or celulas[1].upper() == "UTC":
            continue

        if len(celulas) < len(CABECALHO_TABELA):
            celulas += [""] * (len(CABECALHO_TABELA) - len(celulas))
        else:
            celulas = celulas[: len(CABECALHO_TABELA)]

        celulas = [c if c != "" else "-" for c in celulas]

        try:
            dt_brt = utc_para_brt(celulas[0], celulas[1])
        except ValueError:
            continue

        data_brt_str = dt_brt.strftime("%d/%m/%Y")
        hora_brt_str = dt_brt.strftime("%H:%M")
        vistas_na_tabela.append(f"{data_brt_str} {hora_brt_str}")

        if data_brt_str != data_alvo_brt:
            continue
        if horas_alvo is not None and dt_brt.hour not in horas_alvo:
            continue

        resultado.append(
            [
                codigo,
                nome or "-",
                f"{data_brt_str} {hora_brt_str}",
                data_brt_str,
                hora_brt_str,
            ]
            + celulas
        )

    return resultado, vistas_na_tabela


def _headers_api(api_key: str, login: str, senha: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key.strip():
        headers["X-API-KEY"] = api_key.strip()
    elif login.strip() and senha:
        token = base64.b64encode(f"{login.strip()}:{senha}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    return headers


def testar_api(api_base: str, api_key: str, login: str, senha: str) -> tuple[int, str]:
    url = f"{api_base.rstrip('/')}/contas/validar/"
    r = requests.get(url, headers=_headers_api(api_key, login, senha), timeout=20)
    return r.status_code, r.text


def _linha_para_registro_json(row: list[str]) -> dict:
    valores = (row + [""] * len(CABECALHO_FINAL))[: len(CABECALHO_FINAL)]
    dados = {
        "codigo": valores[0].strip(),
        "estacao": (valores[1] or "-").strip(),
        "data_hora_brt": valores[2].strip(),
        "data_brt": valores[3].strip(),
        "hora_brt": valores[4].strip(),
        "data_utc": valores[5].strip(),
        "hora_utc": valores[6].strip(),
    }
    for idx, chave in MAPA_CAMPOS_NUM:
        raw = valores[idx].strip()
        dados[chave] = None if raw in ("", "-") else raw.replace(",", ".")
    return dados


def _normalizar_num(valor: str | None) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip().replace(",", ".")
    return None if texto in ("", "-") else texto


def carregar_registros_csv_virgula(caminho_arquivo: str) -> list[dict]:
    conteudo = Path(caminho_arquivo).read_text(encoding="utf-8-sig", errors="replace")
    leitor = csv.DictReader(io.StringIO(conteudo), delimiter=",")
    if not leitor.fieldnames:
        raise ValueError("Arquivo CSV sem cabeçalho.")

    registros: list[dict] = []
    for linha in leitor:
        limpa = {
            (k or "").strip().lower(): (v.strip() if isinstance(v, str) else "")
            for k, v in linha.items()
        }
        if not any(limpa.values()):
            continue

        codigo = limpa.get("codigo", "").upper()
        if not codigo:
            continue

        data_brt = limpa.get("data_brt") or ""
        hora_brt = limpa.get("hora_brt") or ""
        data_hora_brt = limpa.get("data_hora_brt") or (
            f"{data_brt} {hora_brt}".strip() if data_brt or hora_brt else ""
        )

        item = {
            "codigo": codigo,
            "estacao": limpa.get("estacao") or "-",
            "data_hora_brt": data_hora_brt,
            "data_brt": data_brt,
            "hora_brt": hora_brt,
            "data_utc": limpa.get("data_utc") or "",
            "hora_utc": limpa.get("hora_utc") or "",
        }
        for chave in CHAVES_NUM_API:
            item[chave] = _normalizar_num(limpa.get(chave))
        registros.append(item)

    return registros


def enviar_registros_api(
    api_base: str, api_key: str, login: str, senha: str, linhas: list[list[str]]
) -> tuple[int, str]:
    payload = {"registros": [_linha_para_registro_json(r) for r in linhas]}
    return enviar_payload_api(api_base, api_key, login, senha, payload)


def enviar_payload_api(
    api_base: str, api_key: str, login: str, senha: str, payload: dict
) -> tuple[int, str]:
    url = f"{api_base.rstrip('/')}/meteo/go/salvar/"
    headers = _headers_api(api_key, login, senha)
    headers["Content-Type"] = "application/json"
    r = requests.post(url, headers=headers, json=payload, timeout=60)
    return r.status_code, r.text


def _parse_horas(texto: str) -> set[int] | None:
    limpo = (texto or "").strip().lower()
    if not limpo or limpo in {"todos", "todas", "*"}:
        return None
    horas = set()
    for parte in limpo.split(","):
        token = parte.strip().split(":")[0]
        if token.isdigit():
            h = int(token)
            if 0 <= h <= 23:
                horas.add(h)
    return horas or None


class ColetaWorker(QThread):
    log_signal = Signal(str)
    finalizado_signal = Signal(bool, str)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self) -> None:
        try:
            agora_brt = datetime.now(TZ_BRT)
            modo = self.cfg.get("modo_coleta", "hora_atual")

            if modo == "hora_atual":
                dt_ref = agora_brt.replace(minute=0, second=0, microsecond=0)
                data_alvo_brt = dt_ref.strftime("%d/%m/%Y")
                dt_alvo = dt_ref
                horas_alvo = {dt_ref.hour}
            elif modo == "todo_dia":
                data_alvo_brt = (self.cfg.get("data_alvo") or "").strip() or agora_brt.strftime("%d/%m/%Y")
                try:
                    dt_alvo = datetime.strptime(data_alvo_brt, "%d/%m/%Y")
                except ValueError:
                    self.finalizado_signal.emit(False, f"Data alvo inválida: {data_alvo_brt}")
                    return
                horas_alvo = None
            else:
                data_alvo_brt = (self.cfg.get("data_alvo") or "").strip() or agora_brt.strftime("%d/%m/%Y")
                try:
                    dt_alvo = datetime.strptime(data_alvo_brt, "%d/%m/%Y")
                except ValueError:
                    self.finalizado_signal.emit(False, f"Data alvo inválida: {data_alvo_brt}")
                    return
                horas_alvo = _parse_horas(self.cfg.get("horas_alvo") or "")

            horas_txt = (
                "TODOS"
                if horas_alvo is None
                else ", ".join(f"{h:02d}:00" for h in sorted(horas_alvo))
            )
            regiao = self.cfg.get("regiao", "TODAS")
            estado = self.cfg.get("estado", "TODOS")
            self.log_signal.emit(
                f"Modo: {modo} | Região: {regiao} | Estado: {estado} | Data alvo (BRT): {data_alvo_brt} | Horas: {horas_txt}"
            )

            try:
                status_teste, corpo_teste = testar_api(
                    self.cfg["api_base"],
                    self.cfg["api_key"],
                    self.cfg["login"],
                    self.cfg["senha"],
                )
                _verificar_resposta_api(status_teste, corpo_teste, etapa="pré-validação")
            except ApiBloqueadaError as exc:
                self.finalizado_signal.emit(False, str(exc))
                return

            if dt_alvo.date() < agora_brt.date():
                self.log_signal.emit(
                    "Aviso: a tabela web do INMET só expõe a janela recente; para dias anteriores use 'Ler CSV (vírgula)'."
                )

            todas_estacoes = listar_todas_estacoes_inmet()
            estacoes_alvo = filtrar_estacoes(todas_estacoes, regiao, estado)
            self.log_signal.emit(
                f"Total de estações selecionadas ({regiao} / {estado}): {len(estacoes_alvo)}"
            )
            if not estacoes_alvo:
                self.finalizado_signal.emit(False, "Nenhuma estação encontrada para o filtro selecionado.")
                return

            options = Options()
            if self.cfg.get("headless"):
                options.add_argument("--headless=new")
                options.add_argument("--disable-gpu")
            else:
                options.add_argument("--start-maximized")

            driver = webdriver.Chrome(options=options)
            wait = WebDriverWait(driver, 25)

            total_enviados = 0
            total_falhas_api = 0

            try:
                for i, est in enumerate(estacoes_alvo, start=1):
                    cod = est["codigo"]
                    nome = est["nome"]
                    uf = est.get("estado", "")
                    try:
                        linhas, vistas = extrair_estacao_hoje_alvo(
                            driver, wait, cod, nome, data_alvo_brt, horas_alvo
                        )
                        if linhas:
                            status_code, corpo = enviar_registros_api(
                                self.cfg["api_base"],
                                self.cfg["api_key"],
                                self.cfg["login"],
                                self.cfg["senha"],
                                linhas,
                            )
                            try:
                                _verificar_resposta_api(status_code, corpo, etapa=f"envio {cod}")
                            except ApiBloqueadaError as exc:
                                self.log_signal.emit(f"BLOQUEIO: {exc}")
                                raise

                            horas_ok = sorted({r[4] for r in linhas})
                            total_enviados += len(linhas)
                            self.log_signal.emit(
                                f"[{i}/{len(estacoes_alvo)}] {cod} ({uf}) - {nome}: API HTTP {status_code} ({len(linhas)} reg. | horas={horas_ok}) -> {corpo[:180]}"
                            )
                        else:
                            amostra = ", ".join(vistas[:5]) if vistas else "nenhuma data válida"
                            self.log_signal.emit(
                                f"[{i}/{len(estacoes_alvo)}] {cod} ({uf}) - {nome}: SEM HORAS ALVO (tabela trouxe {len(vistas)} linhas; ex.: {amostra})"
                            )
                    except ApiBloqueadaError:
                        total_falhas_api += 1
                        raise
                    except Exception as exc:
                        total_falhas_api += 1
                        motivo = str(exc).splitlines()[0]
                        self.log_signal.emit(
                            f"[{i}/{len(estacoes_alvo)}] {cod} ({uf}) - {nome}: ERRO - {motivo}"
                        )
                    time.sleep(1.5)
            finally:
                try:
                    driver.quit()
                except Exception:
                    pass

            self.finalizado_signal.emit(
                True,
                f"Coleta finalizada. Registros enviados: {total_enviados} | Falhas/erros: {total_falhas_api}",
            )
        except ApiBloqueadaError as exc:
            self.finalizado_signal.emit(False, str(exc))
        except Exception as exc:
            self.finalizado_signal.emit(False, f"Erro fatal na coleta: {exc}")


class ImportCsvWorker(QThread):
    log_signal = Signal(str)
    finalizado_signal = Signal(bool, str)

    def __init__(self, cfg: dict, caminho_arquivo: str):
        super().__init__()
        self.cfg = cfg
        self.caminho_arquivo = caminho_arquivo

    def run(self) -> None:
        try:
            registros = carregar_registros_csv_virgula(self.caminho_arquivo)
            if not registros:
                self.finalizado_signal.emit(False, "Nenhum registro válido encontrado no CSV.")
                return

            tamanho_lote = 50
            total_lotes = (len(registros) + tamanho_lote - 1) // tamanho_lote
            enviados = 0

            for idx in range(0, len(registros), tamanho_lote):
                lote = registros[idx : idx + tamanho_lote]
                num_lote = (idx // tamanho_lote) + 1
                status_code, corpo = enviar_payload_api(
                    self.cfg["api_base"],
                    self.cfg["api_key"],
                    self.cfg["login"],
                    self.cfg["senha"],
                    {"registros": lote},
                )
                try:
                    _verificar_resposta_api(status_code, corpo, etapa=f"CSV lote {num_lote}/{total_lotes}")
                except ApiBloqueadaError as exc:
                    self.finalizado_signal.emit(
                        False,
                        f"{exc} (enviados antes do bloqueio: {enviados})",
                    )
                    return

                enviados += len(lote)
                self.log_signal.emit(
                    f"CSV lote {num_lote}/{total_lotes}: HTTP {status_code} ({len(lote)} reg.) -> {corpo[:180]}"
                )

            self.finalizado_signal.emit(
                True,
                f"Importação CSV concluída. Enviados: {enviados} | Lotes com falha: 0",
            )
        except Exception as exc:
            self.finalizado_signal.emit(False, f"Erro ao ler/enviar CSV: {exc}")


class JanelaColetor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Coletor INMET -> API Django (PySide6)")
        self.resize(800, 600)
        self.worker = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        grid = QGridLayout()
        self.txt_api_base = QLineEdit("http://127.0.0.1:8000/api/v1")
        self.txt_login = QLineEdit()
        self.txt_login.setPlaceholderText("guilherme")
        self.txt_senha = QLineEdit()
        self.txt_senha.setEchoMode(QLineEdit.Password)
        self.txt_api_key = QLineEdit()
        self.txt_api_key.setEchoMode(QLineEdit.Password)
        self.txt_api_key.setPlaceholderText("metgo_...")

        self.cmb_regiao = QComboBox()
        self.cmb_regiao.addItem("Todas as regiões", "TODAS")
        for regiao in ("Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"):
            self.cmb_regiao.addItem(regiao, regiao)

        self.cmb_estado = QComboBox()

        self.cmb_modo_coleta = QComboBox()
        self.cmb_modo_coleta.addItem("Apenas hora atual (cheia)", "hora_atual")
        self.cmb_modo_coleta.addItem("Todo o dia (todas as horas)", "todo_dia")
        self.cmb_modo_coleta.addItem("Personalizado (Data/Horas)", "personalizado")

        self.txt_data_alvo = QLineEdit()
        self.txt_data_alvo.setPlaceholderText("DD/MM/AAAA (vazio = hoje BRT)")
        self.txt_horas_alvo = QLineEdit("")
        self.txt_horas_alvo.setPlaceholderText("ex.: 9, 15, 21 (vazio = todos)")

        grid.addWidget(QLabel("URL da API:"), 0, 0)
        grid.addWidget(self.txt_api_base, 0, 1, 1, 3)
        grid.addWidget(QLabel("Login:"), 1, 0)
        grid.addWidget(self.txt_login, 1, 1)
        grid.addWidget(QLabel("Senha:"), 1, 2)
        grid.addWidget(self.txt_senha, 1, 3)
        grid.addWidget(QLabel("Chave API (X-API-KEY):"), 2, 0)
        grid.addWidget(self.txt_api_key, 2, 1, 1, 3)
        grid.addWidget(QLabel("Região:"), 3, 0)
        grid.addWidget(self.cmb_regiao, 3, 1)
        grid.addWidget(QLabel("Estado (UF):"), 3, 2)
        grid.addWidget(self.cmb_estado, 3, 3)
        grid.addWidget(QLabel("Escopo da coleta:"), 4, 0)
        grid.addWidget(self.cmb_modo_coleta, 4, 1, 1, 3)
        grid.addWidget(QLabel("Data alvo BRT:"), 5, 0)
        grid.addWidget(self.txt_data_alvo, 5, 1)
        grid.addWidget(QLabel("Horas alvo BRT:"), 5, 2)
        grid.addWidget(self.txt_horas_alvo, 5, 3)
        layout.addLayout(grid)

        opcoes = QHBoxLayout()
        self.chk_headless = QCheckBox("Chrome headless")
        opcoes.addWidget(self.chk_headless)
        opcoes.addStretch()
        layout.addLayout(opcoes)

        botoes = QHBoxLayout()
        self.btn_testar = QPushButton("Testar API")
        self.btn_rodar = QPushButton("Rodar Coleta")
        self.btn_ler_csv = QPushButton("Ler CSV (vírgula)")
        self.btn_limpar = QPushButton("Limpar Log")
        botoes.addWidget(self.btn_testar)
        botoes.addWidget(self.btn_rodar)
        botoes.addWidget(self.btn_ler_csv)
        botoes.addWidget(self.btn_limpar)
        layout.addLayout(botoes)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        layout.addWidget(self.txt_log)

        self.cmb_regiao.currentIndexChanged.connect(self._atualizar_estados_por_regiao)
        self.cmb_modo_coleta.currentIndexChanged.connect(self._atualizar_campos_modo)
        self.btn_testar.clicked.connect(self._on_testar_api)
        self.btn_rodar.clicked.connect(self._on_rodar_coleta)
        self.btn_ler_csv.clicked.connect(self._on_ler_csv)
        self.btn_limpar.clicked.connect(self.txt_log.clear)

        self._atualizar_estados_por_regiao()
        self._carregar_config()
        self._atualizar_campos_modo()

    def _atualizar_estados_por_regiao(self, estado_preferido: str | None = None) -> None:
        regiao = self.cmb_regiao.currentData() or "TODAS"
        ufs = REGIOES_UFS.get(regiao, REGIOES_UFS["TODAS"])
        estado_atual = estado_preferido if isinstance(estado_preferido, str) else self.cmb_estado.currentData()

        self.cmb_estado.blockSignals(True)
        self.cmb_estado.clear()
        self.cmb_estado.addItem("Todos os estados", "TODOS")
        for uf in ufs:
            self.cmb_estado.addItem(uf, uf)

        if estado_atual:
            idx = self.cmb_estado.findData(estado_atual)
            if idx >= 0:
                self.cmb_estado.setCurrentIndex(idx)
        self.cmb_estado.blockSignals(False)

    def _atualizar_campos_modo(self) -> None:
        modo = self.cmb_modo_coleta.currentData()
        if modo == "hora_atual":
            self.txt_data_alvo.setEnabled(False)
            self.txt_horas_alvo.setEnabled(False)
        elif modo == "todo_dia":
            self.txt_data_alvo.setEnabled(True)
            self.txt_horas_alvo.setEnabled(False)
        else:
            self.txt_data_alvo.setEnabled(True)
            self.txt_horas_alvo.setEnabled(True)

    def _log(self, msg: str) -> None:
        tag = datetime.now(TZ_BRT).strftime("%H:%M:%S")
        self.txt_log.appendPlainText(f"[{tag}] {msg}")

    def _config_atual(self) -> dict:
        return {
            "api_base": self.txt_api_base.text().strip(),
            "login": self.txt_login.text().strip(),
            "senha": self.txt_senha.text(),
            "api_key": self.txt_api_key.text().strip(),
            "regiao": self.cmb_regiao.currentData(),
            "estado": self.cmb_estado.currentData(),
            "modo_coleta": self.cmb_modo_coleta.currentData(),
            "data_alvo": self.txt_data_alvo.text().strip(),
            "horas_alvo": self.txt_horas_alvo.text().strip(),
            "headless": self.chk_headless.isChecked(),
        }

    def _salvar_config(self) -> None:
        cfg = self._config_atual()
        dados = {k: v for k, v in cfg.items() if k != "senha"}
        try:
            ARQUIVO_CONFIG_UI.write_text(json.dumps(dados, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _carregar_config(self) -> None:
        if not ARQUIVO_CONFIG_UI.exists():
            return
        try:
            dados = json.loads(ARQUIVO_CONFIG_UI.read_text(encoding="utf-8"))
            self.txt_api_base.setText(dados.get("api_base") or "http://127.0.0.1:8000/api/v1")
            self.txt_login.setText(dados.get("login") or "")
            self.txt_api_key.setText(dados.get("api_key") or "")
            self.txt_data_alvo.setText(dados.get("data_alvo") or "")
            self.txt_horas_alvo.setText(dados.get("horas_alvo") or "")
            self.chk_headless.setChecked(bool(dados.get("headless")))

            regiao_salva = dados.get("regiao") or "TODAS"
            idx_r = self.cmb_regiao.findData(regiao_salva)
            if idx_r >= 0:
                self.cmb_regiao.setCurrentIndex(idx_r)
            self._atualizar_estados_por_regiao(dados.get("estado") or "TODOS")

            modo_salvo = dados.get("modo_coleta") or "hora_atual"
            idx = self.cmb_modo_coleta.findData(modo_salvo)
            if idx >= 0:
                self.cmb_modo_coleta.setCurrentIndex(idx)
        except Exception:
            pass

    def _set_ocupado(self, ocupado: bool) -> None:
        for btn in (self.btn_testar, self.btn_rodar, self.btn_ler_csv):
            btn.setEnabled(not ocupado)

    def _on_testar_api(self) -> None:
        self._salvar_config()
        cfg = self._config_atual()
        try:
            status_code, corpo = testar_api(cfg["api_base"], cfg["api_key"], cfg["login"], cfg["senha"])
            _verificar_resposta_api(status_code, corpo, etapa="Testar API")
            self._log(f"Testar API -> HTTP {status_code}: {corpo}")
        except ApiBloqueadaError as exc:
            self._log(f"BLOQUEADO: {exc}")
        except Exception as exc:
            self._log(f"Falha ao conectar na API: {exc}")

    def _on_rodar_coleta(self) -> None:
        self._salvar_config()
        self._set_ocupado(True)
        self._log("Iniciando coleta e envio direto para a API...")
        self.worker = ColetaWorker(self._config_atual())
        self.worker.log_signal.connect(self._log)
        self.worker.finalizado_signal.connect(self._on_coleta_finalizada)
        self.worker.start()

    def _on_ler_csv(self) -> None:
        caminho, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar arquivo CSV separado por vírgula",
            str(PASTA_SAIDA),
            "Arquivos CSV/TXT (*.csv *.txt);;Todos os arquivos (*.*)",
        )
        if not caminho:
            return
        self._salvar_config()
        self._set_ocupado(True)
        self._log(f"Lendo CSV (vírgula): {caminho}")
        self.worker = ImportCsvWorker(self._config_atual(), caminho)
        self.worker.log_signal.connect(self._log)
        self.worker.finalizado_signal.connect(self._on_coleta_finalizada)
        self.worker.start()

    def _on_coleta_finalizada(self, ok: bool, msg: str) -> None:
        self._set_ocupado(False)
        self._log(msg if ok else f"ERRO: {msg}")


def main() -> None:
    app = QApplication(sys.argv)
    janela = JanelaColetor()
    janela.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
