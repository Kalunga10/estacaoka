import csv
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
import re
import sys
import unicodedata

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
import requests

TZ_BRT = timezone(timedelta(hours=-3))

CAMPOS_REGISTRO = [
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
]


def _norm(texto: str) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    sem_acentos = "".join(ch for ch in base if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem_acentos).strip().lower()


def _limpar_num(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (int, float)):
        return str(valor)
    s = str(valor).strip()
    if not s or s.lower() in {"nan", "none", "null", "-"}:
        return ""
    s = s.replace("\xa0", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    if s.startswith("."):
        s = "0" + s
    elif s.startswith("-."):
        s = "-0." + s[2:]
    return s


def _normalizar_data_br(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    s = str(valor).strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return s


def _normalizar_hora_utc(valor) -> tuple[str, int, int]:
    if valor is None:
        return "", 0, 0
    s = str(valor).strip().upper().replace("UTC", "").replace(":", "").strip()
    if s.isdigit():
        s = s.zfill(4)
        h = int(s[:2])
        m = int(s[2:4]) if len(s) >= 4 else 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            return f"{h:02d}{m:02d}", h, m
    m_match = re.match(r"^(\d{1,2})[^\d]?(\d{2})?$", s)
    if m_match:
        h = int(m_match.group(1))
        m = int(m_match.group(2) or 0)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return f"{h:02d}{m:02d}", h, m
    return "", 0, 0


def _normalizar_data_fundacao(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%Y-%m-%d")
    s = str(valor).strip()
    if not s or s == "-":
        return ""
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y", "%y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _mapear_colunas_cabecalho(headers: list[str]) -> dict[str, int]:
    """Mapeia índices do layout INMET (com prioridade para o layout clássico de 19 colunas)."""
    norms = [_norm(h) for h in headers]
    layout_classico = (
        any("bulbo seco" in n for n in norms)
        and any("ponto de orvalho" in n for n in norms)
        and any("umidade rel." in n for n in norms)
    )
    if layout_classico and len(headers) >= 19:
        return {
            "data": 0,
            "hora": 1,
            "chuva_mm": 2,
            "pressao_inst_hpa": 3,
            "pressao_max_hpa": 4,
            "pressao_min_hpa": 5,
            "radiacao_kj_m2": 6,
            "temp_inst_c": 7,
            "pto_orvalho_inst_c": 8,
            "temp_max_c": 9,
            "temp_min_c": 10,
            "pto_orvalho_max_c": 11,
            "pto_orvalho_min_c": 12,
            "umid_max_pct": 13,
            "umid_min_pct": 14,
            "umid_inst_pct": 15,
            "vento_dir_graus": 16,
            "vento_raj_ms": 17,
            "vento_vel_ms": 18,
        }

    mapa: dict[str, int] = {}
    press_idx: list[int] = []
    temp_idx: list[int] = []
    orvalho_idx: list[int] = []
    umid_idx: list[int] = []

    for i, n in enumerate(norms):
        if n in {"data", "data (yyyy-mm-dd)"}:
            mapa["data"] = i
        elif "hora" in n:
            mapa["hora"] = i
        elif "precipitacao" in n or "chuva" in n:
            mapa.setdefault("chuva_mm", i)
        elif "radiacao" in n:
            mapa.setdefault("radiacao_kj_m2", i)
        elif "pressao atmosferica" in n or n.startswith("pressao"):
            press_idx.append(i)
        elif "ponto de orvalho" in n or "orvalho" in n:
            orvalho_idx.append(i)
        elif "temperatura do ar" in n or "temperatura" in n:
            temp_idx.append(i)
        elif "umidade relativa" in n or "umidade" in n:
            umid_idx.append(i)
        elif "vento, velocidade" in n or "velocidade do vento" in n:
            mapa.setdefault("vento_vel_ms", i)
        elif "vento, direcao" in n or "direcao do vento" in n:
            mapa.setdefault("vento_dir_graus", i)
        elif "vento, rajada" in n or "rajada" in n:
            mapa.setdefault("vento_raj_ms", i)

    if len(press_idx) >= 1:
        mapa["pressao_inst_hpa"] = press_idx[0]
    if len(press_idx) >= 2:
        mapa["pressao_max_hpa"] = press_idx[1]
    if len(press_idx) >= 3:
        mapa["pressao_min_hpa"] = press_idx[2]

    if len(temp_idx) >= 1:
        mapa["temp_inst_c"] = temp_idx[0]
    if len(temp_idx) >= 2:
        mapa["temp_max_c"] = temp_idx[1]
    if len(temp_idx) >= 3:
        mapa["temp_min_c"] = temp_idx[2]

    if len(orvalho_idx) >= 1:
        mapa["pto_orvalho_inst_c"] = orvalho_idx[0]
    if len(orvalho_idx) >= 2:
        mapa["pto_orvalho_max_c"] = orvalho_idx[1]
    if len(orvalho_idx) >= 3:
        mapa["pto_orvalho_min_c"] = orvalho_idx[2]

    if len(umid_idx) >= 1:
        mapa["umid_inst_pct"] = umid_idx[0]
    if len(umid_idx) >= 2:
        mapa["umid_max_pct"] = umid_idx[1]
    if len(umid_idx) >= 3:
        mapa["umid_min_pct"] = umid_idx[2]

    return mapa


def _ler_linhas_arquivo(caminho: Path) -> list[list[object]]:
    ext = caminho.suffix.lower()
    if ext in {".xlsx", ".xlsm"}:
        try:
            import openpyxl
        except ImportError as exc:
            raise RuntimeError("Instale openpyxl para ler arquivos .xlsx.") from exc
        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
        ws = wb.active
        linhas = [list(row) for row in ws.iter_rows(values_only=True)]
        wb.close()
        return linhas

    if ext == ".xls":
        try:
            import pandas as pd
        except ImportError as exc:
            raise RuntimeError("Instale pandas e xlrd para ler arquivos .xls.") from exc
        df = pd.read_excel(caminho, header=None)
        return df.fillna("").values.tolist()

    raw = caminho.read_bytes()
    texto = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if texto is None:
        texto = raw.decode("latin-1", errors="replace")

    primeira = next((ln for ln in texto.splitlines() if ln.strip()), "")
    sep = ";" if primeira.count(";") >= primeira.count(",") else ","
    reader = csv.reader(io.StringIO(texto), delimiter=sep)
    return [row for row in reader]


def parsear_arquivo_inmet(caminho: Path) -> tuple[dict, list[dict]]:
    linhas = _ler_linhas_arquivo(caminho)
    meta_raw: dict[str, object] = {}
    idx_cabecalho = -1

    for i, row in enumerate(linhas[:25]):
        c0_raw = row[0] if len(row) > 0 else ""
        c1_raw = row[1] if len(row) > 1 else ""
        c0 = re.sub(r"[:\s]+$", "", _norm(c0_raw))
        if c0 and c1_raw is not None and str(c1_raw).strip() != "":
            meta_raw[c0] = c1_raw

        linha_norm = [_norm(x) for x in row]
        if any(x.startswith("data") for x in linha_norm) and any("hora" in x for x in linha_norm):
            idx_cabecalho = i
            break

    if idx_cabecalho == -1:
        raise ValueError(f"Cabeçalho de dados não encontrado em {caminho.name}.")

    cabecalho = [("" if v is None else str(v)) for v in linhas[idx_cabecalho]]
    mapa = _mapear_colunas_cabecalho(cabecalho)

    codigo_wmo = str(
        meta_raw.get("codigo (wmo)")
        or meta_raw.get("codigo wmo")
        or meta_raw.get("codigo")
        or ""
    ).strip().upper()
    if not codigo_wmo:
        m = re.search(r"_(A\d{3}|[A-Z0-9]{4})_", caminho.name.upper())
        if m:
            codigo_wmo = m.group(1)

    estacao_nome = str(meta_raw.get("estacao") or codigo_wmo or caminho.stem).strip()
    uf = str(meta_raw.get("uf") or "").strip().upper()[:2]
    regiao = str(meta_raw.get("regiao") or "").strip()[:16]
    data_fund_raw = (
        meta_raw.get("data de fundacao")
        or meta_raw.get("data fundacao")
        or meta_raw.get("data_fundacao")
    )

    estacao_payload = {
        "regiao": regiao,
        "uf": uf,
        "estacao": estacao_nome,
        "codigo_wmo": codigo_wmo,
        "latitude": _limpar_num(meta_raw.get("latitude")) or None,
        "longitude": _limpar_num(meta_raw.get("longitude")) or None,
        "altitude": _limpar_num(meta_raw.get("altitude")) or None,
        "data_fundacao": _normalizar_data_fundacao(data_fund_raw) or None,
        "ativa": True,
    }

    registros: list[dict] = []
    for row in linhas[idx_cabecalho + 1 :]:
        if not row or not any(str(x or "").strip() for x in row):
            continue

        def get_col(chave: str):
            pos = mapa.get(chave)
            if pos is None or pos >= len(row):
                return ""
            return row[pos]

        data_br = _normalizar_data_br(get_col("data"))
        hora_utc_compacta, h_utc, m_utc = _normalizar_hora_utc(get_col("hora"))
        if not data_br or not hora_utc_compacta or not codigo_wmo:
            continue

        dt_utc = datetime.strptime(f"{data_br} {hora_utc_compacta}", "%d/%m/%Y %H%M").replace(
            tzinfo=timezone.utc
        )
        dt_brt = dt_utc.astimezone(TZ_BRT)

        item = {
            "codigo": codigo_wmo,
            "estacao": estacao_nome,
            "uf": uf,
            "regiao": regiao,
            "data_hora_brt": dt_brt.isoformat(),
            "data_brt": dt_brt.strftime("%d/%m/%Y"),
            "hora_brt": dt_brt.strftime("%H:%M"),
            "data_utc": data_br,
            "hora_utc": f"{h_utc:02d}:{m_utc:02d}",
        }
        for campo in CAMPOS_REGISTRO:
            val_num = _limpar_num(get_col(campo))
            item[campo] = val_num if val_num != "" else None
        registros.append(item)

    return estacao_payload, registros


def resolver_base_api(url_raw: str) -> str:
    base = (url_raw or "").strip().rstrip("/")
    for sufixo in (
        "/meteo/go/salvar",
        "/meteo/go/estacoes/salvar",
        "/meteo/go/estacoes",
        "/meteo/go",
    ):
        if base.endswith(sufixo):
            base = base[: -len(sufixo)]
            break
    if not base.endswith("/api/v1"):
        base = f"{base}/api/v1"
    return base


class ImportacaoLoteWorker(QThread):
    log_signal = Signal(str)
    progresso_signal = Signal(int, int)
    finished_signal = Signal(str)

    def __init__(self, arquivos: list[Path], config: dict):
        super().__init__()
        self.arquivos = arquivos
        self.config = config
        self._cancelar = False

    def cancelar(self) -> None:
        self._cancelar = True

    def log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_signal.emit(f"[{stamp}] {msg}")

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        api_key = self.config["api_key"].strip()
        if api_key:
            headers["X-API-KEY"] = api_key
        return headers

    def _auth(self):
        user = self.config["login"].strip()
        pwd = self.config["senha"]
        return (user, pwd) if user and pwd else None

    def run(self) -> None:
        base_api = resolver_base_api(self.config["api_url"])
        url_estacoes = f"{base_api}/meteo/go/estacoes/salvar/"
        url_registros = f"{base_api}/meteo/go/salvar/"
        uf_filtro = self.config["uf_filtro"].strip().upper()
        lote_tam = max(50, int(self.config["tamanho_lote"]))

        total_arq = len(self.arquivos)
        total_est_salvas = 0
        total_reg_salvos = 0
        total_erros = 0

        self.progresso_signal.emit(0, total_arq)

        for idx, caminho in enumerate(self.arquivos, start=1):
            if self._cancelar:
                self.log("Importação cancelada pelo utilizador.")
                break

            try:
                estacao, registros = parsear_arquivo_inmet(caminho)
                if not estacao.get("codigo_wmo"):
                    raise ValueError("Código WMO não identificado.")

                if uf_filtro and estacao.get("uf", "").upper() != uf_filtro:
                    self.log(
                        f"[{idx}/{total_arq}] {caminho.name}: ignorado (UF={estacao.get('uf')} != {uf_filtro})"
                    )
                    self.progresso_signal.emit(idx, total_arq)
                    continue

                self.log(
                    f"[{idx}/{total_arq}] {caminho.name}: meta lida -> "
                    f"WMO={estacao['codigo_wmo']} | EST={estacao['estacao']} | "
                    f"UF={estacao['uf'] or '-'} | REG={estacao['regiao'] or '-'} | "
                    f"LAT={estacao['latitude']} | LON={estacao['longitude']} | "
                    f"ALT={estacao['altitude']} | FUND={estacao['data_fundacao']}"
                )

                resp_est = requests.post(
                    url_estacoes,
                    headers=self._headers(),
                    auth=self._auth(),
                    json=estacao,
                    timeout=30,
                )
                if resp_est.status_code >= 400:
                    total_erros += 1
                    self.log(
                        f"[{idx}/{total_arq}] {caminho.name}: ERRO estação HTTP {resp_est.status_code} -> {resp_est.text[:200]}"
                    )
                    self.progresso_signal.emit(idx, total_arq)
                    continue

                dados_est = resp_est.json() if resp_est.content else {}
                if dados_est.get("erros"):
                    total_erros += 1
                    self.log(
                        f"[{idx}/{total_arq}] {caminho.name}: AVISO estação erros={dados_est['erros']}"
                    )
                total_est_salvas += 1

                salvos_arq = 0
                for i in range(0, len(registros), lote_tam):
                    if self._cancelar:
                        break
                    fatia = registros[i : i + lote_tam]
                    resp_reg = requests.post(
                        url_registros,
                        headers=self._headers(),
                        auth=self._auth(),
                        json={"registros": fatia},
                        timeout=60,
                    )
                    if resp_reg.status_code >= 400:
                        total_erros += 1
                        self.log(
                            f"[{idx}/{total_arq}] {estacao['codigo_wmo']} lote {i//lote_tam + 1}: "
                            f"ERRO HTTP {resp_reg.status_code} -> {resp_reg.text[:200]}"
                        )
                    else:
                        dados = resp_reg.json() if resp_reg.content else {}
                        salvos_arq += int(dados.get("salvos", len(fatia)))
                        if dados.get("erros"):
                            total_erros += len(dados["erros"])
                            self.log(
                                f"[{idx}/{total_arq}] {estacao['codigo_wmo']} lote {i//lote_tam + 1}: "
                                f"{len(dados['erros'])} erro(s) no servidor."
                            )

                total_reg_salvos += salvos_arq
                self.log(
                    f"[{idx}/{total_arq}] {estacao['codigo_wmo']} ({estacao['estacao']}) "
                    f"UF={estacao['uf'] or '-'}: estação OK | {salvos_arq}/{len(registros)} registros salvos."
                )

            except Exception as exc:
                total_erros += 1
                self.log(f"[{idx}/{total_arq}] {caminho.name}: ERRO -> {exc}")

            self.progresso_signal.emit(idx, total_arq)

        resumo = (
            f"Concluído. Estações salvas: {total_est_salvas} | "
            f"Registros salvos: {total_reg_salvos} | Erros: {total_erros}"
        )
        self.log(resumo)
        self.finished_signal.emit(resumo)


class JanelaImportadorLote(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Importador em Lote INMET -> Estações + Registros (PySide6)")
        self.resize(920, 620)
        self.worker: ImportacaoLoteWorker | None = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        grid = QGridLayout()
        self.txt_api_url = QLineEdit("http://127.0.0.1:8000/api/v1")
        self.txt_login = QLineEdit("guilherme")
        self.txt_senha = QLineEdit()
        self.txt_senha.setEchoMode(QLineEdit.Password)
        self.txt_api_key = QLineEdit()
        self.txt_api_key.setEchoMode(QLineEdit.Password)
        self.txt_uf = QLineEdit("")
        self.txt_uf.setPlaceholderText("Ex: GO (vazio = todas)")
        self.spin_lote = QSpinBox()
        self.spin_lote.setRange(50, 5000)
        self.spin_lote.setValue(500)
        self.chk_subpastas = QCheckBox("Incluir subpastas ao adicionar pasta")
        self.chk_subpastas.setChecked(True)

        grid.addWidget(QLabel("API Base:"), 0, 0)
        grid.addWidget(self.txt_api_url, 0, 1, 1, 3)
        grid.addWidget(QLabel("Login:"), 1, 0)
        grid.addWidget(self.txt_login, 1, 1)
        grid.addWidget(QLabel("Senha:"), 1, 2)
        grid.addWidget(self.txt_senha, 1, 3)
        grid.addWidget(QLabel("X-API-KEY:"), 2, 0)
        grid.addWidget(self.txt_api_key, 2, 1, 1, 3)
        grid.addWidget(QLabel("Filtro UF:"), 3, 0)
        grid.addWidget(self.txt_uf, 3, 1)
        grid.addWidget(QLabel("Tamanho do lote:"), 3, 2)
        grid.addWidget(self.spin_lote, 3, 3)

        layout.addLayout(grid)
        layout.addWidget(self.chk_subpastas)

        botoes_arq = QHBoxLayout()
        self.btn_add_arq = QPushButton("Adicionar Arquivos")
        self.btn_add_pasta = QPushButton("Adicionar Pasta")
        self.btn_remover = QPushButton("Remover Selecionados")
        self.btn_limpar_lista = QPushButton("Limpar Lista")
        botoes_arq.addWidget(self.btn_add_arq)
        botoes_arq.addWidget(self.btn_add_pasta)
        botoes_arq.addWidget(self.btn_remover)
        botoes_arq.addWidget(self.btn_limpar_lista)
        layout.addLayout(botoes_arq)

        self.lista_arquivos = QListWidget()
        self.lista_arquivos.setSelectionMode(QListWidget.ExtendedSelection)
        self.lista_arquivos.setMaximumHeight(170)
        layout.addWidget(self.lista_arquivos)

        botoes_acao = QHBoxLayout()
        self.btn_importar = QPushButton("Cadastrar Estações e Importar")
        self.btn_parar = QPushButton("Parar")
        self.btn_parar.setEnabled(False)
        self.btn_limpar_log = QPushButton("Limpar Log")
        botoes_acao.addWidget(self.btn_importar)
        botoes_acao.addWidget(self.btn_parar)
        botoes_acao.addWidget(self.btn_limpar_log)
        layout.addLayout(botoes_acao)

        self.barra = QProgressBar()
        layout.addWidget(self.barra)

        self.txt_log = QTextEdit()
        self.txt_log.setReadOnly(True)
        layout.addWidget(self.txt_log)

        self.btn_add_arq.clicked.connect(self.adicionar_arquivos)
        self.btn_add_pasta.clicked.connect(self.adicionar_pasta)
        self.btn_remover.clicked.connect(self.remover_selecionados)
        self.btn_limpar_lista.clicked.connect(self.lista_arquivos.clear)
        self.btn_importar.clicked.connect(self.iniciar_importacao)
        self.btn_parar.clicked.connect(self.parar_importacao)
        self.btn_limpar_log.clicked.connect(self.txt_log.clear)

    def _arquivos_atuais(self) -> set[str]:
        return {self.lista_arquivos.item(i).text() for i in range(self.lista_arquivos.count())}

    def adicionar_arquivos(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Selecionar arquivos INMET",
            "",
            "Planilhas e CSV (*.csv *.txt *.xlsx *.xlsm *.xls);;Todos (*.*)",
        )
        existentes = self._arquivos_atuais()
        for p in paths:
            if p not in existentes:
                self.lista_arquivos.addItem(p)
                existentes.add(p)

    def adicionar_pasta(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, "Selecionar pasta com arquivos INMET")
        if not pasta:
            return
        raiz = Path(pasta)
        exts = {".csv", ".txt", ".xlsx", ".xlsm", ".xls"}
        arquivos = raiz.rglob("*") if self.chk_subpastas.isChecked() else raiz.glob("*")
        existentes = self._arquivos_atuais()
        for arq in sorted(arquivos):
            if arq.is_file() and arq.suffix.lower() in exts:
                texto = str(arq)
                if texto not in existentes:
                    self.lista_arquivos.addItem(texto)
                    existentes.add(texto)

    def remover_selecionados(self) -> None:
        for item in self.lista_arquivos.selectedItems():
            self.lista_arquivos.takeItem(self.lista_arquivos.row(item))

    def iniciar_importacao(self) -> None:
        arquivos = [
            Path(self.lista_arquivos.item(i).text())
            for i in range(self.lista_arquivos.count())
        ]
        if not arquivos:
            self.txt_log.append("Adicione pelo menos um arquivo antes de importar.")
            return

        config = {
            "api_url": self.txt_api_url.text().strip(),
            "login": self.txt_login.text().strip(),
            "senha": self.txt_senha.text(),
            "api_key": self.txt_api_key.text().strip(),
            "uf_filtro": self.txt_uf.text().strip(),
            "tamanho_lote": self.spin_lote.value(),
        }

        self.barra.setValue(0)
        self.barra.setMaximum(len(arquivos))
        self.btn_importar.setEnabled(False)
        self.btn_parar.setEnabled(True)

        self.worker = ImportacaoLoteWorker(arquivos, config)
        self.worker.log_signal.connect(self.txt_log.append)
        self.worker.progresso_signal.connect(self._atualizar_barra)
        self.worker.finished_signal.connect(self._finalizado)
        self.worker.start()

    def _atualizar_barra(self, atual: int, total: int) -> None:
        self.barra.setMaximum(max(1, total))
        self.barra.setValue(atual)

    def parar_importacao(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancelar()

    def _finalizado(self, _resumo: str) -> None:
        self.btn_importar.setEnabled(True)
        self.btn_parar.setEnabled(False)
        self.worker = None


if __name__ == "__main__":
    app = QApplication(sys.argv)
    janela = JanelaImportadorLote()
    janela.show()
    sys.exit(app.exec())
