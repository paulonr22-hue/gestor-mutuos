import calendar
import hashlib
import hmac
import io
import os
import re
import time
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from database import (
    APP_VERSION,
    DIAS_LOGS_RETENCAO,
    MAX_LOGS_RETENCAO,
    AjusteSaldo,
    AppLog,
    ChavePix,
    Cliente,
    Contrato,
    Pagamento,
    ROTULOS_TIPO_PIX,
    SessionLocal,
    TIPOS_CHAVE_PIX,
    executar_com_retry,
    gerar_backup_json_gz_bytes,
    get_meta,
    init_db,
    is_postgres,
    normalizar_chave_pix,
    registrar_log,
    set_meta,
    testar_conexao,
    utcnow,
    validar_chave_pix,
)
from financeiro import (
    PERIODICIDADES,
    arredondar,
    avancar_data,
    calcular_evolucao_saldo,
    hoje_fortaleza,
    simular_alocacao_pagamento,
)

# ------------------------------------------------------------------------------
# Configuração inicial e CSS de alto contraste
# ------------------------------------------------------------------------------
st.set_page_config(
    page_title="Gestor de Contratos",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="auto",
)
st.markdown("""
<style>
/* Hide black square SVG icon on st.metric delta */
[data-testid="stMetricDeltaIcon-Up"],
[data-testid="stMetricDeltaIcon-Down"] { display: none !important; }
div[data-testid="stMetricDelta"] > svg { display: none !important; }

/* Custom BI KPI cards (zero truncation, teal/slate palette) */
.bi-section-title {
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #0F4C5C;
    margin: 14px 0 8px 0;
}
.bi-grid-4 {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
    margin-bottom: 10px;
}
.bi-grid-5 {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 10px;
    margin-bottom: 10px;
}
@media (max-width: 1100px) {
    .bi-grid-4, .bi-grid-5 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
    .bi-grid-4, .bi-grid-5 { grid-template-columns: 1fr; }
}
.bi-card {
    background: #FFFFFF;
    border: 1px solid #D8E2E6;
    border-top: 3px solid #0F4C5C;
    border-radius: 10px;
    padding: 13px 15px;
    box-shadow: 0 1px 2px rgba(15, 76, 92, 0.05);
}
.bi-card.accent-emerald { border-top-color: #15803D; }
.bi-card.accent-amber   { border-top-color: #B45309; }
.bi-card.accent-rose    { border-top-color: #B91C1C; }
.bi-card.accent-slate   { border-top-color: #475569; }
.bi-label {
    font-size: 0.75rem;
    font-weight: 600;
    color: #475569;
    margin-bottom: 4px;
    line-height: 1.25;
}
.bi-value {
    font-size: 1.38rem;
    font-weight: 700;
    color: #0F172A;
    line-height: 1.2;
    word-break: break-word;
    white-space: normal;
}
.bi-value.positive { color: #15803D; }
.bi-value.negative { color: #B91C1C; }
.bi-sub {
    font-size: 0.73rem;
    color: #64748B;
    margin-top: 5px;
    line-height: 1.3;
}
.bi-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    background: #F4F7F8;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 8px 12px;
    margin: 4px 0 14px 0;
    font-size: 0.80rem;
    color: #334155;
}
.bi-strip span strong { color: #0F4C5C; }
</style>
""", unsafe_allow_html=True)


st.markdown(
    """
<style>
.stApp {
    background-color: #F8FAFC !important;
    color: #0F172A !important;
}
h1, h2, h3, h4, h5, p, li, label,
[data-testid="stWidgetLabel"] p,
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li {
    color: #0F172A;
}
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] p,
small {
    color: #475569 !important;
}
section[data-testid="stSidebar"] {
    background-color: #F1F5F9 !important;
    border-right: 1px solid #CBD5E1 !important;
}
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] span {
    color: #0F172A !important;
}
div[data-testid="stRadio"] > div[role="radiogroup"] {
    background-color: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    padding: 6px 10px !important;
    gap: 8px !important;
    flex-wrap: wrap !important;
}
div[data-testid="stRadio"] label {
    background-color: #F8FAFC !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 8px !important;
    padding: 6px 12px !important;
    cursor: pointer !important;
}
div[data-testid="stRadio"] label:has(input:checked) {
    background-color: #E6FFFA !important;
    border-color: #0F766E !important;
    font-weight: 700 !important;
}
div[data-testid="stRadio"] label p {
    color: #0F172A !important;
    font-size: 0.92rem !important;
}
div[data-testid="stTabs"] button[role="tab"] {
    background-color: #F1F5F9 !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 8px 8px 0 0 !important;
    padding: 6px 12px !important;
    margin-right: 4px !important;
}
div[data-testid="stTabs"] button[role="tab"] p {
    color: #0F172A !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
    background-color: #E6FFFA !important;
    border-bottom: 2px solid #0F766E !important;
}
div[data-testid="stMetric"] {
    background-color: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    padding: 12px 14px !important;
}
div[data-testid="stMetricLabel"] p {
    color: #475569 !important;
    font-weight: 600 !important;
    font-size: 0.84rem !important;
}
div[data-testid="stMetricValue"] div {
    color: #0F172A !important;
    font-weight: 700 !important;
    font-size: 1.25rem !important;
}
div[data-testid="stMetricDelta"] div {
    font-size: 0.82rem !important;
    font-weight: 600 !important;
}
div[data-testid="stExpander"] {
    background-color: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    margin-bottom: 10px !important;
}
div[data-testid="stExpander"] details summary {
    background-color: #E2E8F0 !important;
    color: #0F172A !important;
    border-radius: 8px !important;
    padding: 10px 14px !important;
    font-weight: 600 !important;
}
div[data-testid="stExpander"] details[open] summary {
    border-bottom-left-radius: 0 !important;
    border-bottom-right-radius: 0 !important;
    border-bottom: 1px solid #CBD5E1 !important;
}
div[data-testid="stExpander"] details summary p,
div[data-testid="stExpander"] details summary span,
div[data-testid="stExpander"] details summary svg {
    color: #0F172A !important;
    fill: #0F172A !important;
}
div[data-testid="stExpanderDetails"] {
    background-color: #FFFFFF !important;
    padding: 12px !important;
}
div[data-testid="stForm"] {
    background-color: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    padding: 14px !important;
}
div[data-baseweb="input"],
div[data-baseweb="base-input"],
div[data-baseweb="select"] > div,
div[data-baseweb="textarea"],
div[data-testid="stDateInput"] > div > div,
div[data-testid="stDateInput"] input,
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stTextArea"] textarea {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    -webkit-text-fill-color: #0F172A !important;
    border-color: #CBD5E1 !important;
}
div[data-baseweb="select"] span,
div[data-baseweb="select"] svg {
    color: #0F172A !important;
    fill: #0F172A !important;
}
div[data-baseweb="tag"] {
    background-color: #E6FFFA !important;
    border: 1px solid #0F766E !important;
    color: #0F172A !important;
}
input::placeholder,
textarea::placeholder {
    color: #64748B !important;
    -webkit-text-fill-color: #64748B !important;
}
div[data-testid="stNumberInput"] button {
    background-color: #F1F5F9 !important;
    color: #0F172A !important;
    border-color: #CBD5E1 !important;
}
div[data-testid="stNumberInput"] button svg {
    fill: #0F172A !important;
}
div[data-baseweb="popover"],
div[data-baseweb="menu"],
ul[role="listbox"],
div[data-baseweb="calendar"],
div[data-baseweb="calendar"] * {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
}
li[role="option"] {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
}
li[role="option"]:hover,
li[role="option"][aria-selected="true"] {
    background-color: #E2E8F0 !important;
    color: #0F172A !important;
}
div[data-testid="stCodeBlock"],
div[data-testid="stCode"] {
    background-color: #F1F5F9 !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 8px !important;
}
div[data-testid="stCodeBlock"] pre,
div[data-testid="stCode"] pre,
div[data-testid="stCode"] code {
    background-color: #F1F5F9 !important;
    color: #0F172A !important;
    white-space: pre-wrap !important;
    word-break: break-word !important;
    overflow-x: hidden !important;
    font-family: "Segoe UI", Arial, sans-serif !important;
    font-size: 0.94rem !important;
    line-height: 1.5 !important;
}
div[data-testid="stCode"] button,
div[data-testid="stCodeBlock"] button {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    border: 1px solid #CBD5E1 !important;
    opacity: 1 !important;
}
div[data-testid="stCode"] button svg,
div[data-testid="stCodeBlock"] button svg {
    fill: #0F172A !important;
    stroke: #0F172A !important;
}
div[data-testid="stFormSubmitButton"] button,
div[data-testid="stButton"] button[kind="primary"] {
    background-color: #0F766E !important;
    color: #FFFFFF !important;
    border: none !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
}
div[data-testid="stFormSubmitButton"] button p,
div[data-testid="stButton"] button[kind="primary"] p,
div[data-testid="stFormSubmitButton"] button span,
div[data-testid="stButton"] button[kind="primary"] span {
    color: #FFFFFF !important;
}
div[data-testid="stFormSubmitButton"] button:hover,
div[data-testid="stButton"] button[kind="primary"]:hover {
    background-color: #0D9488 !important;
}
div[data-testid="stButton"] button[kind="secondary"],
div[data-testid="stDownloadButton"] button {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    border: 1px solid #94A3B8 !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
}
div[data-testid="stButton"] button[kind="secondary"]:hover,
div[data-testid="stDownloadButton"] button:hover {
    background-color: #F1F5F9 !important;
}
div[data-testid="stButton"] button[kind="secondary"] p,
div[data-testid="stDownloadButton"] button p {
    color: #0F172A !important;
}
div[data-testid="stLinkButton"] a {
    background-color: #16A34A !important;
    color: #FFFFFF !important;
    border: none !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    text-decoration: none !important;
}
div[data-testid="stLinkButton"] a:hover {
    background-color: #15803D !important;
}
div[data-testid="stLinkButton"] a p,
div[data-testid="stLinkButton"] a span {
    color: #FFFFFF !important;
}
div[data-testid="stAlert"] p,
div[data-testid="stAlert"] div {
    color: #0F172A !important;
}
div[data-testid="stCheckbox"] label p {
    color: #0F172A !important;
}
.info-strip {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    border-left: 4px solid #0F766E;
    border-radius: 6px;
    padding: 8px 12px;
    margin-bottom: 10px;
    color: #0F172A;
    font-size: 0.90rem;
}
.warn-strip {
    background-color: #FEF3C7;
    border: 1px solid #F59E0B;
    border-left: 4px solid #D97706;
    border-radius: 6px;
    padding: 8px 12px;
    margin-bottom: 10px;
    color: #0F172A;
    font-size: 0.90rem;
}
.alloc-preview {
    background-color: #ECFDF5;
    border: 1px solid #6EE7B7;
    border-left: 4px solid #0F766E;
    border-radius: 6px;
    padding: 7px 11px;
    margin: 6px 0 10px 0;
    color: #0F172A;
    font-size: 0.88rem;
}
</style>
""",
    unsafe_allow_html=True,
)


# ------------------------------------------------------------------------------
# Utilitários gerais
# ------------------------------------------------------------------------------
def _get_config(chave: str, default: str = "") -> str:
    try:
        if chave in st.secrets:
            val = str(st.secrets[chave]).strip()
            if val:
                return val
    except Exception:
        pass
    return os.getenv(chave, default).strip()


def _feature_flag(chave: str, default: bool = False) -> bool:
    raw = _get_config(chave, "true" if default else "false").lower()
    return raw in ("true", "1", "sim", "yes", "on")


def agora_fortaleza() -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Fortaleza"))
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3)))


def hoje_brasil() -> date:
    val = hoje_fortaleza()
    return val.date() if isinstance(val, datetime) else val


def fmt_dt_fortaleza(dt_val) -> str:
    if not dt_val:
        return "—"
    if isinstance(dt_val, str):
        try:
            dt_val = datetime.fromisoformat(dt_val.replace("Z", "+00:00"))
        except Exception:
            return dt_val
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        local = dt_val.astimezone(ZoneInfo("America/Fortaleza"))
    except Exception:
        local = dt_val.astimezone(timezone(timedelta(hours=-3)))
    return local.strftime("%d/%m/%Y às %Hh%M")


def norm_busca(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).strip().lower()


def somente_digitos(texto: str) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def fmt_taxa(valor) -> str:
    return f"{float(valor or 0):.2f}".replace(".", ",") + "%"


def fmt_endereco(cidade: str, rua: str) -> str:
    partes = [p.strip() for p in (rua, cidade) if p and p.strip()]
    return " — ".join(partes) if partes else "Sem endereço"


def primeiro_nome(nome: str) -> str:
    partes = (nome or "cliente").strip().split()
    return partes[0] if partes else "cliente"


def limpar_telefone_br(telefone: str) -> str:
    digitos = somente_digitos(telefone)
    if not digitos:
        return ""
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    return digitos


def gerar_link_whatsapp(telefone: str, mensagem: str, modo: str = "Celular (App)") -> str:
    tel = limpar_telefone_br(telefone)
    texto_url = quote(mensagem, safe="")
    if modo == "Desktop (Web)":
        return f"https://web.whatsapp.com/send?phone={tel}&text={texto_url}" if tel else ""
    return f"https://wa.me/{tel}?text={texto_url}" if tel else f"https://wa.me/?text={texto_url}"


def match_texto(termo_raw: str, campos: list[str]) -> bool:
    if not termo_raw:
        return True
    termo = norm_busca(termo_raw)
    termo_dig = somente_digitos(termo_raw)
    alvo = " ".join(norm_busca(c) for c in campos if c)
    if termo in alvo:
        return True
    if termo_dig and len(termo_dig) >= 3:
        alvo_dig = " ".join(somente_digitos(c) for c in campos if c)
        if termo_dig in alvo_dig:
            return True
    return False


def _req_token(chave_ss: str) -> str:
    """Token único de idempotência por formulário para bloquear cliques duplos."""
    if chave_ss not in st.session_state:
        st.session_state[chave_ss] = str(uuid.uuid4())
    return st.session_state[chave_ss]


def _rotacionar_req_token(chave_ss: str) -> None:
    st.session_state[chave_ss] = str(uuid.uuid4())


# ------------------------------------------------------------------------------
# Planilha enxuta de contingência (15 dias) — SOMENTE sob demanda
# ------------------------------------------------------------------------------
def gerar_planilha_15dias_xlsx(ativos: list[dict], hoje_ref: date) -> tuple[bytes, int]:
    """Gera planilha propositalmente enxuta para cobrança em 15 dias.

    Exatamente 1 aba e 7 colunas:
    Vencimento | Cliente | Telefone | ID Contrato | Valor a cobrar | Pago? | Obs
    Sem fórmulas, sem resumo, sem divisão capital/juros, sem contratos >15 dias.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    filtrados = [
        c
        for c in ativos
        if c["calc"]["situacao"] in ("vencido", "hoje")
        or 0 < (c["calc"]["data_cobranca"] - hoje_ref).days <= 15
    ]
    filtrados.sort(
        key=lambda c: (
            c["calc"]["data_cobranca"],
            norm_busca(c["cliente_nome"]),
            c["id"],
        )
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Cobranca_15d"

    headers = [
        "Vencimento",
        "Cliente",
        "Telefone",
        "ID Contrato",
        "Valor a cobrar",
        "Pago?",
        "Obs",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_idx, c in enumerate(filtrados, start=2):
        calc = c["calc"]
        dt_cell = ws.cell(row=row_idx, column=1, value=calc["data_cobranca"])
        dt_cell.number_format = "DD/MM/YYYY"
        dt_cell.alignment = Alignment(horizontal="center")

        ws.cell(row=row_idx, column=2, value=c["cliente_nome"])
        ws.cell(row=row_idx, column=3, value=c["cliente_telefone"] or "")

        id_cell = ws.cell(row=row_idx, column=4, value=f"#{c['id']}")
        id_cell.alignment = Alignment(horizontal="center")

        val_cell = ws.cell(row=row_idx, column=5, value=float(arredondar(calc["valor_cobranca"])))
        val_cell.number_format = "R$ #,##0.00"

        ws.cell(row=row_idx, column=6, value="")
        ws.cell(row=row_idx, column=7, value="")

    larguras = {1: 14, 2: 30, 3: 18, 4: 13, 5: 16, 6: 10, 7: 28}
    for col_idx, largura in larguras.items():
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = largura
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue(), len(filtrados)


# ------------------------------------------------------------------------------
# Modelos de mensagem WhatsApp (sem "mútuo" e sem número do contrato)
# ------------------------------------------------------------------------------
def gerar_mensagem_novo_contrato(
    nome_cliente: str,
    valor_inicial,
    taxa_percentual,
    periodicidade: str,
    data_inicio: date,
    primeiro_vencimento: date,
    juro_primeiro_periodo,
    descricao: str = "",
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    linha_ref = f"• Referência: {descricao.strip()}\n" if descricao and descricao.strip() else ""
    return (
        f"Olá, {p_nome}! Tudo bem? ✅\n\n"
        f"Seu contrato deu certo e já está registrado! Seguem as informações:\n\n"
        f"{linha_ref}"
        f"• Valor liberado: {fmt_brl(valor_inicial)}\n"
        f"• Data de início: {data_inicio.strftime('%d/%m/%Y')}\n"
        f"• Taxa de juros: {fmt_taxa(taxa_percentual)} ({periodicidade})\n"
        f"• 1º vencimento: {primeiro_vencimento.strftime('%d/%m/%Y')}\n"
        f"• Juro previsto no 1º período: {fmt_brl(juro_primeiro_periodo)}\n\n"
        f"Qualquer dúvida, estou à disposição!"
    )


def _formatar_bloco_pix(chave_pix: dict | None) -> str:
    if not chave_pix:
        return ""
    rotulo = ROTULOS_TIPO_PIX.get(chave_pix["tipo"], chave_pix["tipo"])
    linhas = [
        "Dados para pagamento via Pix:",
        f"• Chave ({rotulo}): {chave_pix['chave']}",
        f"• Favorecido: {chave_pix['titular']}",
    ]
    if chave_pix.get("banco"):
        linhas.append(f"• Banco: {chave_pix['banco']}")
    return "\n".join(linhas)


def _resolver_chave_pix_contrato(contrato: dict, chaves_ativas: list[dict]) -> dict | None:
    cid_pix = contrato.get("chave_pix_id")
    if cid_pix:
        for k in chaves_ativas:
            if k["id"] == cid_pix:
                return k
    for k in chaves_ativas:
        if k["padrao"]:
            return k
    return chaves_ativas[0] if chaves_ativas else None


def _limpar_cache_pix_ui() -> None:
    for k_ss in list(st.session_state.keys()):
        if k_ss.startswith("pix_cob_") or k_ss.startswith("pix_ext_"):
            st.session_state.pop(k_ss, None)


def gerar_mensagem_cobranca(
    nome_cliente: str,
    situacao: str,
    data_cobranca: date,
    valor_cobranca,
    saldo_devedor,
    modelo: str = "Automática (padrão)",
    dias_atraso: int = 0,
    periodos_atraso: int = 0,
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    dt_txt = data_cobranca.strftime("%d/%m/%Y")
    juro_txt = fmt_brl(valor_cobranca)
    saldo_txt = fmt_brl(saldo_devedor)
    bloco_pix = _formatar_bloco_pix(chave_pix)
    nota_per = f" ({periodos_atraso} períodos acumulados desde {dt_txt})" if periodos_atraso > 1 else ""

    if modelo == "Pré-vencimento amigável":
        msg = (
            f"Olá, {p_nome}! Tudo bem?\n"
            f"Só passando com antecedência para lembrar que no dia {dt_txt} vence o juro "
            f"no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
        if bloco_pix:
            return f"{msg}\n\n{bloco_pix}\n\nQualquer dúvida, me avise!"
        return f"{msg}\nQualquer dúvida, me avise!"

    if modelo == "Atraso / renegociação":
        atraso_txt = f" ({dias_atraso} dia(s) de atraso)" if dias_atraso > 0 else ""
        msg = (
            f"Olá, {p_nome}. Tudo bem?\n"
            f"Consta em aberto o valor de {juro_txt}{nota_per} referente ao vencimento de {dt_txt}{atraso_txt} "
            f"(saldo atualizado: {saldo_txt})."
        )
        if bloco_pix:
            return (
                f"{msg}\n\n{bloco_pix}\n\n"
                f"Consegue me confirmar uma data para acerto ou conversarmos sobre a melhor forma de resolver?"
            )
        return (
            f"{msg}\n"
            f"Consegue me confirmar uma data para acerto ou conversarmos sobre a melhor forma de resolver?"
        )

    if situacao == "vencido":
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o juro{nota_per} com vencimento "
            f"em {dt_txt} está em aberto, no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
    elif situacao == "hoje":
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que hoje ({dt_txt}) "
            f"vence o juro no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
    else:
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o próximo juro vence "
            f"em {dt_txt}, no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )

    if bloco_pix:
        return f"{msg}\n\n{bloco_pix}\n\nQualquer dúvida, estou à disposição!"
    return f"{msg} Qualquer dúvida, estou à disposição!"


def gerar_mensagem_comprovante(
    nome_cliente: str,
    valor_pago,
    data_pagamento: date,
    saldo_atualizado,
    proximo_vencimento: date,
    juro_proximo,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    dt_txt = data_pagamento.strftime("%d/%m/%Y")
    if float(saldo_atualizado) <= 0.005:
        return (
            f"Olá, {p_nome}! Tudo bem? ✅\n\n"
            f"Confirmando o recebimento de {fmt_brl(valor_pago)} em {dt_txt}. "
            f"Seu contrato está totalmente quitado. Muito obrigado!"
        )
    return (
        f"Olá, {p_nome}! Tudo bem? ✅\n\n"
        f"Confirmando o recebimento de {fmt_brl(valor_pago)} em {dt_txt}.\n"
        f"• Saldo atualizado: {fmt_brl(saldo_atualizado)}\n"
        f"• Próximo vencimento: {proximo_vencimento.strftime('%d/%m/%Y')} ({fmt_brl(juro_proximo)})\n\n"
        f"Qualquer dúvida, estou à disposição!"
    )


def gerar_mensagem_extrato(
    nome_cliente: str,
    data_ref: date,
    contrato: dict,
    calc: dict,
    incluir_ultimos: bool = False,
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    ref_linha = f"• Referência: {contrato['descricao']}\n" if contrato["descricao"] else ""
    linhas = (
        f"Olá, {p_nome}! Tudo bem?\n"
        f"Segue o resumo atualizado do seu contrato em {data_ref.strftime('%d/%m/%Y')}:\n\n"
        f"{ref_linha}"
        f"• Valor inicial: {fmt_brl(contrato['valor_inicial'])}\n"
        f"• Data de início: {contrato['data_inicio'].strftime('%d/%m/%Y')}\n"
        f"• Taxa: {fmt_taxa(contrato['taxa_juros'])} ({contrato['periodicidade']})\n"
        f"• Total pago até hoje: {fmt_brl(calc['total_pago'])}\n"
        f"• Saldo atualizado: {fmt_brl(calc['saldo_devedor'])}\n"
    )
    if calc["situacao"] == "quitado":
        linhas += "• Situação: Quitado ✅\n"
    else:
        linhas += (
            f"• Próximo vencimento: {calc['data_cobranca'].strftime('%d/%m/%Y')} "
            f"({fmt_brl(calc['valor_cobranca'])})\n"
        )
    if incluir_ultimos and calc["extrato"]:
        linhas += "\nÚltimas movimentações:\n"
        for e in calc["extrato"][-5:]:
            linhas += f"  - {e['data'].strftime('%d/%m/%Y')} | {e['evento']}: {fmt_brl(e['valor'])} (saldo {fmt_brl(e['saldo_apos'])})\n"
    bloco_pix = _formatar_bloco_pix(chave_pix) if calc["situacao"] != "quitado" else ""
    if bloco_pix:
        linhas += f"\n{bloco_pix}\n"
    return linhas + "\nQualquer dúvida, estou à disposição!"


def gerar_mensagem_consolidada_cliente(
    nome_cliente: str,
    data_ref: date,
    contratos_abertos: list[dict],
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in contratos_abertos), Decimal("0.00"))
    cobranca_total = sum((c["calc"]["valor_cobranca"] for c in contratos_abertos), Decimal("0.00"))
    linhas = (
        f"Olá, {p_nome}! Tudo bem?\n"
        f"Segue a posição atualizada dos seus contratos em {data_ref.strftime('%d/%m/%Y')}:\n\n"
    )
    for c in contratos_abertos:
        calc = c["calc"]
        rotulo = c["descricao"] if c["descricao"] else f"Início em {c['data_inicio'].strftime('%d/%m/%Y')}"
        status = "Vencido" if calc["situacao"] == "vencido" else ("Vence hoje" if calc["situacao"] == "hoje" else "Em aberto")
        linhas += (
            f"• {rotulo} ({status})\n"
            f"  Vencimento: {calc['data_cobranca'].strftime('%d/%m/%Y')} — Juro: {fmt_brl(calc['valor_cobranca'])} | Saldo: {fmt_brl(calc['saldo_devedor'])}\n"
        )
    linhas += (
        f"\n• Total em juros/vencimentos listados: {fmt_brl(cobranca_total)}\n"
        f"• Saldo total atualizado: {fmt_brl(saldo_total)}\n"
    )
    bloco_pix = _formatar_bloco_pix(chave_pix)
    if bloco_pix:
        linhas += f"\n{bloco_pix}\n"
    return linhas + "\nQualquer dúvida, estou à disposição!"


# ------------------------------------------------------------------------------
# Autenticação com token HMAC (30 dias)
# ------------------------------------------------------------------------------
_APP_USER = _get_config("APP_USER")
_APP_PASSWORD = _get_config("APP_PASSWORD")
_HMAC_SECRET = (_get_config("APP_SECRET") or f"{_APP_USER}:{_APP_PASSWORD}:gestor-hmac").encode("utf-8")
_TOKEN_TTL_SEG = 30 * 24 * 3600
ENABLE_PLANILHA_15D = _feature_flag("ENABLE_PLANILHA_15D", default=True)


def _gerar_token(usuario: str) -> str:
    exp = int(time.time()) + _TOKEN_TTL_SEG
    payload = f"{usuario}|{exp}"
    sig = hmac.new(_HMAC_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _validar_token(token: str, usuario_esperado: str) -> bool:
    if not token or "." not in token or not usuario_esperado:
        return False
    try:
        exp_str, sig_recebida = token.split(".", 1)
        exp = int(exp_str)
        if exp < int(time.time()):
            return False
        payload = f"{usuario_esperado}|{exp}"
        sig_correta = hmac.new(_HMAC_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig_recebida, sig_correta)
    except Exception:
        return False


def _verificar_login() -> bool:
    if not _APP_USER or not _APP_PASSWORD:
        st.error(
            "Configure `APP_USER` e `APP_PASSWORD` nas **variáveis de ambiente do Render** "
            "(ou em `.streamlit/secrets.toml` localmente) para liberar o acesso."
        )
        return False

    if st.session_state.get("autenticado"):
        return True

    token_url = st.query_params.get("s", "")
    if isinstance(token_url, list):
        token_url = token_url[0] if token_url else ""
    if token_url and _validar_token(token_url, _APP_USER):
        st.session_state["autenticado"] = True
        return True

    _, col_centro, _ = st.columns([1, 1.3, 1])
    with col_centro:
        st.markdown("## 💼 Gestor de Contratos")
        st.caption(f"Acesso restrito — versão {APP_VERSION}")
        with st.form("form_login"):
            usr = st.text_input("Usuário", autocomplete="username")
            pwd = st.text_input("Senha", type="password", autocomplete="current-password")
            manter = st.checkbox("Manter conectado neste aparelho (30 dias)", value=True)
            entrar = st.form_submit_button("Entrar", use_container_width=True)

        if entrar:
            ok_user = hmac.compare_digest(usr.strip(), _APP_USER)
            ok_pwd = hmac.compare_digest(pwd, _APP_PASSWORD)
            if ok_user and ok_pwd:
                st.session_state["autenticado"] = True
                if manter:
                    st.query_params["s"] = _gerar_token(_APP_USER)
                st.rerun()
            else:
                st.error("Usuário ou senha incorretos.")
    return False


# ------------------------------------------------------------------------------
# Banco de dados e carregamento em lote (somente registros ativos)
# ------------------------------------------------------------------------------
@st.cache_resource
def _garantir_tabelas() -> bool:
    init_db()
    return True


def _carregar_carteira(
    data_ref: date,
) -> tuple[list[dict], list[dict], list[dict], list[dict], list[dict]]:
    def _query():
        with SessionLocal() as db:
            clientes_orm = (
                db.query(Cliente)
                .filter(Cliente.ativo.is_(True))
                .order_by(Cliente.nome.asc())
                .all()
            )
            chaves_orm = (
                db.query(ChavePix)
                .order_by(ChavePix.padrao.desc(), ChavePix.ativa.desc(), ChavePix.apelido.asc())
                .all()
            )
            contratos_orm = (
                db.query(Contrato)
                .filter(Contrato.ativo.is_(True))
                .options(
                    joinedload(Contrato.cliente),
                    selectinload(Contrato.pagamentos),
                    selectinload(Contrato.ajustes),
                )
                .order_by(Contrato.id.desc())
                .all()
            )

            clientes = [
                {
                    "id": cli.id,
                    "nome": cli.nome,
                    "cpf_cnpj": cli.cpf_cnpj or "",
                    "telefone": cli.telefone or "",
                    "email": cli.email or "",
                    "cidade": cli.cidade or "",
                    "rua": cli.rua or "",
                }
                for cli in clientes_orm
            ]

            chaves_pix = [
                {
                    "id": k.id,
                    "apelido": k.apelido,
                    "tipo": k.tipo,
                    "chave": k.chave,
                    "titular": k.titular,
                    "banco": k.banco or "",
                    "padrao": bool(k.padrao),
                    "ativa": bool(k.ativa),
                }
                for k in chaves_orm
            ]

            contratos = []
            todos_pagamentos = []
            todos_ajustes = []

            for c in contratos_orm:
                if not c.cliente or not c.cliente.ativo:
                    continue
                pags = sorted(
                    [
                        {
                            "id": p.id,
                            "contrato_id": c.id,
                            "cliente_nome": c.cliente.nome,
                            "data": p.data_pagamento,
                            "valor": arredondar(p.valor),
                            "observacao": p.observacao or "",
                        }
                        for p in c.pagamentos
                        if p.ativo
                    ],
                    key=lambda x: (x["data"], x["id"]),
                )
                ajs = sorted(
                    [
                        {
                            "id": a.id,
                            "contrato_id": c.id,
                            "data": a.data_ajuste,
                            "tipo": a.tipo,
                            "valor": arredondar(a.valor),
                            "motivo": a.motivo or "",
                        }
                        for a in c.ajustes
                        if a.ativo
                    ],
                    key=lambda x: (x["data"], x["id"]),
                )
                calc = calcular_evolucao_saldo(
                    valor_inicial=c.valor_inicial,
                    taxa_percentual=c.taxa_juros,
                    data_inicio=c.data_inicio,
                    periodicidade=c.periodicidade,
                    pagamentos=pags,
                    data_referencia=data_ref,
                    ajustes=ajs,
                )
                mapa_aloc = {a["id"]: a for a in calc["pagamentos_alocados"] if a.get("id") is not None}
                for p in pags:
                    al = mapa_aloc.get(p["id"])
                    p["juros_pago"] = al["juros_pago"] if al else Decimal("0.00")
                    p["capital_pago"] = al["capital_pago"] if al else Decimal("0.00")
                    p["excedente_pago"] = al["excedente_pago"] if al else Decimal("0.00")

                contratos.append(
                    {
                        "id": c.id,
                        "cliente_id": c.cliente_id,
                        "chave_pix_id": c.chave_pix_id,
                        "cliente_nome": c.cliente.nome,
                        "cliente_cpf_cnpj": c.cliente.cpf_cnpj or "",
                        "cliente_telefone": c.cliente.telefone or "",
                        "cliente_email": c.cliente.email or "",
                        "cliente_cidade": c.cliente.cidade or "",
                        "cliente_rua": c.cliente.rua or "",
                        "descricao": c.descricao or "",
                        "data_inicio": c.data_inicio,
                        "valor_inicial": arredondar(c.valor_inicial),
                        "taxa_juros": Decimal(str(c.taxa_juros)),
                        "periodicidade": c.periodicidade,
                        "pagamentos": pags,
                        "ajustes": ajs,
                        "calc": calc,
                    }
                )
                todos_pagamentos.extend(pags)
                todos_ajustes.extend(ajs)

            return clientes, contratos, todos_pagamentos, todos_ajustes, chaves_pix

    return executar_com_retry(_query, tentativas=3, espera_base=1.5)


# ------------------------------------------------------------------------------
# Helpers de backup e contingência na UI (sob demanda)
# ------------------------------------------------------------------------------
def _marcar_backup_baixado(iso_utc: str, resumo_txt: str) -> None:
    try:
        set_meta("ultimo_backup_em", iso_utc)
        registrar_log("INFO", "backup_geral_baixado", resumo_txt, podar=True)
    except Exception:
        pass


def _render_painel_backup(chave_ctx: str, ativos: list[dict], hoje_fort: date) -> None:
    ultimo_iso = get_meta("ultimo_backup_em")
    backup_hoje = False
    if ultimo_iso:
        try:
            dt_ult = datetime.fromisoformat(ultimo_iso.replace("Z", "+00:00"))
            if dt_ult.tzinfo is None:
                dt_ult = dt_ult.replace(tzinfo=timezone.utc)
            try:
                from zoneinfo import ZoneInfo

                dt_ult_fort = dt_ult.astimezone(ZoneInfo("America/Fortaleza"))
            except Exception:
                dt_ult_fort = dt_ult.astimezone(timezone(timedelta(hours=-3)))
            backup_hoje = dt_ult_fort.date() == hoje_fort
        except Exception:
            pass

    if backup_hoje:
        st.markdown(
            f"<div class='info-strip'>✅ Último backup geral (<code>.json.gz</code>): "
            f"<b>{fmt_dt_fortaleza(ultimo_iso)}</b>. Guarde sempre em pasta privada (Drive/iCloud).</div>",
            unsafe_allow_html=True,
        )
    else:
        txt_ult = fmt_dt_fortaleza(ultimo_iso) if ultimo_iso else "ainda não realizado"
        st.markdown(
            f"<div class='warn-strip'>⚠️ <b>Backup geral de hoje ainda não baixado</b> "
            f"(último: {txt_ult}). Gere e salve em pasta privada no Drive/iCloud.</div>",
            unsafe_allow_html=True,
        )

    cols_b = st.columns(2 if ENABLE_PLANILHA_15D else 1)
    with cols_b[0]:
        if st.button(
            "📦 Preparar backup geral (.json.gz)",
            key=f"prep_bkp_{chave_ctx}",
            use_container_width=True,
        ):
            with st.spinner("Gerando snapshot consistente do banco..."):
                gz_bytes, info = gerar_backup_json_gz_bytes(APP_VERSION)
                st.session_state["bkp_json_gz_data"] = gz_bytes
                st.session_state["bkp_json_gz_info"] = info
                registrar_log(
                    "INFO",
                    "backup_geral_gerado",
                    f"{info['arquivo']} | {info['tamanho_bytes']}B | sha={info['sha256'][:12]}",
                    podar=True,
                )

        if st.session_state.get("bkp_json_gz_data"):
            info = st.session_state["bkp_json_gz_info"]
            if st.download_button(
                f"⬇️ Baixar {info['arquivo']} ({max(1, info['tamanho_bytes'] // 1024)} KB)",
                data=st.session_state["bkp_json_gz_data"],
                file_name=info["arquivo"],
                mime="application/gzip",
                key=f"dl_bkp_{chave_ctx}",
                use_container_width=True,
            ):
                _marcar_backup_baixado(
                    info["gerado_em_fort"].astimezone(timezone.utc).isoformat(),
                    f"{info['arquivo']} | saldos={info['soma_saldos_ativos']}",
                )
            st.caption(
                f"SHA-256: `{info['sha256'][:16]}...` · Saldos ativos: **{fmt_brl(info['soma_saldos_ativos'])}**"
            )

    if ENABLE_PLANILHA_15D:
        with cols_b[1]:
            if st.button(
                "📄 Preparar planilha 15 dias (.xlsx)",
                key=f"prep_15d_{chave_ctx}",
                use_container_width=True,
            ):
                with st.spinner("Montando lista de cobrança (15 dias)..."):
                    xlsx_bytes, qtd_rows = gerar_planilha_15dias_xlsx(ativos, hoje_fort)
                    nome_xlsx = f"cobranca_15dias_{hoje_fort.strftime('%Y-%m-%d')}.xlsx"
                    st.session_state["plan_15d_data"] = xlsx_bytes
                    st.session_state["plan_15d_meta"] = {"nome": nome_xlsx, "qtd": qtd_rows}
                    registrar_log("INFO", "planilha_15d_gerada", f"{nome_xlsx} | {qtd_rows} linha(s)")

            if st.session_state.get("plan_15d_data"):
                meta_x = st.session_state["plan_15d_meta"]
                st.download_button(
                    f"⬇️ Baixar {meta_x['nome']} ({meta_x['qtd']} item(ns))",
                    data=st.session_state["plan_15d_data"],
                    file_name=meta_x["nome"],
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"dl_15d_{chave_ctx}",
                    use_container_width=True,
                )


def _render_preview_alocacao(valor_pago: float, principal_aberto, juros_aberto) -> None:
    pv = simular_alocacao_pagamento(valor_pago, principal_aberto, juros_aberto)
    extra_exc = (
        f" · Excedente: <b>{fmt_brl(pv['excedente_pago'])}</b>"
        if pv["excedente_pago"] > Decimal("0.00")
        else ""
    )
    st.markdown(
        f"<div class='alloc-preview'><b>Regra Juros primeiro:</b> "
        f"Abate <b>{fmt_brl(pv['juros_pago'])}</b> de juros + "
        f"<b>{fmt_brl(pv['capital_pago'])}</b> de capital{extra_exc} "
        f"→ Saldo restante: <b>{fmt_brl(pv['saldo_restante'])}</b></div>",
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------------------
# Callbacks de navegação e preenchimento rápido
# ------------------------------------------------------------------------------
def _set_prefill_baixa(cid: int, prefixo: str, valor: float, obs: str) -> None:
    st.session_state[f"val_{prefixo}_{cid}"] = max(0.01, round(float(valor), 2))
    st.session_state[f"obs_{prefixo}_{cid}"] = obs


def _ir_para_contratos_cliente(cliente_id: int, contrato_id: int | None = None) -> None:
    st.session_state["filtro_cliente_contrato"] = cliente_id
    st.session_state["filtro_status_ir"] = "Todos"
    st.session_state["busca_con_ir"] = str(contrato_id) if contrato_id else ""
    st.session_state["ir_para_aba"] = "Contratos & Extratos"


def _ir_para_clientes_busca(nome_cliente: str) -> None:
    st.session_state["busca_cli_ir"] = nome_cliente
    st.session_state["ir_para_aba"] = "Clientes"


def _ir_para_novo_contrato(cliente_id: int, taxa: float | None = None, periodicidade: str | None = None) -> None:
    st.session_state["preselecao_cliente_novo"] = cliente_id
    if taxa is not None:
        st.session_state["preselecao_taxa_nova"] = float(taxa)
    if periodicidade is not None:
        st.session_state["preselecao_per_nova"] = periodicidade
    st.session_state["novo_con_ver"] = st.session_state.get("novo_con_ver", 0) + 1
    st.session_state["ir_para_aba"] = "Novo Contrato"


def _limpar_filtros_cob() -> None:
    st.session_state["busca_cob"] = ""
    st.session_state["filtro_cob"] = "Prioridade (vencidos, hoje e próx. 7d)"
    st.session_state["filtro_cid_cob"] = "Todas"
    st.session_state["filtro_per_cob"] = "Todas"
    st.session_state["ordem_cob"] = "Mais urgentes (vencimento)"


def _limpar_filtros_bx() -> None:
    st.session_state["busca_bx"] = ""
    st.session_state["filtro_bx"] = "Próx. 7 dias (incl. vencidos)"
    st.session_state["filtro_cid_bx"] = "Todas"
    st.session_state["filtro_per_bx"] = "Todas"
    st.session_state["filtro_atraso_bx"] = "Todos"
    st.session_state["ordem_bx"] = "Mais urgentes (vencimento)"
    st.session_state["bx_usar_venc"] = False
    st.session_state["bx_venc_de_inp"] = None
    st.session_state["bx_venc_ate_inp"] = None
    st.session_state["bx_val_min_inp"] = 0.0


def _limpar_filtros_con() -> None:
    st.session_state["sel_cli_contrato"] = 0
    st.session_state["sel_status_con"] = "Todos"
    st.session_state["filtro_cid_con"] = "Todas"
    st.session_state["filtro_per_con"] = "Todas"
    st.session_state["busca_con"] = ""
    st.session_state["ordem_con"] = "Mais recentes (#ID)"


def _limpar_filtros_cli() -> None:
    st.session_state["busca_cli"] = ""
    st.session_state["filtro_cid_cli"] = "Todas"
    st.session_state["filtro_sit_cli"] = "Todos"
    st.session_state["ordem_cli"] = "Nome (A–Z)"


def _badge_situacao(calc: dict) -> str:
    sit = calc["situacao"]
    if sit == "quitado":
        return "⚪ Quitado"
    if sit == "vencido":
        per = calc.get("periodos_em_atraso", 1)
        suf = f" · {per}p" if per > 1 else ""
        return f"🔴 Vencido ({calc['dias_atraso']}d{suf})"
    if sit == "hoje":
        return "🟠 Vence hoje"
    if sit == "futuro":
        return "🔵 Futuro"
    return "🟢 Em dia"


def _render_banner_comprovante(modo_whatsapp: str) -> None:
    comp = st.session_state.get("ultimo_comprovante_zap")
    if not comp:
        return
    st.success("Pagamento registrado! Comprovante pronto para envio:")
    st.code(comp["mensagem"], language=None)
    link_comp = gerar_link_whatsapp(comp["telefone"], comp["mensagem"], modo_whatsapp)
    cc1, cc2 = st.columns([2, 1])
    with cc1:
        if link_comp:
            st.link_button("📲 Enviar comprovante no WhatsApp", link_comp, use_container_width=True)
        else:
            st.info("Cliente sem telefone cadastrado — copie a mensagem acima.")
    with cc2:
        if st.button("Fechar comprovante", key="fechar_comp_global", use_container_width=True):
            st.session_state.pop("ultimo_comprovante_zap", None)
            st.rerun()
    st.divider()


def _registrar_pagamento_e_gerar_comprovante(
    c: dict,
    dt_pag: date,
    val_pag: float,
    obs_pag: str,
    data_ref: date,
    idempotency_key: str,
) -> bool:
    valor_dec = arredondar(val_pag)
    obs_final = obs_pag.strip() or "Pagamento recebido"

    def _insert():
        with SessionLocal() as db:
            db.add(
                Pagamento(
                    contrato_id=c["id"],
                    data_pagamento=dt_pag,
                    valor=valor_dec,
                    observacao=obs_final,
                    ativo=True,
                    idempotency_key=idempotency_key,
                    criado_em=utcnow(),
                )
            )
            registrar_log(
                "INFO",
                "pagamento_registrado",
                f"{fmt_brl(valor_dec)} | {dt_pag.isoformat()} | {obs_final}",
                contrato_id=c["id"],
                db=db,
            )
            db.commit()

    try:
        executar_com_retry(_insert, tentativas=2, espera_base=1.0)
    except IntegrityError:
        registrar_log(
            "INFO",
            "pagamento_duplicado_bloqueado",
            f"key={idempotency_key[:12]}",
            contrato_id=c["id"],
        )
        st.info("Esse pagamento já havia sido registrado (clique duplo bloqueado).")
        return False

    novos_pags = c["pagamentos"] + [{"data": dt_pag, "valor": valor_dec, "obs": obs_final}]
    novo_calc = calcular_evolucao_saldo(
        valor_inicial=c["valor_inicial"],
        taxa_percentual=c["taxa_juros"],
        data_inicio=c["data_inicio"],
        periodicidade=c["periodicidade"],
        pagamentos=novos_pags,
        data_referencia=max(data_ref, dt_pag),
        ajustes=c["ajustes"],
    )
    msg_comp = gerar_mensagem_comprovante(
        nome_cliente=c["cliente_nome"],
        valor_pago=valor_dec,
        data_pagamento=dt_pag,
        saldo_atualizado=novo_calc["saldo_devedor"],
        proximo_vencimento=novo_calc["data_cobranca"],
        juro_proximo=novo_calc["valor_cobranca"],
    )
    st.session_state["ultimo_comprovante_zap"] = {
        "telefone": c["cliente_telefone"],
        "mensagem": msg_comp,
    }
    return True


def _opcoes_cidades(clientes: list[dict]) -> list[str]:
    cidades = sorted({cli["cidade"].strip() for cli in clientes if cli["cidade"].strip()}, key=norm_busca)
    tem_sem = any(not cli["cidade"].strip() for cli in clientes)
    opcoes = ["Todas"] + cidades
    if tem_sem:
        opcoes.append("Sem cidade")
    return opcoes


def _match_cidade(cidade_cli: str, filtro_cidade: str) -> bool:
    if filtro_cidade == "Todas":
        return True
    if filtro_cidade == "Sem cidade":
        return not (cidade_cli or "").strip()
    return (cidade_cli or "").strip() == filtro_cidade


# ------------------------------------------------------------------------------
# Execução principal
# ------------------------------------------------------------------------------
if not _verificar_login():
    st.stop()

try:
    _garantir_tabelas()
except Exception as exc_init:
    registrar_log("ERROR", "init_db_falhou", str(exc_init)[:300])
    st.error("Banco de dados ainda está acordando ou indisponível. Aguarde alguns segundos e recarregue a página.")
    st.stop()

hoje = hoje_brasil()

ABAS = [
    "Cobranças",
    "Baixas",
    "Contratos & Extratos",
    "Clientes",
    "Novo Contrato",
    "Chaves Pix",
    "BI",
    "Sistema",
]

if "ir_para_aba" in st.session_state:
    destino = st.session_state.pop("ir_para_aba")
    if destino in ABAS:
        st.session_state["aba_ativa"] = destino

if "aba_ativa" not in st.session_state or st.session_state["aba_ativa"] not in ABAS:
    st.session_state["aba_ativa"] = ABAS[0]

with st.sidebar:
    st.markdown("### 💼 Gestor de Contratos")
    data_ref = st.date_input("Data de referência", value=hoje, format="DD/MM/YYYY")
    modo_whatsapp = st.radio(
        "Abrir WhatsApp em:",
        options=["Celular (App)", "Desktop (Web)"],
        index=0,
    )
    st.caption(
        f"Versão: **{APP_VERSION}**  \n"
        + ("Banco ativo: **Nuvem (PostgreSQL)**" if is_postgres() else "Banco ativo: **Local (SQLite)**")
    )
    if st.button("🔄 Sincronizar dados", use_container_width=True):
        st.rerun()
    st.divider()
    if st.button("Sair", use_container_width=True):
        st.query_params.pop("s", None)
        st.session_state["autenticado"] = False
        st.rerun()

try:
    clientes, contratos, todos_pagamentos, todos_ajustes, chaves_pix = _carregar_carteira(data_ref)
except Exception as exc_load:
    registrar_log("ERROR", "carregar_carteira_falhou", str(exc_load)[:300])
    st.error("Não foi possível carregar os dados agora (o banco pode estar acordando). Tente clicar em Sincronizar dados.")
    st.stop()

chaves_ativas = [k for k in chaves_pix if k["ativa"]]
chave_pix_padrao = next(
    (k for k in chaves_ativas if k["padrao"]),
    chaves_ativas[0] if chaves_ativas else None,
)
ativos = [c for c in contratos if c["calc"]["situacao"] != "quitado"]
opcoes_cid = _opcoes_cidades(clientes)

st.title("Gestor de Contratos")
aba = st.radio(
    "Navegação",
    options=ABAS,
    horizontal=True,
    label_visibility="collapsed",
    key="aba_ativa",
)

# ------------------------------------------------------------------------------
# ABA 1: COBRANÇAS & FILA DO DIA
# ------------------------------------------------------------------------------
if aba == "Cobranças":
    _render_banner_comprovante(modo_whatsapp)

    vencidos = [c for c in ativos if c["calc"]["situacao"] == "vencido"]
    vence_hoje = [c for c in ativos if c["calc"]["situacao"] == "hoje"]
    prox_7 = [
        c
        for c in ativos
        if c["calc"]["situacao"] in ("em_dia", "futuro")
        and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 7
    ]
    prox_30 = [
        c
        for c in ativos
        if c["calc"]["situacao"] in ("em_dia", "futuro")
        and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 30
    ]
    maior_atraso = max((c["calc"]["dias_atraso"] for c in vencidos), default=0)
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in ativos), Decimal("0.00"))
    capital_total = sum((c["calc"]["principal_aberto"] for c in ativos), Decimal("0.00"))
    juros_abertos_total = sum((c["calc"]["juros_aberto"] for c in ativos), Decimal("0.00"))

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(
        "Vencidos",
        fmt_brl(sum(c["calc"]["valor_cobranca"] for c in vencidos)),
        f"{len(vencidos)} contrato(s) · máx {maior_atraso}d" if vencidos else "0 em atraso",
        delta_color="inverse" if vencidos else "off",
    )
    k2.metric(
        "Vence hoje",
        fmt_brl(sum(c["calc"]["valor_cobranca"] for c in vence_hoje)),
        f"{len(vence_hoje)} contrato(s)",
        delta_color="off",
    )
    k3.metric(
        "Próx. 7 dias",
        fmt_brl(sum(c["calc"]["valor_cobranca"] for c in prox_7)),
        f"{len(prox_7)} contrato(s)",
        delta_color="off",
    )
    k4.metric(
        "Próx. 30 dias",
        fmt_brl(sum(c["calc"]["valor_cobranca"] for c in prox_30)),
        f"{len(prox_30)} contrato(s)",
        delta_color="off",
    )
    k5.metric("Saldo em aberto", fmt_brl(saldo_total), f"{len(ativos)} ativo(s)", delta_color="off")

    if st.session_state.get("filtro_cid_cob") not in opcoes_cid:
        st.session_state["filtro_cid_cob"] = "Todas"

    fc1, fc2, fc3 = st.columns([2.2, 1.8, 1.2])
    with fc1:
        busca_cob = st.text_input(
            "Pesquisar na fila",
            placeholder="Nome, CPF/CNPJ, telefone, cidade, rua, referência ou #ID...",
            key="busca_cob",
        ).strip()
    with fc2:
        filtro_cob = st.selectbox(
            "Situação / Prazo",
            [
                "Prioridade (vencidos, hoje e próx. 7d)",
                "Somente vencidos",
                "Atraso > 30 dias",
                "Vence hoje",
                "Próx. 3 dias",
                "Próx. 7 dias",
                "Próx. 15 dias",
                "Próx. 30 dias",
                "Todos em aberto",
            ],
            key="filtro_cob",
        )
    with fc3:
        filtro_cid_cob = st.selectbox("Cidade", opcoes_cid, key="filtro_cid_cob")

    fc4, fc5, fc6, fc7 = st.columns([1.2, 1.6, 1.3, 0.9])
    with fc4:
        filtro_per_cob = st.selectbox("Periodicidade", ["Todas"] + PERIODICIDADES, key="filtro_per_cob")
    with fc5:
        ordem_cob = st.selectbox(
            "Ordenar por",
            [
                "Mais urgentes (vencimento)",
                "Maior valor a cobrar",
                "Maior saldo devedor",
                "Rota (Cidade / Rua)",
                "Nome do cliente (A–Z)",
            ],
            key="ordem_cob",
        )
    with fc6:
        visao_cob = st.radio("Visualização", ["Cards", "Agenda (tabela)"], horizontal=True, key="visao_cob")
    with fc7:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        st.button("Limpar", key="limpar_cob", on_click=_limpar_filtros_cob, use_container_width=True)

    lista_cob = ativos
    if filtro_cob == "Prioridade (vencidos, hoje e próx. 7d)":
        lista_cob = [
            c
            for c in lista_cob
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 7
        ]
    elif filtro_cob == "Somente vencidos":
        lista_cob = vencidos
    elif filtro_cob == "Atraso > 30 dias":
        lista_cob = [c for c in vencidos if c["calc"]["dias_atraso"] > 30]
    elif filtro_cob == "Vence hoje":
        lista_cob = vence_hoje
    elif filtro_cob == "Próx. 3 dias":
        lista_cob = [c for c in lista_cob if c["calc"]["situacao"] in ("em_dia", "futuro") and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 3]
    elif filtro_cob == "Próx. 7 dias":
        lista_cob = prox_7
    elif filtro_cob == "Próx. 15 dias":
        lista_cob = [c for c in lista_cob if c["calc"]["situacao"] in ("em_dia", "futuro") and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 15]
    elif filtro_cob == "Próx. 30 dias":
        lista_cob = prox_30

    lista_cob = [c for c in lista_cob if _match_cidade(c["cliente_cidade"], filtro_cid_cob)]
    if filtro_per_cob != "Todas":
        lista_cob = [c for c in lista_cob if c["periodicidade"] == filtro_per_cob]
    if busca_cob:
        lista_cob = [
            c
            for c in lista_cob
            if match_texto(
                busca_cob,
                [
                    c["cliente_nome"],
                    c["cliente_cpf_cnpj"],
                    c["cliente_telefone"],
                    c["cliente_cidade"],
                    c["cliente_rua"],
                    c["descricao"],
                    str(c["id"]),
                ],
            )
        ]

    ordem_sit = {"vencido": 0, "hoje": 1, "em_dia": 2, "futuro": 3}
    if ordem_cob == "Mais urgentes (vencimento)":
        lista_cob = sorted(lista_cob, key=lambda c: (ordem_sit.get(c["calc"]["situacao"], 9), c["calc"]["data_cobranca"], c["id"]))
    elif ordem_cob == "Maior valor a cobrar":
        lista_cob = sorted(lista_cob, key=lambda c: (-float(c["calc"]["valor_cobranca"]), c["calc"]["data_cobranca"]))
    elif ordem_cob == "Maior saldo devedor":
        lista_cob = sorted(lista_cob, key=lambda c: (-float(c["calc"]["saldo_devedor"]), c["calc"]["data_cobranca"]))
    elif ordem_cob == "Rota (Cidade / Rua)":
        lista_cob = sorted(lista_cob, key=lambda c: (norm_busca(c["cliente_cidade"]) or "zzz", norm_busca(c["cliente_rua"]) or "zzz", norm_busca(c["cliente_nome"])))
    else:
        lista_cob = sorted(lista_cob, key=lambda c: (norm_busca(c["cliente_nome"]), c["calc"]["data_cobranca"]))

    total_cob_filtro = sum((c["calc"]["valor_cobranca"] for c in lista_cob), Decimal("0.00"))
    saldo_cob_filtro = sum((c["calc"]["saldo_devedor"] for c in lista_cob), Decimal("0.00"))
    st.markdown(
        f"<div class='info-strip'>Exibindo <b>{len(lista_cob)}</b> contrato(s) · "
        f"Cobrança no filtro: <b>{fmt_brl(total_cob_filtro)}</b> · "
        f"Saldo no filtro: <b>{fmt_brl(saldo_cob_filtro)}</b> "
        f"(Carteira: Capital <b>{fmt_brl(capital_total)}</b> + Juros abertos <b>{fmt_brl(juros_abertos_total)}</b>)</div>",
        unsafe_allow_html=True,
    )

    if not lista_cob:
        st.info("Nenhum contrato em aberto para esse filtro.")
    else:
        with st.expander("📋 Lista resumida da fila atual (para rota ou anotações)", expanded=False):
            linhas_rota = []
            for c in lista_cob:
                calc = c["calc"]
                end_txt = fmt_endereco(c["cliente_cidade"], c["cliente_rua"])
                tel_txt = c["cliente_telefone"] or "sem tel."
                sit_txt = f"Atraso {calc['dias_atraso']}d" if calc["situacao"] == "vencido" else ("Hoje" if calc["situacao"] == "hoje" else calc["data_cobranca"].strftime("%d/%m/%Y"))
                linhas_rota.append(
                    f"• {c['cliente_nome']} ({tel_txt}) | {end_txt} | "
                    f"{sit_txt} | Cobrar: {fmt_brl(calc['valor_cobranca'])} | Saldo: {fmt_brl(calc['saldo_devedor'])}"
                )
            st.code("\n".join(linhas_rota), language=None)

        if visao_cob == "Agenda (tabela)":
            df_agenda = pd.DataFrame(
                [
                    {
                        "#ID": c["id"],
                        "Situação": _badge_situacao(c["calc"]),
                        "Cliente": c["cliente_nome"],
                        "Telefone": c["cliente_telefone"] or "—",
                        "Cidade": c["cliente_cidade"] or "—",
                        "Rua": c["cliente_rua"] or "—",
                        "Vencimento": c["calc"]["data_cobranca"].strftime("%d/%m/%Y"),
                        "Atraso (d)": c["calc"]["dias_atraso"],
                        "Valor cobrar (R$)": float(c["calc"]["valor_cobranca"]),
                        "Capital (R$)": float(c["calc"]["principal_aberto"]),
                        "Juros ab. (R$)": float(c["calc"]["juros_aberto"]),
                        "Saldo (R$)": float(c["calc"]["saldo_devedor"]),
                        "Periodicidade": c["periodicidade"],
                        "Referência": c["descricao"] or "—",
                    }
                    for c in lista_cob
                ]
            )
            st.dataframe(
                df_agenda,
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Valor cobrar (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Capital (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Juros ab. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                },
            )
            st.caption("Mude para **Cards** acima para disparar WhatsApp e registrar baixas.")
        else:
            for c in lista_cob:
                calc = c["calc"]
                badge = _badge_situacao(calc)
                ref_txt = f" — {c['descricao']}" if c["descricao"] else ""
                cid_txt = f" · {c['cliente_cidade']}" if c["cliente_cidade"] else ""
                titulo = (
                    f"{badge} | #{c['id']} {c['cliente_nome']}{cid_txt}{ref_txt} "
                    f"| Cobrar: {fmt_brl(calc['valor_cobranca'])} ({calc['data_cobranca'].strftime('%d/%m')}) "
                    f"| Saldo: {fmt_brl(calc['saldo_devedor'])}"
                )
                abrir_padrao = calc["situacao"] in ("vencido", "hoje") and len(lista_cob) <= 5

                with st.expander(titulo, expanded=abrir_padrao):
                    st.caption(
                        f"📍 **Endereço:** {fmt_endereco(c['cliente_cidade'], c['cliente_rua'])}  |  "
                        f"📞 **Tel.:** {c['cliente_telefone'] or 'não informado'}  |  "
                        f"Capital: **{fmt_brl(calc['principal_aberto'])}**  |  "
                        f"Juros em aberto: **{fmt_brl(calc['juros_aberto'])}**  |  "
                        f"Taxa: {fmt_taxa(c['taxa_juros'])} ({c['periodicidade']})"
                    )

                    mc1, mc2, mc3 = st.columns([1.6, 1.9, 1.1])
                    with mc1:
                        modelo_padrao = 2 if calc["situacao"] == "vencido" and calc["dias_atraso"] >= 7 else 0
                        modelo_msg = st.selectbox(
                            "Modelo da mensagem WhatsApp",
                            ["Automática (padrão)", "Pré-vencimento amigável", "Atraso / renegociação"],
                            index=modelo_padrao,
                            key=f"mod_msg_{c['id']}",
                        )
                    with mc2:
                        chave_sel_cob = None
                        if chaves_ativas:
                            mapa_pix_cob = {k["id"]: k for k in chaves_ativas}
                            opcoes_pix_cob = [0] + list(mapa_pix_cob.keys())
                            chave_def_c = _resolver_chave_pix_contrato(c, chaves_ativas)
                            id_def_c = chave_def_c["id"] if chave_def_c else 0
                            idx_pix_c = opcoes_pix_cob.index(id_def_c) if id_def_c in opcoes_pix_cob else 0

                            key_pix_cob = f"pix_cob_{c['id']}"
                            if (
                                key_pix_cob in st.session_state
                                and st.session_state[key_pix_cob] not in opcoes_pix_cob
                            ):
                                del st.session_state[key_pix_cob]

                            pix_id_cob = st.selectbox(
                                "Chave Pix na mensagem",
                                options=opcoes_pix_cob,
                                index=idx_pix_c,
                                format_func=lambda kid: (
                                    "Sem chave Pix"
                                    if kid == 0
                                    else (
                                        f"{mapa_pix_cob[kid]['apelido']}"
                                        f"{' (padrão)' if mapa_pix_cob[kid]['padrao'] else ''}"
                                        f" — {ROTULOS_TIPO_PIX.get(mapa_pix_cob[kid]['tipo'], mapa_pix_cob[kid]['tipo'])}: "
                                        f"{mapa_pix_cob[kid]['chave']}"
                                    )
                                ),
                                key=key_pix_cob,
                            )
                            chave_sel_cob = mapa_pix_cob.get(pix_id_cob)
                        else:
                            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                            st.caption("Sem chave Pix ativa — cadastre na aba **Chaves Pix**.")
                    with mc3:
                        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                        ac_b1, ac_b2 = st.columns(2)
                        ac_b1.button(
                            "📄 Extrato",
                            key=f"cob_ext_{c['id']}",
                            on_click=_ir_para_contratos_cliente,
                            args=(c["cliente_id"], c["id"]),
                            use_container_width=True,
                        )
                        ac_b2.button(
                            "👤 Cliente",
                            key=f"cob_cli_{c['id']}",
                            on_click=_ir_para_clientes_busca,
                            args=(c["cliente_nome"],),
                            use_container_width=True,
                        )

                    msg_cob = gerar_mensagem_cobranca(
                        nome_cliente=c["cliente_nome"],
                        situacao=calc["situacao"],
                        data_cobranca=calc["data_cobranca"],
                        valor_cobranca=calc["valor_cobranca"],
                        saldo_devedor=calc["saldo_devedor"],
                        modelo=modelo_msg,
                        dias_atraso=calc["dias_atraso"],
                        periodos_atraso=calc.get("periodos_em_atraso", 0),
                        chave_pix=chave_sel_cob,
                    )
                    st.code(msg_cob, language=None)

                    link_zap = gerar_link_whatsapp(c["cliente_telefone"], msg_cob, modo_whatsapp)
                    col_z1, col_z2, col_z3, col_z4 = st.columns([2, 1, 0.9, 1])
                    with col_z1:
                        if link_zap:
                            st.link_button("📲 Enviar no WhatsApp", link_zap, use_container_width=True)
                        else:
                            st.caption("Sem telefone válido — cadastre na aba Clientes.")
                    with col_z2:
                        st.button(
                            "Preencher juro",
                            key=f"btn_juro_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(
                                c["id"],
                                "cob",
                                float(calc["valor_cobranca"]),
                                f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}",
                            ),
                            use_container_width=True,
                        )
                    with col_z3:
                        st.button(
                            "50% juro",
                            key=f"btn_meio_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(
                                c["id"],
                                "cob",
                                float(calc["valor_cobranca"]) / 2.0,
                                f"Parcial juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}",
                            ),
                            use_container_width=True,
                        )
                    with col_z4:
                        st.button(
                            "Quitar total",
                            key=f"btn_quit_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(
                                c["id"],
                                "cob",
                                float(calc["saldo_devedor"]),
                                "Quitação integral",
                            ),
                            use_container_width=True,
                        )

                    chave_val = f"val_cob_{c['id']}"
                    chave_obs = f"obs_cob_{c['id']}"
                    tok_key = f"tok_cob_{c['id']}"
                    if chave_val not in st.session_state:
                        default_v = float(calc["valor_cobranca"]) if float(calc["valor_cobranca"]) > 0 else float(calc["saldo_devedor"])
                        st.session_state[chave_val] = max(0.01, round(default_v, 2))
                    if chave_obs not in st.session_state:
                        st.session_state[chave_obs] = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"

                    b1, b2, b3, b4 = st.columns([1.2, 1.2, 2.2, 1.2])
                    with b1:
                        dt_pag = st.date_input("Data do pagamento", value=data_ref, format="DD/MM/YYYY", key=f"dt_cob_{c['id']}")
                    with b2:
                        val_pag = st.number_input("Valor pago (R$)", min_value=0.01, step=10.0, format="%.2f", key=chave_val)
                    with b3:
                        obs_pag = st.text_input("Observação (ex.: Pix, Dinheiro)", key=chave_obs)
                    with b4:
                        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                        ok_baixa = st.button("Registrar baixa", key=f"sub_cob_{c['id']}", type="primary", use_container_width=True)

                    _render_preview_alocacao(val_pag, calc["principal_aberto"], calc["juros_aberto"])

                    if ok_baixa:
                        tok = _req_token(tok_key)
                        _registrar_pagamento_e_gerar_comprovante(c, dt_pag, val_pag, obs_pag, data_ref, tok)
                        _rotacionar_req_token(tok_key)
                        st.session_state.pop(chave_val, None)
                        st.session_state.pop(chave_obs, None)
                        st.rerun()


# ------------------------------------------------------------------------------
# ABA 2: BAIXAS (ROTINA DIÁRIA RÁPIDA + BACKUP .JSON.GZ + PLANILHA 15 DIAS)
# ------------------------------------------------------------------------------
elif aba == "Baixas":
    _render_banner_comprovante(modo_whatsapp)

    with st.expander("📦 Backup diário e contingência", expanded=True):
        _render_painel_backup("baixas", ativos, hoje)

    ontem_ref = data_ref - timedelta(days=1)

    if st.session_state.get("filtro_cid_bx") not in opcoes_cid:
        st.session_state["filtro_cid_bx"] = "Todas"

    bc_f1, bc_f2, bc_f3 = st.columns([2.2, 1.6, 1.2])
    with bc_f1:
        busca_bx = st.text_input(
            "Buscar contrato para dar baixa",
            placeholder="Nome, telefone, cidade, referência ou #ID...",
            key="busca_bx",
        ).strip()
    with bc_f2:
        filtro_bx = st.selectbox(
            "Filtrar lista",
            [
                "Cobranças do dia anterior",
                "Vencidos e hoje",
                "Próx. 7 dias (incl. vencidos)",
                "Todos em aberto",
            ],
            index=2,
            key="filtro_bx",
        )
    with bc_f3:
        filtro_cid_bx = st.selectbox("Cidade", opcoes_cid, key="filtro_cid_bx")

    bc_f4, bc_f5, bc_f6, bc_f7 = st.columns([1.2, 1.4, 1.5, 0.9])
    with bc_f4:
        filtro_per_bx = st.selectbox("Periodicidade", ["Todas"] + PERIODICIDADES, key="filtro_per_bx")
    with bc_f5:
        filtro_atraso_bx = st.selectbox(
            "Faixa de atraso",
            ["Todos", "Em dia / a vencer", "1–7 dias", "8–15 dias", "16–30 dias", "+30 dias"],
            key="filtro_atraso_bx",
        )
    with bc_f6:
        ordem_bx = st.selectbox(
            "Ordenar por",
            [
                "Mais urgentes (vencimento)",
                "Maior valor a cobrar",
                "Maior saldo devedor",
                "Maior atraso",
                "Nome (A–Z)",
            ],
            key="ordem_bx",
        )
    with bc_f7:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        st.button("Limpar", key="limpar_bx", on_click=_limpar_filtros_bx, use_container_width=True)

    with st.expander("🎛️ Filtros avançados de cobrança (vencimento e valor)", expanded=False):
        ba1, ba2, ba3 = st.columns([1.2, 1.2, 1.2])
        with ba1:
            st.session_state.setdefault("bx_usar_venc", False)
            usar_venc_bx = st.checkbox("Filtrar por intervalo de vencimento", key="bx_usar_venc")
        with ba2:
            if st.session_state.get("bx_venc_de_inp") is None:
                st.session_state["bx_venc_de_inp"] = ontem_ref
            venc_de_bx = st.date_input(
                "Vencimento de",
                format="DD/MM/YYYY",
                disabled=not usar_venc_bx,
                key="bx_venc_de_inp",
            )
        with ba3:
            if st.session_state.get("bx_venc_ate_inp") is None:
                st.session_state["bx_venc_ate_inp"] = data_ref
            venc_ate_bx = st.date_input(
                "Vencimento até",
                format="DD/MM/YYYY",
                disabled=not usar_venc_bx,
                key="bx_venc_ate_inp",
            )
        ba4, ba5 = st.columns([1.2, 2.4])
        with ba4:
            st.session_state.setdefault("bx_val_min_inp", 0.0)
            val_min_bx = st.number_input("Valor a cobrar mínimo (R$)", min_value=0.0, step=10.0, format="%.2f", key="bx_val_min_inp")
        with ba5:
            st.caption(
                f"Dica: o filtro **Cobranças do dia anterior** pega vencimentos em **{ontem_ref.strftime('%d/%m/%Y')}** "
                "e já sugere essa data como padrão na baixa do contrato."
            )

    lista_bx = ativos
    if filtro_bx == "Cobranças do dia anterior":
        lista_bx = [c for c in lista_bx if c["calc"]["data_cobranca"] == ontem_ref]
    elif filtro_bx == "Vencidos e hoje":
        lista_bx = [c for c in lista_bx if c["calc"]["situacao"] in ("vencido", "hoje")]
    elif filtro_bx == "Próx. 7 dias (incl. vencidos)":
        lista_bx = [
            c
            for c in lista_bx
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 7
        ]

    lista_bx = [c for c in lista_bx if _match_cidade(c["cliente_cidade"], filtro_cid_bx)]
    if filtro_per_bx != "Todas":
        lista_bx = [c for c in lista_bx if c["periodicidade"] == filtro_per_bx]

    if filtro_atraso_bx == "Em dia / a vencer":
        lista_bx = [c for c in lista_bx if c["calc"]["dias_atraso"] == 0]
    elif filtro_atraso_bx == "1–7 dias":
        lista_bx = [c for c in lista_bx if 1 <= c["calc"]["dias_atraso"] <= 7]
    elif filtro_atraso_bx == "8–15 dias":
        lista_bx = [c for c in lista_bx if 8 <= c["calc"]["dias_atraso"] <= 15]
    elif filtro_atraso_bx == "16–30 dias":
        lista_bx = [c for c in lista_bx if 16 <= c["calc"]["dias_atraso"] <= 30]
    elif filtro_atraso_bx == "+30 dias":
        lista_bx = [c for c in lista_bx if c["calc"]["dias_atraso"] > 30]

    if usar_venc_bx:
        d_min_v, d_max_v = (venc_de_bx, venc_ate_bx) if venc_de_bx <= venc_ate_bx else (venc_ate_bx, venc_de_bx)
        lista_bx = [c for c in lista_bx if d_min_v <= c["calc"]["data_cobranca"] <= d_max_v]

    if val_min_bx > 0:
        min_dec = Decimal(str(round(val_min_bx, 2)))
        lista_bx = [c for c in lista_bx if c["calc"]["valor_cobranca"] >= min_dec]

    if busca_bx:
        lista_bx = [
            c
            for c in lista_bx
            if match_texto(
                busca_bx,
                [
                    c["cliente_nome"],
                    c["cliente_cpf_cnpj"],
                    c["cliente_telefone"],
                    c["cliente_cidade"],
                    c["descricao"],
                    str(c["id"]),
                ],
            )
        ]

    ordem_sit = {"vencido": 0, "hoje": 1, "em_dia": 2, "futuro": 3}
    if ordem_bx == "Mais urgentes (vencimento)":
        lista_bx = sorted(lista_bx, key=lambda c: (ordem_sit.get(c["calc"]["situacao"], 9), c["calc"]["data_cobranca"], c["id"]))
    elif ordem_bx == "Maior valor a cobrar":
        lista_bx = sorted(lista_bx, key=lambda c: (-float(c["calc"]["valor_cobranca"]), c["calc"]["data_cobranca"], c["id"]))
    elif ordem_bx == "Maior saldo devedor":
        lista_bx = sorted(lista_bx, key=lambda c: (-float(c["calc"]["saldo_devedor"]), c["calc"]["data_cobranca"], c["id"]))
    elif ordem_bx == "Maior atraso":
        lista_bx = sorted(lista_bx, key=lambda c: (-c["calc"]["dias_atraso"], -float(c["calc"]["valor_cobranca"]), c["id"]))
    else:
        lista_bx = sorted(lista_bx, key=lambda c: (norm_busca(c["cliente_nome"]), c["calc"]["data_cobranca"], c["id"]))

    if filtro_bx == "Cobranças do dia anterior":
        data_padrao_baixa = ontem_ref
        st.markdown(
            f"<div class='info-strip'>Filtro <b>Cobranças do dia anterior</b> ativo "
            f"(vencimento em <b>{ontem_ref.strftime('%d/%m/%Y')}</b>) · "
            f"Data padrão da baixa: <b>{data_padrao_baixa.strftime('%d/%m/%Y')}</b> · "
            f"<b>{len(lista_bx)}</b> contrato(s)</div>",
            unsafe_allow_html=True,
        )
    else:
        data_padrao_baixa = data_ref

    if not lista_bx:
        st.info("Nenhum contrato encontrado para dar baixa com esse filtro.")
    else:
        for c in lista_bx:
            calc = c["calc"]
            titulo = (
                f"{_badge_situacao(calc)} | #{c['id']} {c['cliente_nome']} "
                f"| Cobrar: {fmt_brl(calc['valor_cobranca'])} ({calc['data_cobranca'].strftime('%d/%m')}) "
                f"| Saldo: {fmt_brl(calc['saldo_devedor'])}"
            )
            with st.expander(titulo, expanded=(len(lista_bx) <= 3)):
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Capital em aberto", fmt_brl(calc["principal_aberto"]))
                m2.metric("Juros em aberto", fmt_brl(calc["juros_aberto"]))
                m3.metric("Saldo total", fmt_brl(calc["saldo_devedor"]))
                m4.metric("Vencimento", calc["data_cobranca"].strftime("%d/%m/%Y"))

                p1, p2, p3 = st.columns(3)
                p1.button(
                    f"Juros ({fmt_brl(calc['valor_cobranca'])})",
                    key=f"bx_juro_{c['id']}",
                    on_click=_set_prefill_baixa,
                    args=(c["id"], "bx", float(calc["valor_cobranca"]), f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"),
                    use_container_width=True,
                )
                p2.button(
                    "50% juros",
                    key=f"bx_meio_{c['id']}",
                    on_click=_set_prefill_baixa,
                    args=(c["id"], "bx", float(calc["valor_cobranca"]) / 2.0, f"Parcial venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"),
                    use_container_width=True,
                )
                p3.button(
                    f"Quitar ({fmt_brl(calc['saldo_devedor'])})",
                    key=f"bx_quit_{c['id']}",
                    on_click=_set_prefill_baixa,
                    args=(c["id"], "bx", float(calc["saldo_devedor"]), "Quitação integral"),
                    use_container_width=True,
                )

                ch_v = f"val_bx_{c['id']}"
                ch_o = f"obs_bx_{c['id']}"
                ch_d = f"dt_bx_{c['id']}"
                ch_d_ref = f"dt_bx_ref_{c['id']}"
                tok_k = f"tok_bx_{c['id']}"
                if ch_v not in st.session_state:
                    dv = float(calc["valor_cobranca"]) if float(calc["valor_cobranca"]) > 0 else float(calc["saldo_devedor"])
                    st.session_state[ch_v] = max(0.01, round(dv, 2))
                if ch_o not in st.session_state:
                    st.session_state[ch_o] = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"
                assinatura_data_bx = (filtro_bx, data_padrao_baixa)
                if st.session_state.get(ch_d_ref) != assinatura_data_bx:
                    st.session_state[ch_d] = data_padrao_baixa
                    st.session_state[ch_d_ref] = assinatura_data_bx

                i1, i2, i3, i4 = st.columns([1.2, 1.2, 2.2, 1.2])
                with i1:
                    dt_bx = st.date_input("Data", format="DD/MM/YYYY", key=ch_d)
                with i2:
                    vl_bx = st.number_input("Valor pago (R$)", min_value=0.01, step=10.0, format="%.2f", key=ch_v)
                with i3:
                    ob_bx = st.text_input("Observação (Pix, dinheiro...)", key=ch_o)
                with i4:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    btn_bx = st.button("Confirmar baixa", key=f"sub_bx_{c['id']}", type="primary", use_container_width=True)

                _render_preview_alocacao(vl_bx, calc["principal_aberto"], calc["juros_aberto"])

                if btn_bx:
                    tok = _req_token(tok_k)
                    _registrar_pagamento_e_gerar_comprovante(c, dt_bx, vl_bx, ob_bx, data_ref, tok)
                    _rotacionar_req_token(tok_k)
                    st.session_state.pop(ch_v, None)
                    st.session_state.pop(ch_o, None)
                    st.rerun()

    st.divider()
    data_conf_bx = data_padrao_baixa
    if data_conf_bx != data_ref:
        st.markdown(f"### Baixas lançadas em {data_conf_bx.strftime('%d/%m/%Y')} (dia anterior)")
    else:
        st.markdown(f"### Baixas lançadas em {data_conf_bx.strftime('%d/%m/%Y')}")
    pags_dia = [p for p in todos_pagamentos if p["data"] == data_conf_bx]
    if pags_dia:
        tot_d = sum((p["valor"] for p in pags_dia), Decimal("0.00"))
        jur_d = sum((p["juros_pago"] for p in pags_dia), Decimal("0.00"))
        cap_d = sum((p["capital_pago"] for p in pags_dia), Decimal("0.00"))
        st.markdown(
            f"<div class='info-strip'>Total recebido no dia: <b>{fmt_brl(tot_d)}</b> · "
            f"Juros (Resultado): <b>{fmt_brl(jur_d)}</b> · "
            f"Capital recuperado: <b>{fmt_brl(cap_d)}</b></div>",
            unsafe_allow_html=True,
        )
        df_dia = pd.DataFrame(
            [
                {
                    "Cliente": p["cliente_nome"],
                    "Contrato": f"#{p['contrato_id']}",
                    "Pago (R$)": float(p["valor"]),
                    "Juros (R$)": float(p["juros_pago"]),
                    "Capital (R$)": float(p["capital_pago"]),
                    "Obs.": p["observacao"] or "—",
                }
                for p in sorted(pags_dia, key=lambda x: x["id"], reverse=True)
            ]
        )
        st.dataframe(
            df_dia,
            hide_index=True,
            use_container_width=True,
            column_config={
                "Pago (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Juros (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Capital (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            },
        )
    else:
        st.caption(f"Nenhum pagamento registrado em {data_conf_bx.strftime('%d/%m/%Y')}.")
    if data_conf_bx != data_ref:
        qtd_hoje_bx = sum(1 for p in todos_pagamentos if p["data"] == data_ref)
        if qtd_hoje_bx:
            st.caption(f"Há também {qtd_hoje_bx} baixa(s) registrada(s) em {data_ref.strftime('%d/%m/%Y')} (data de referência).")


# ------------------------------------------------------------------------------

# ABA 3: CONTRATOS & EXTRATOS
# ------------------------------------------------------------------------------
elif aba == "Contratos & Extratos":
    _render_banner_comprovante(modo_whatsapp)

    opcoes_cli = {0: "Todos os clientes"}
    for cli in clientes:
        suf = f" — {cli['cidade']}" if cli["cidade"] else ""
        opcoes_cli[cli["id"]] = f"{cli['nome']}{suf}"

    cli_pre = st.session_state.pop("filtro_cliente_contrato", None)
    if cli_pre in opcoes_cli:
        st.session_state["sel_cli_contrato"] = cli_pre
    if st.session_state.get("sel_cli_contrato") not in opcoes_cli:
        st.session_state["sel_cli_contrato"] = 0

    status_pre = st.session_state.pop("filtro_status_ir", None)
    if status_pre:
        st.session_state["sel_status_con"] = status_pre

    busca_pre = st.session_state.pop("busca_con_ir", None)
    if busca_pre is not None:
        st.session_state["busca_con"] = busca_pre

    if st.session_state.get("filtro_cid_con") not in opcoes_cid:
        st.session_state["filtro_cid_con"] = "Todas"

    f1, f2, f3, f4 = st.columns([2, 1.3, 1.3, 1.6])
    with f1:
        cli_filtro_id = st.selectbox(
            "Cliente",
            options=list(opcoes_cli.keys()),
            format_func=lambda cid: opcoes_cli[cid],
            key="sel_cli_contrato",
        )
    with f2:
        status_filtro = st.selectbox(
            "Situação",
            ["Todos", "Em aberto", "Vencidos", "Vence hoje", "Em dia", "Quitados"],
            key="sel_status_con",
        )
    with f3:
        filtro_cid_con = st.selectbox("Cidade", opcoes_cid, key="filtro_cid_con")
    with f4:
        busca_con = st.text_input(
            "Pesquisa rápida",
            placeholder="Nome, rua, CPF, tel., ref. ou #ID...",
            key="busca_con",
        ).strip()

    f5, f6, f7, f8 = st.columns([1.3, 1.6, 1.4, 0.9])
    with f5:
        filtro_per_con = st.selectbox("Periodicidade", ["Todas"] + PERIODICIDADES, key="filtro_per_con")
    with f6:
        ordem_con = st.selectbox(
            "Ordenar por",
            [
                "Mais recentes (#ID)",
                "Maior saldo atual",
                "Menor saldo atual",
                "Próximo vencimento",
                "Maior atraso",
                "Nome do cliente (A–Z)",
                "Data de início (mais antiga)",
            ],
            key="ordem_con",
        )
    with f7:
        visao_con = st.radio("Visualização", ["Cards", "Tabela geral"], horizontal=True, key="visao_con")
    with f8:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        st.button("Limpar", key="limpar_con", on_click=_limpar_filtros_con, use_container_width=True)

    filtrados = contratos
    if cli_filtro_id != 0:
        filtrados = [c for c in filtrados if c["cliente_id"] == cli_filtro_id]
    if status_filtro == "Em aberto":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] != "quitado"]
    elif status_filtro == "Vencidos":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] == "vencido"]
    elif status_filtro == "Vence hoje":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] == "hoje"]
    elif status_filtro == "Em dia":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] in ("em_dia", "futuro")]
    elif status_filtro == "Quitados":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] == "quitado"]

    filtrados = [c for c in filtrados if _match_cidade(c["cliente_cidade"], filtro_cid_con)]
    if filtro_per_con != "Todas":
        filtrados = [c for c in filtrados if c["periodicidade"] == filtro_per_con]
    if busca_con:
        filtrados = [
            c
            for c in filtrados
            if match_texto(
                busca_con,
                [
                    c["cliente_nome"],
                    c["cliente_cpf_cnpj"],
                    c["cliente_telefone"],
                    c["cliente_cidade"],
                    c["cliente_rua"],
                    c["descricao"],
                    str(c["id"]),
                ],
            )
        ]

    if ordem_con == "Mais recentes (#ID)":
        filtrados = sorted(filtrados, key=lambda c: -c["id"])
    elif ordem_con == "Maior saldo atual":
        filtrados = sorted(filtrados, key=lambda c: -float(c["calc"]["saldo_devedor"]))
    elif ordem_con == "Menor saldo atual":
        filtrados = sorted(filtrados, key=lambda c: float(c["calc"]["saldo_devedor"]))
    elif ordem_con == "Próximo vencimento":
        filtrados = sorted(filtrados, key=lambda c: (1 if c["calc"]["situacao"] == "quitado" else 0, c["calc"]["data_cobranca"]))
    elif ordem_con == "Maior atraso":
        filtrados = sorted(filtrados, key=lambda c: (-c["calc"]["dias_atraso"], -float(c["calc"]["saldo_devedor"])))
    elif ordem_con == "Nome do cliente (A–Z)":
        filtrados = sorted(filtrados, key=lambda c: (norm_busca(c["cliente_nome"]), -c["id"]))
    else:
        filtrados = sorted(filtrados, key=lambda c: c["data_inicio"])

    soma_ini = sum((c["valor_inicial"] for c in filtrados), Decimal("0.00"))
    soma_pago = sum((c["calc"]["total_pago"] for c in filtrados), Decimal("0.00"))
    soma_cap_ab = sum((c["calc"]["principal_aberto"] for c in filtrados), Decimal("0.00"))
    soma_jur_ab = sum((c["calc"]["juros_aberto"] for c in filtrados), Decimal("0.00"))
    soma_saldo = sum((c["calc"]["saldo_devedor"] for c in filtrados), Decimal("0.00"))
    st.markdown(
        f"<div class='info-strip'><b>{len(filtrados)}</b> contrato(s) · "
        f"Inicial: <b>{fmt_brl(soma_ini)}</b> · "
        f"Pago: <b>{fmt_brl(soma_pago)}</b> · "
        f"Capital ab.: <b>{fmt_brl(soma_cap_ab)}</b> · "
        f"Juros ab.: <b>{fmt_brl(soma_jur_ab)}</b> · "
        f"Saldo: <b>{fmt_brl(soma_saldo)}</b></div>",
        unsafe_allow_html=True,
    )

    if not filtrados:
        st.info("Nenhum contrato encontrado para os filtros atuais.")
    elif visao_con == "Tabela geral":
        df_cart = pd.DataFrame(
            [
                {
                    "#ID": c["id"],
                    "Situação": _badge_situacao(c["calc"]),
                    "Cliente": c["cliente_nome"],
                    "Cidade": c["cliente_cidade"] or "—",
                    "Telefone": c["cliente_telefone"] or "—",
                    "Referência": c["descricao"] or "—",
                    "Início": c["data_inicio"].strftime("%d/%m/%Y"),
                    "Inicial (R$)": float(c["valor_inicial"]),
                    "Taxa (%)": float(c["taxa_juros"]),
                    "Periodicidade": c["periodicidade"],
                    "Total pago (R$)": float(c["calc"]["total_pago"]),
                    "Capital ab. (R$)": float(c["calc"]["principal_aberto"]),
                    "Juros ab. (R$)": float(c["calc"]["juros_aberto"]),
                    "Saldo (R$)": float(c["calc"]["saldo_devedor"]),
                    "Próx. venc.": "—" if c["calc"]["situacao"] == "quitado" else c["calc"]["data_cobranca"].strftime("%d/%m/%Y"),
                    "Atraso (d)": c["calc"]["dias_atraso"],
                }
                for c in filtrados
            ]
        )
        st.dataframe(
            df_cart,
            hide_index=True,
            use_container_width=True,
            column_config={
                "Inicial (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Taxa (%)": st.column_config.NumberColumn(format="%.2f%%"),
                "Total pago (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Capital ab. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Juros ab. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            },
        )
        st.caption("Mude para **Cards** acima para ver o extrato, lançar baixas ou editar.")
    else:
        mapa_todos_cli = {cli["id"]: cli for cli in clientes}
        ids_todos_cli = list(mapa_todos_cli.keys())

        for c in filtrados:
            calc = c["calc"]
            badge = _badge_situacao(calc)
            ref_txt = f" — {c['descricao']}" if c["descricao"] else ""
            cid_txt = f" · {c['cliente_cidade']}" if c["cliente_cidade"] else ""
            titulo = (
                f"{badge} | #{c['id']} {c['cliente_nome']}{cid_txt}{ref_txt} "
                f"| Inicial: {fmt_brl(c['valor_inicial'])} | Saldo: {fmt_brl(calc['saldo_devedor'])}"
            )

            with st.expander(titulo, expanded=(len(filtrados) == 1)):
                m1, m2, m3, m4, m5, m6 = st.columns(6)
                m1.metric("Valor inicial", fmt_brl(c["valor_inicial"]))
                m2.metric("Taxa", f"{fmt_taxa(c['taxa_juros'])}", c["periodicidade"], delta_color="off")
                m3.metric("Capital ab.", fmt_brl(calc["principal_aberto"]))
                m4.metric("Juros ab.", fmt_brl(calc["juros_aberto"]))
                m5.metric("Total pago", fmt_brl(calc["total_pago"]))
                m6.metric("Saldo atual", fmt_brl(calc["saldo_devedor"]))

                st.caption(
                    f"📍 {fmt_endereco(c['cliente_cidade'], c['cliente_rua'])}  |  "
                    f"📞 {c['cliente_telefone'] or 'sem telefone'}  |  "
                    f"Início: {c['data_inicio'].strftime('%d/%m/%Y')}  |  "
                    f"Juros recebidos: {fmt_brl(calc['juros_recebidos_total'])}  |  "
                    f"Capital recup.: {fmt_brl(calc['capital_recebido_total'])}"
                )

                sub1, sub2, sub3, sub4 = st.tabs(
                    [
                        "Extrato & WhatsApp",
                        "Baixa / Ajuste / Simular",
                        f"Histórico ({len(c['pagamentos'])} pag. / {len(c['ajustes'])} aj.)",
                        "Editar Contrato",
                    ]
                )

                with sub1:
                    tipo_ext = st.multiselect(
                        "Filtrar eventos no extrato",
                        ["Início", "Juro do período", "Pagamento", "Acréscimo", "Desconto"],
                        default=[],
                        placeholder="Mostrando todos os eventos",
                        key=f"flt_ext_{c['id']}",
                    )
                    if calc["extrato"]:
                        evs = [e for e in calc["extrato"] if not tipo_ext or e["evento"] in tipo_ext]
                        df_ext = pd.DataFrame(
                            [
                                {
                                    "Data": e["data"].strftime("%d/%m/%Y"),
                                    "Evento": e["evento"],
                                    "Descrição": e["descricao"],
                                    "Valor (R$)": float(e["valor"]),
                                    "Abat. Juros (R$)": float(e.get("juros_pago", 0)),
                                    "Abat. Capital (R$)": float(e.get("capital_pago", 0)),
                                    "Saldo após (R$)": float(e["saldo_apos"]),
                                }
                                for e in evs
                            ]
                        )
                        st.dataframe(
                            df_ext,
                            hide_index=True,
                            use_container_width=True,
                            column_config={
                                "Valor (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Abat. Juros (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Abat. Capital (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Saldo após (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                            },
                        )
                    else:
                        st.caption("Sem movimentações até a data de referência.")

                    ex_opt1, ex_opt2 = st.columns([1.6, 1.8])
                    with ex_opt1:
                        inc_ult = st.checkbox(
                            "Incluir últimas 5 movimentações na mensagem do WhatsApp",
                            value=False,
                            key=f"inc_ult_{c['id']}",
                        )
                    chave_sel_ext = None
                    with ex_opt2:
                        if calc["situacao"] != "quitado" and chaves_ativas:
                            mapa_pix_ext = {k["id"]: k for k in chaves_ativas}
                            opcoes_pix_ext = [0] + list(mapa_pix_ext.keys())
                            chave_def_ext = _resolver_chave_pix_contrato(c, chaves_ativas)
                            id_def_ext = chave_def_ext["id"] if chave_def_ext else 0
                            idx_pix_ext = opcoes_pix_ext.index(id_def_ext) if id_def_ext in opcoes_pix_ext else 0

                            key_pix_ext = f"pix_ext_{c['id']}"
                            if (
                                key_pix_ext in st.session_state
                                and st.session_state[key_pix_ext] not in opcoes_pix_ext
                            ):
                                del st.session_state[key_pix_ext]

                            pix_id_ext = st.selectbox(
                                "Chave Pix no resumo",
                                options=opcoes_pix_ext,
                                index=idx_pix_ext,
                                format_func=lambda kid: (
                                    "Sem chave Pix"
                                    if kid == 0
                                    else (
                                        f"{mapa_pix_ext[kid]['apelido']} "
                                        f"({ROTULOS_TIPO_PIX.get(mapa_pix_ext[kid]['tipo'], mapa_pix_ext[kid]['tipo'])})"
                                    )
                                ),
                                key=key_pix_ext,
                            )
                            chave_sel_ext = mapa_pix_ext.get(pix_id_ext)

                    msg_ext = gerar_mensagem_extrato(
                        c["cliente_nome"],
                        data_ref,
                        c,
                        calc,
                        incluir_ultimos=inc_ult,
                        chave_pix=chave_sel_ext,
                    )
                    st.code(msg_ext, language=None)
                    link_ext = gerar_link_whatsapp(c["cliente_telefone"], msg_ext, modo_whatsapp)
                    wx1, wx2 = st.columns([2, 1.3])
                    with wx1:
                        if link_ext:
                            st.link_button("📲 Enviar resumo no WhatsApp", link_ext, use_container_width=True)
                        else:
                            st.caption("Cliente sem telefone cadastrado — copie acima.")
                    with wx2:
                        st.button(
                            "🔁 Novo contrato (mesmo cliente)",
                            key=f"renovar_{c['id']}",
                            on_click=_ir_para_novo_contrato,
                            args=(c["cliente_id"], float(c["taxa_juros"]), c["periodicidade"]),
                            use_container_width=True,
                        )

                with sub2:
                    st.markdown("**Registrar pagamento rápido**")
                    if calc["situacao"] != "quitado":
                        pqa, pqb, pqc = st.columns(3)
                        pqa.button(
                            f"Juro ({fmt_brl(calc['valor_cobranca'])})",
                            key=f"con_juro_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(c["id"], "con", float(calc["valor_cobranca"]), f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"),
                            use_container_width=True,
                        )
                        pqb.button(
                            f"50% ({fmt_brl(float(calc['valor_cobranca'])/2.0)})",
                            key=f"con_meio_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(c["id"], "con", float(calc["valor_cobranca"]) / 2.0, f"Parcial venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"),
                            use_container_width=True,
                        )
                        pqc.button(
                            f"Quitar ({fmt_brl(calc['saldo_devedor'])})",
                            key=f"con_quit_{c['id']}",
                            on_click=_set_prefill_baixa,
                            args=(c["id"], "con", float(calc["saldo_devedor"]), "Quitação integral"),
                            use_container_width=True,
                        )

                    ch_v = f"val_con_{c['id']}"
                    ch_o = f"obs_con_{c['id']}"
                    tok_con_k = f"tok_con_{c['id']}"
                    if ch_v not in st.session_state:
                        dv = float(calc["valor_cobranca"]) if float(calc["valor_cobranca"]) > 0 else max(0.01, float(calc["saldo_devedor"]))
                        st.session_state[ch_v] = max(0.01, round(dv, 2))
                    if ch_o not in st.session_state:
                        st.session_state[ch_o] = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"

                    pb1, pb2, pb3, pb4 = st.columns([1.2, 1.2, 2.1, 1.2])
                    with pb1:
                        dt_pg_c = st.date_input("Data", value=data_ref, format="DD/MM/YYYY", key=f"dt_con_{c['id']}")
                    with pb2:
                        vl_pg_c = st.number_input("Valor (R$)", min_value=0.01, step=10.0, format="%.2f", key=ch_v)
                    with pb3:
                        ob_pg_c = st.text_input("Observação", key=ch_o)
                    with pb4:
                        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                        ok_pg_c = st.button("Registrar baixa", key=f"sub_con_{c['id']}", type="primary", use_container_width=True)

                    _render_preview_alocacao(vl_pg_c, calc["principal_aberto"], calc["juros_aberto"])

                    if ok_pg_c:
                        tok = _req_token(tok_con_k)
                        _registrar_pagamento_e_gerar_comprovante(c, dt_pg_c, vl_pg_c, ob_pg_c, data_ref, tok)
                        _rotacionar_req_token(tok_con_k)
                        st.session_state.pop(ch_v, None)
                        st.session_state.pop(ch_o, None)
                        st.rerun()

                    st.markdown("**Lançar ajuste de saldo (desconto ou acréscimo)**")
                    tok_aj_k = f"tok_aj_{c['id']}"
                    with st.form(f"form_aj_{c['id']}"):
                        aj1, aj2, aj3, aj4, aj5 = st.columns([1.2, 1.2, 1.1, 2.0, 1.1])
                        with aj1:
                            aj_data = st.date_input("Data", value=data_ref, format="DD/MM/YYYY", key=f"aj_dt_{c['id']}")
                        with aj2:
                            aj_tipo = st.selectbox(
                                "Tipo",
                                ["desconto", "acrescimo"],
                                format_func=lambda x: "Desconto (-)" if x == "desconto" else "Acréscimo (+)",
                                key=f"aj_tp_{c['id']}",
                            )
                        with aj3:
                            aj_val = st.number_input("Valor (R$)", min_value=0.01, value=10.0, step=10.0, format="%.2f", key=f"aj_vl_{c['id']}")
                        with aj4:
                            aj_mot = st.text_input("Motivo", placeholder="Ex.: abatimento negociado", key=f"aj_mt_{c['id']}")
                        with aj5:
                            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                            salvar_aj = st.form_submit_button("Aplicar", use_container_width=True)

                    if salvar_aj:
                        tok_aj = _req_token(tok_aj_k)
                        try:
                            with SessionLocal() as db:
                                db.add(
                                    AjusteSaldo(
                                        contrato_id=c["id"],
                                        data_ajuste=aj_data,
                                        tipo=aj_tipo,
                                        valor=arredondar(aj_val),
                                        motivo=aj_mot.strip() or None,
                                        ativo=True,
                                        idempotency_key=tok_aj,
                                        criado_em=utcnow(),
                                    )
                                )
                                registrar_log(
                                    "INFO",
                                    "ajuste_registrado",
                                    f"{aj_tipo} {fmt_brl(aj_val)} | {aj_mot.strip()}",
                                    contrato_id=c["id"],
                                    db=db,
                                )
                                db.commit()
                            _rotacionar_req_token(tok_aj_k)
                            st.success("Ajuste registrado.")
                            st.rerun()
                        except IntegrityError:
                            _rotacionar_req_token(tok_aj_k)
                            st.info("Ajuste já registrado (clique duplo bloqueado).")

                    st.markdown("**Simulador de saldo/quitação em data futura (somente leitura)**")
                    dt_sim_min = max(c["data_inicio"], data_ref)
                    dt_sim = st.date_input(
                        "Simular data de pagamento",
                        value=dt_sim_min + timedelta(days=30),
                        min_value=c["data_inicio"],
                        format="DD/MM/YYYY",
                        key=f"dt_sim_{c['id']}",
                    )
                    calc_sim = calcular_evolucao_saldo(
                        valor_inicial=c["valor_inicial"],
                        taxa_percentual=c["taxa_juros"],
                        data_inicio=c["data_inicio"],
                        periodicidade=c["periodicidade"],
                        pagamentos=c["pagamentos"],
                        data_referencia=dt_sim,
                        ajustes=c["ajustes"],
                    )
                    sm1, sm2, sm3, sm4 = st.columns(4)
                    sm1.metric(f"Saldo projetado ({dt_sim.strftime('%d/%m/%Y')})", fmt_brl(calc_sim["saldo_devedor"]))
                    sm2.metric("Capital aberto", fmt_brl(calc_sim["principal_aberto"]))
                    sm3.metric("Juros abertos até lá", fmt_brl(calc_sim["juros_aberto"]))
                    sm4.metric("Diferença vs hoje", fmt_brl(calc_sim["saldo_devedor"] - calc["saldo_devedor"]))

                with sub3:
                    st.markdown("**Pagamentos lançados**")
                    if not c["pagamentos"]:
                        st.caption("Nenhum pagamento lançado neste contrato.")
                    else:
                        for p in reversed(c["pagamentos"]):
                            with st.form(f"form_ed_pag_{p['id']}"):
                                ep1, ep2, ep3, ep4 = st.columns([1.2, 1.1, 2.1, 1.1])
                                with ep1:
                                    ep_dt = st.date_input("Data", value=p["data"], format="DD/MM/YYYY", key=f"ep_dt_{p['id']}")
                                with ep2:
                                    ep_vl = st.number_input("Valor (R$)", min_value=0.01, value=float(p["valor"]), step=10.0, format="%.2f", key=f"ep_vl_{p['id']}")
                                with ep3:
                                    ep_ob = st.text_input("Observação", value=p["observacao"], key=f"ep_ob_{p['id']}")
                                with ep4:
                                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                                    salvar_ep = st.form_submit_button("Salvar", use_container_width=True)
                            st.caption(
                                f"Alocação atual (Juros primeiro): Juros **{fmt_brl(p['juros_pago'])}** · "
                                f"Capital **{fmt_brl(p['capital_pago'])}**"
                            )
                            if salvar_ep:
                                with SessionLocal() as db:
                                    obj_p = db.query(Pagamento).filter(Pagamento.id == p["id"]).first()
                                    if obj_p:
                                        obj_p.data_pagamento = ep_dt
                                        obj_p.valor = arredondar(ep_vl)
                                        obj_p.observacao = ep_ob.strip() or None
                                        registrar_log(
                                            "INFO",
                                            "pagamento_editado",
                                            f"pag_id={p['id']} | {fmt_brl(ep_vl)} | {ep_dt.isoformat()}",
                                            contrato_id=c["id"],
                                            db=db,
                                        )
                                        db.commit()
                                st.success("Pagamento atualizado.")
                                st.rerun()

                            ex_p1, ex_p2 = st.columns([3.5, 1])
                            conf_p = ex_p1.checkbox(
                                f"Confirmar estorno lógico de {fmt_brl(p['valor'])} ({p['data'].strftime('%d/%m/%Y')})",
                                key=f"cf_pag_{p['id']}",
                            )
                            if ex_p2.button("Estornar", key=f"del_pag_{p['id']}", disabled=not conf_p, use_container_width=True):
                                with SessionLocal() as db:
                                    obj_p = db.query(Pagamento).filter(Pagamento.id == p["id"]).first()
                                    if obj_p:
                                        obj_p.ativo = False
                                        obj_p.excluido_em = utcnow()
                                        registrar_log(
                                            "WARN",
                                            "pagamento_estornado",
                                            f"pag_id={p['id']} | {fmt_brl(p['valor'])} | {p['data'].isoformat()}",
                                            contrato_id=c["id"],
                                            db=db,
                                            podar=True,
                                        )
                                        db.commit()
                                st.rerun()

                    st.divider()
                    st.markdown("**Ajustes lançados**")
                    if not c["ajustes"]:
                        st.caption("Nenhum ajuste lançado neste contrato.")
                    else:
                        for a in reversed(c["ajustes"]):
                            with st.form(f"form_ed_aj_{a['id']}"):
                                ea1, ea2, ea3, ea4, ea5 = st.columns([1.2, 1.2, 1.1, 1.8, 1.0])
                                with ea1:
                                    ea_dt = st.date_input("Data", value=a["data"], format="DD/MM/YYYY", key=f"ea_dt_{a['id']}")
                                with ea2:
                                    idx_t = 0 if a["tipo"] == "desconto" else 1
                                    ea_tp = st.selectbox(
                                        "Tipo",
                                        ["desconto", "acrescimo"],
                                        index=idx_t,
                                        format_func=lambda x: "Desconto (-)" if x == "desconto" else "Acréscimo (+)",
                                        key=f"ea_tp_{a['id']}",
                                    )
                                with ea3:
                                    ea_vl = st.number_input("Valor (R$)", min_value=0.01, value=float(a["valor"]), step=10.0, format="%.2f", key=f"ea_vl_{a['id']}")
                                with ea4:
                                    ea_mt = st.text_input("Motivo", value=a["motivo"], key=f"ea_mt_{a['id']}")
                                with ea5:
                                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                                    salvar_ea = st.form_submit_button("Salvar", use_container_width=True)
                            if salvar_ea:
                                with SessionLocal() as db:
                                    obj_a = db.query(AjusteSaldo).filter(AjusteSaldo.id == a["id"]).first()
                                    if obj_a:
                                        obj_a.data_ajuste = ea_dt
                                        obj_a.tipo = ea_tp
                                        obj_a.valor = arredondar(ea_vl)
                                        obj_a.motivo = ea_mt.strip() or None
                                        registrar_log(
                                            "INFO",
                                            "ajuste_editado",
                                            f"aj_id={a['id']} | {ea_tp} {fmt_brl(ea_vl)}",
                                            contrato_id=c["id"],
                                            db=db,
                                        )
                                        db.commit()
                                st.success("Ajuste atualizado.")
                                st.rerun()

                            ex_a1, ex_a2 = st.columns([3.5, 1])
                            conf_a = ex_a1.checkbox(
                                f"Confirmar exclusão lógica do ajuste ({fmt_brl(a['valor'])} em {a['data'].strftime('%d/%m/%Y')})",
                                key=f"cf_aj_{a['id']}",
                            )
                            if ex_a2.button("Excluir", key=f"del_aj_{a['id']}", disabled=not conf_a, use_container_width=True):
                                with SessionLocal() as db:
                                    obj_a = db.query(AjusteSaldo).filter(AjusteSaldo.id == a["id"]).first()
                                    if obj_a:
                                        obj_a.ativo = False
                                        obj_a.excluido_em = utcnow()
                                        registrar_log(
                                            "WARN",
                                            "ajuste_excluido",
                                            f"aj_id={a['id']} | {a['tipo']} {fmt_brl(a['valor'])}",
                                            contrato_id=c["id"],
                                            db=db,
                                            podar=True,
                                        )
                                        db.commit()
                                st.rerun()

                with sub4:
                    mapa_pix_todos = {k["id"]: k for k in chaves_pix}
                    opcoes_ed_pix = [None] + [
                        k["id"]
                        for k in chaves_pix
                        if k["ativa"] or k["id"] == c["chave_pix_id"]
                    ]
                    idx_ed_pix = (
                        opcoes_ed_pix.index(c["chave_pix_id"])
                        if c["chave_pix_id"] in opcoes_ed_pix
                        else 0
                    )

                    with st.form(f"form_edit_con_{c['id']}"):
                        idx_cli_c = ids_todos_cli.index(c["cliente_id"]) if c["cliente_id"] in ids_todos_cli else 0
                        ed_top1, ed_top2 = st.columns([1.8, 1.8])
                        with ed_top1:
                            ed_cli = st.selectbox(
                                "Cliente vinculado",
                                options=ids_todos_cli,
                                index=idx_cli_c,
                                format_func=lambda cid: f"{mapa_todos_cli[cid]['nome']} — {mapa_todos_cli[cid]['cidade'] or 'sem cidade'}",
                                key=f"ed_cli_{c['id']}",
                            )
                        with ed_top2:
                            ed_pix = st.selectbox(
                                "Chave Pix vinculada (opcional)",
                                options=opcoes_ed_pix,
                                index=idx_ed_pix,
                                format_func=lambda kid: (
                                    "Usar chave padrão do sistema"
                                    if kid is None
                                    else (
                                        f"{mapa_pix_todos[kid]['apelido']}"
                                        f"{' (inativa)' if not mapa_pix_todos[kid]['ativa'] else (' (padrão)' if mapa_pix_todos[kid]['padrao'] else '')}"
                                        f" — {mapa_pix_todos[kid]['chave']}"
                                    )
                                ),
                                key=f"ed_pix_{c['id']}",
                            )
                        ec1, ec2, ec3 = st.columns([2, 1.2, 1.2])
                        with ec1:
                            ed_desc = st.text_input("Referência / descrição", value=c["descricao"], key=f"ed_desc_{c['id']}")
                        with ec2:
                            ed_ini = st.date_input("Data de início", value=c["data_inicio"], format="DD/MM/YYYY", key=f"ed_ini_{c['id']}")
                        with ec3:
                            idx_per = PERIODICIDADES.index(c["periodicidade"]) if c["periodicidade"] in PERIODICIDADES else 0
                            ed_per = st.selectbox("Periodicidade", PERIODICIDADES, index=idx_per, key=f"ed_per_{c['id']}")

                        ec4, ec5, ec6 = st.columns([1.5, 1.5, 1.2])
                        with ec4:
                            ed_val = st.number_input("Valor inicial (R$)", min_value=0.01, value=float(c["valor_inicial"]), step=50.0, format="%.2f", key=f"ed_val_{c['id']}")
                        with ec5:
                            ed_taxa = st.number_input("Taxa (%)", min_value=0.0, value=float(c["taxa_juros"]), step=0.25, format="%.2f", key=f"ed_taxa_{c['id']}")
                        with ec6:
                            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                            salvar_ed = st.form_submit_button("Salvar alterações", use_container_width=True)

                    if salvar_ed:
                        with SessionLocal() as db:
                            obj = db.query(Contrato).filter(Contrato.id == c["id"]).first()
                            if obj:
                                obj.cliente_id = ed_cli
                                obj.chave_pix_id = ed_pix
                                obj.descricao = ed_desc.strip() or None
                                obj.data_inicio = ed_ini
                                obj.valor_inicial = arredondar(ed_val)
                                obj.taxa_juros = Decimal(str(round(ed_taxa, 4)))
                                obj.periodicidade = ed_per
                                registrar_log(
                                    "INFO",
                                    "contrato_editado",
                                    f"valor={fmt_brl(ed_val)} | taxa={ed_taxa:.2f}% | {ed_per}",
                                    contrato_id=c["id"],
                                    db=db,
                                )
                                db.commit()
                        st.session_state.pop(f"pix_cob_{c['id']}", None)
                        st.session_state.pop(f"pix_ext_{c['id']}", None)
                        st.success("Contrato atualizado.")
                        st.rerun()

                    st.divider()
                    dc1, dc2 = st.columns([3, 1.2])
                    conf_con = dc1.checkbox(
                        f"Confirmar exclusão lógica do contrato #{c['id']} (fica registrado para auditoria)",
                        key=f"cf_con_{c['id']}",
                    )
                    if dc2.button("Excluir contrato", key=f"del_con_{c['id']}", disabled=not conf_con, use_container_width=True):
                        with SessionLocal() as db:
                            obj_c = db.query(Contrato).filter(Contrato.id == c["id"]).first()
                            if obj_c:
                                obj_c.ativo = False
                                obj_c.excluido_em = utcnow()
                                registrar_log(
                                    "WARN",
                                    "contrato_excluido",
                                    f"cliente={c['cliente_nome']} | saldo={fmt_brl(calc['saldo_devedor'])}",
                                    contrato_id=c["id"],
                                    db=db,
                                    podar=True,
                                )
                                db.commit()
                        st.rerun()


# ------------------------------------------------------------------------------
# ABA 4: CLIENTES
# ------------------------------------------------------------------------------
elif aba == "Clientes":
    busca_cli_pre = st.session_state.pop("busca_cli_ir", None)
    if busca_cli_pre is not None:
        st.session_state["busca_cli"] = busca_cli_pre

    if st.session_state.get("filtro_cid_cli") not in opcoes_cid:
        st.session_state["filtro_cid_cli"] = "Todas"

    stats_cli: dict[int, dict] = {}
    for cli in clientes:
        stats_cli[cli["id"]] = {
            "qtd_total": 0,
            "qtd_ativos": 0,
            "qtd_vencidos": 0,
            "max_atraso": 0,
            "liberado": Decimal("0.00"),
            "pago": Decimal("0.00"),
            "saldo": Decimal("0.00"),
            "juros_pendentes": Decimal("0.00"),
            "prox_venc": None,
            "contratos": [],
        }
    for c in contratos:
        sc = stats_cli[c["cliente_id"]]
        sc["qtd_total"] += 1
        sc["liberado"] += c["valor_inicial"]
        sc["pago"] += c["calc"]["total_pago"]
        sc["contratos"].append(c)
        if c["calc"]["situacao"] != "quitado":
            sc["qtd_ativos"] += 1
            sc["saldo"] += c["calc"]["saldo_devedor"]
            sc["juros_pendentes"] += c["calc"]["valor_cobranca"]
            if c["calc"]["situacao"] == "vencido":
                sc["qtd_vencidos"] += 1
                sc["max_atraso"] = max(sc["max_atraso"], c["calc"]["dias_atraso"])
            if sc["prox_venc"] is None or c["calc"]["data_cobranca"] < sc["prox_venc"]:
                sc["prox_venc"] = c["calc"]["data_cobranca"]

    qtd_com_aberto = sum(1 for s in stats_cli.values() if s["qtd_ativos"] > 0)
    qtd_com_atraso = sum(1 for s in stats_cli.values() if s["qtd_vencidos"] > 0)
    qtd_sem_tel = sum(1 for cli in clientes if not cli["telefone"].strip())

    ck1, ck2, ck3, ck4 = st.columns(4)
    ck1.metric("Total de clientes", len(clientes))
    ck2.metric("Com contrato ativo", qtd_com_aberto)
    ck3.metric("Com atraso", qtd_com_atraso)
    ck4.metric("Sem telefone", qtd_sem_tel)

    recem = st.session_state.pop("cliente_recem_criado", None)
    if recem:
        rc1, rc2 = st.columns([3, 1.5])
        rc1.success(f"Cliente **{recem['nome']}** cadastrado com sucesso!")
        rc2.button(
            "➕ Criar contrato para ele",
            key="atalho_novo_con_recem",
            on_click=_ir_para_novo_contrato,
            args=(recem["id"],),
            use_container_width=True,
        )

    with st.expander("➕ Cadastrar novo cliente", expanded=(len(clientes) == 0)):
        with st.form("form_novo_cli", clear_on_submit=False):
            nc1, nc2 = st.columns(2)
            with nc1:
                n_nome = st.text_input("Nome completo *", key="n_cli_nome")
                n_tel = st.text_input("Telefone / WhatsApp", placeholder="Ex.: 88999990000", key="n_cli_tel")
                n_cidade = st.text_input("Cidade", placeholder="Ex.: Fortaleza", key="n_cli_cid")
            with nc2:
                n_doc = st.text_input("CPF / CNPJ (opcional)", key="n_cli_doc")
                n_email = st.text_input("E-mail (opcional)", key="n_cli_email")
                n_rua = st.text_input("Rua", placeholder="Ex.: Rua das Flores, 120", key="n_cli_rua")
            salvar_cli = st.form_submit_button("Cadastrar cliente", use_container_width=True)

        if salvar_cli:
            if not n_nome.strip():
                st.warning("Informe o nome do cliente.")
            else:
                doc_dig = somente_digitos(n_doc)
                dup = None
                if doc_dig:
                    for existing in clientes:
                        if somente_digitos(existing["cpf_cnpj"]) == doc_dig:
                            dup = existing
                            break
                if dup:
                    st.warning(f"Já existe um cliente cadastrado com esse CPF/CNPJ: **{dup['nome']}**.")
                else:
                    with SessionLocal() as db:
                        novo_cli = Cliente(
                            nome=n_nome.strip(),
                            cpf_cnpj=n_doc.strip() or None,
                            telefone=n_tel.strip() or None,
                            email=n_email.strip() or None,
                            cidade=n_cidade.strip() or None,
                            rua=n_rua.strip() or None,
                            ativo=True,
                        )
                        db.add(novo_cli)
                        db.flush()
                        registrar_log("INFO", "cliente_criado", f"cli_id={novo_cli.id} | {novo_cli.nome}", db=db)
                        db.commit()
                        db.refresh(novo_cli)
                    st.session_state["cliente_recem_criado"] = {"id": novo_cli.id, "nome": novo_cli.nome}
                    for k_limp in ("n_cli_nome", "n_cli_tel", "n_cli_cid", "n_cli_doc", "n_cli_email", "n_cli_rua"):
                        st.session_state.pop(k_limp, None)
                    st.rerun()

    cl1, cl2, cl3 = st.columns([2.2, 1.3, 1.4])
    with cl1:
        busca_cli = st.text_input(
            "Pesquisar cliente",
            placeholder="Nome, CPF/CNPJ, telefone, e-mail, cidade ou rua...",
            key="busca_cli",
        ).strip()
    with cl2:
        filtro_cid_cli = st.selectbox("Cidade", opcoes_cid, key="filtro_cid_cli")
    with cl3:
        filtro_sit_cli = st.selectbox(
            "Situação da carteira",
            ["Todos", "Com contrato ativo", "Com atraso", "Só quitados", "Sem contratos"],
            key="filtro_sit_cli",
        )

    cl4, cl5, cl6 = st.columns([1.8, 1.5, 0.9])
    with cl4:
        ordem_cli = st.selectbox(
            "Ordenar por",
            ["Nome (A–Z)", "Maior saldo devedor", "Maior atraso", "Cidade / Rua", "Mais contratos ativos"],
            key="ordem_cli",
        )
    with cl5:
        visao_cli = st.radio("Visualização", ["Cards", "Tabela"], horizontal=True, key="visao_cli")
    with cl6:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        st.button("Limpar", key="limpar_cli", on_click=_limpar_filtros_cli, use_container_width=True)

    cli_filtrados = [cli for cli in clientes if _match_cidade(cli["cidade"], filtro_cid_cli)]
    if busca_cli:
        cli_filtrados = [
            cli
            for cli in cli_filtrados
            if match_texto(
                busca_cli,
                [cli["nome"], cli["cpf_cnpj"], cli["telefone"], cli["email"], cli["cidade"], cli["rua"]],
            )
        ]

    if filtro_sit_cli == "Com contrato ativo":
        cli_filtrados = [cli for cli in cli_filtrados if stats_cli[cli["id"]]["qtd_ativos"] > 0]
    elif filtro_sit_cli == "Com atraso":
        cli_filtrados = [cli for cli in cli_filtrados if stats_cli[cli["id"]]["qtd_vencidos"] > 0]
    elif filtro_sit_cli == "Só quitados":
        cli_filtrados = [cli for cli in cli_filtrados if stats_cli[cli["id"]]["qtd_total"] > 0 and stats_cli[cli["id"]]["qtd_ativos"] == 0]
    elif filtro_sit_cli == "Sem contratos":
        cli_filtrados = [cli for cli in cli_filtrados if stats_cli[cli["id"]]["qtd_total"] == 0]

    if ordem_cli == "Nome (A–Z)":
        cli_filtrados = sorted(cli_filtrados, key=lambda x: norm_busca(x["nome"]))
    elif ordem_cli == "Maior saldo devedor":
        cli_filtrados = sorted(cli_filtrados, key=lambda x: (-float(stats_cli[x["id"]]["saldo"]), norm_busca(x["nome"])))
    elif ordem_cli == "Maior atraso":
        cli_filtrados = sorted(cli_filtrados, key=lambda x: (-stats_cli[x["id"]]["max_atraso"], -float(stats_cli[x["id"]]["saldo"])))
    elif ordem_cli == "Cidade / Rua":
        cli_filtrados = sorted(cli_filtrados, key=lambda x: (norm_busca(x["cidade"]) or "zzz", norm_busca(x["rua"]) or "zzz", norm_busca(x["nome"])))
    else:
        cli_filtrados = sorted(cli_filtrados, key=lambda x: (-stats_cli[x["id"]]["qtd_ativos"], -float(stats_cli[x["id"]]["saldo"])))

    st.markdown(
        f"<div class='info-strip'>Exibindo <b>{len(cli_filtrados)}</b> cliente(s) · "
        f"Saldo total somado no filtro: <b>{fmt_brl(sum(stats_cli[x['id']]['saldo'] for x in cli_filtrados))}</b></div>",
        unsafe_allow_html=True,
    )

    if not cli_filtrados:
        st.info("Nenhum cliente encontrado para esse filtro.")
    elif visao_cli == "Tabela":
        df_cli_tbl = pd.DataFrame(
            [
                {
                    "Nome": cli["nome"],
                    "Telefone": cli["telefone"] or "—",
                    "Cidade": cli["cidade"] or "—",
                    "Rua": cli["rua"] or "—",
                    "CPF/CNPJ": cli["cpf_cnpj"] or "—",
                    "E-mail": cli["email"] or "—",
                    "Ativos": stats_cli[cli["id"]]["qtd_ativos"],
                    "Vencidos": stats_cli[cli["id"]]["qtd_vencidos"],
                    "Atraso máx (d)": stats_cli[cli["id"]]["max_atraso"],
                    "Saldo (R$)": float(stats_cli[cli["id"]]["saldo"]),
                    "Próx. venc.": stats_cli[cli["id"]]["prox_venc"].strftime("%d/%m/%Y") if stats_cli[cli["id"]]["prox_venc"] else "—",
                }
                for cli in cli_filtrados
            ]
        )
        st.dataframe(
            df_cli_tbl,
            hide_index=True,
            use_container_width=True,
            column_config={"Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f")},
        )
        st.caption("Mude para **Cards** acima para editar dados, cobrar ou abrir os contratos.")
    else:
        for cli in cli_filtrados:
            s = stats_cli[cli["id"]]
            tag = "🔴 " if s["qtd_vencidos"] > 0 else ("🟢 " if s["qtd_ativos"] > 0 else "👤 ")
            cid_label = f" · {cli['cidade']}" if cli["cidade"] else ""
            tel_label = cli["telefone"] or "sem tel."
            titulo = f"{tag}{cli['nome']}{cid_label} | {tel_label} | Ativos: {s['qtd_ativos']} | Saldo: {fmt_brl(s['saldo'])}"

            with st.expander(titulo, expanded=False):
                sm1, sm2, sm3, sm4 = st.columns(4)
                sm1.metric("Total liberado", fmt_brl(s["liberado"]))
                sm2.metric("Total pago", fmt_brl(s["pago"]))
                sm3.metric("Saldo em aberto", fmt_brl(s["saldo"]))
                sm4.metric("Em atraso", f"{s['qtd_vencidos']} ({s['max_atraso']}d)" if s["qtd_vencidos"] else "0")

                st.caption(f"📍 **Endereço:** {fmt_endereco(cli['cidade'], cli['rua'])}")

                abertos_cli = [x for x in s["contratos"] if x["calc"]["situacao"] != "quitado"]
                bc1, bc2, bc3 = st.columns(3)
                bc1.button(
                    "➕ Novo contrato",
                    key=f"go_new_{cli['id']}",
                    on_click=_ir_para_novo_contrato,
                    args=(cli["id"],),
                    use_container_width=True,
                )
                bc2.button(
                    "📄 Contratos e extratos",
                    key=f"go_ext_{cli['id']}",
                    on_click=_ir_para_contratos_cliente,
                    args=(cli["id"], None),
                    use_container_width=True,
                )
                with bc3:
                    if abertos_cli and cli["telefone"]:
                        msg_cons = gerar_mensagem_consolidada_cliente(
                            cli["nome"],
                            data_ref,
                            abertos_cli,
                            chave_pix=chave_pix_padrao,
                        )
                        lk_cons = gerar_link_whatsapp(cli["telefone"], msg_cons, modo_whatsapp)
                        st.link_button("📲 Posição consolidada", lk_cons, use_container_width=True)
                    else:
                        st.caption("Sem contrato ativo ou telefone")

                if s["contratos"]:
                    df_mini = pd.DataFrame(
                        [
                            {
                                "#ID": x["id"],
                                "Situação": _badge_situacao(x["calc"]),
                                "Referência": x["descricao"] or "—",
                                "Início": x["data_inicio"].strftime("%d/%m/%Y"),
                                "Saldo (R$)": float(x["calc"]["saldo_devedor"]),
                                "Próx. venc.": "—" if x["calc"]["situacao"] == "quitado" else x["calc"]["data_cobranca"].strftime("%d/%m/%Y"),
                            }
                            for x in s["contratos"]
                        ]
                    )
                    st.dataframe(
                        df_mini,
                        hide_index=True,
                        use_container_width=True,
                        column_config={"Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f")},
                    )

                with st.form(f"form_ed_cli_{cli['id']}"):
                    ec1, ec2 = st.columns(2)
                    with ec1:
                        e_nome = st.text_input("Nome *", value=cli["nome"], key=f"cl_nm_{cli['id']}")
                        e_tel = st.text_input("Telefone / WhatsApp", value=cli["telefone"], key=f"cl_tl_{cli['id']}")
                        e_cid = st.text_input("Cidade", value=cli["cidade"], key=f"cl_cd_{cli['id']}")
                    with ec2:
                        e_doc = st.text_input("CPF / CNPJ", value=cli["cpf_cnpj"], key=f"cl_dc_{cli['id']}")
                        e_email = st.text_input("E-mail", value=cli["email"], key=f"cl_em_{cli['id']}")
                        e_rua = st.text_input("Rua", value=cli["rua"], key=f"cl_ru_{cli['id']}")
                    ok_ed_cli = st.form_submit_button("Salvar alterações do cliente", use_container_width=True)

                if ok_ed_cli:
                    if not e_nome.strip():
                        st.warning("O nome não pode ficar vazio.")
                    else:
                        with SessionLocal() as db:
                            obj_cli = db.query(Cliente).filter(Cliente.id == cli["id"]).first()
                            if obj_cli:
                                obj_cli.nome = e_nome.strip()
                                obj_cli.telefone = e_tel.strip() or None
                                obj_cli.cpf_cnpj = e_doc.strip() or None
                                obj_cli.email = e_email.strip() or None
                                obj_cli.cidade = e_cid.strip() or None
                                obj_cli.rua = e_rua.strip() or None
                                registrar_log("INFO", "cliente_editado", f"cli_id={cli['id']} | {e_nome.strip()}", db=db)
                                db.commit()
                        st.success("Dados atualizados.")
                        st.rerun()

                if s["qtd_total"] > 0:
                    st.caption(f"Possui {s['qtd_total']} contrato(s) ativo(s). Exclua os contratos antes de remover o cadastro.")
                else:
                    ex1, ex2 = st.columns([3, 1])
                    conf_cli = ex1.checkbox("Confirmar exclusão lógica deste cliente", key=f"cf_cli_{cli['id']}")
                    if ex2.button("Excluir", key=f"del_cli_{cli['id']}", disabled=not conf_cli, use_container_width=True):
                        with SessionLocal() as db:
                            obj_cli = db.query(Cliente).filter(Cliente.id == cli["id"]).first()
                            if obj_cli:
                                obj_cli.ativo = False
                                obj_cli.excluido_em = utcnow()
                                registrar_log("WARN", "cliente_excluido", f"cli_id={cli['id']} | {cli['nome']}", db=db, podar=True)
                                db.commit()
                        st.rerun()


# ------------------------------------------------------------------------------
# ABA 5: NOVO CONTRATO (COM PRÉVIA AO VIVO E IDEMPOTÊNCIA)
# ------------------------------------------------------------------------------
elif aba == "Novo Contrato":
    info_zap = st.session_state.get("ultimo_contrato_zap")
    if info_zap:
        st.success("Contrato registrado! Mensagem pronta para enviar pelo WhatsApp:")
        st.code(info_zap["mensagem"], language=None)
        link_novo = gerar_link_whatsapp(info_zap["telefone"], info_zap["mensagem"], modo_whatsapp)
        z1, z2, z3 = st.columns([2, 1.2, 1])
        with z1:
            if link_novo:
                st.link_button("📲 Enviar confirmação no WhatsApp", link_novo, use_container_width=True)
            else:
                st.info("Cliente sem telefone cadastrado — copie o texto acima.")
        with z2:
            if st.button("Ir para Cobranças", key="ir_cob_pos_novo", use_container_width=True):
                st.session_state.pop("ultimo_contrato_zap", None)
                st.session_state["ir_para_aba"] = "Cobranças"
                st.rerun()
        with z3:
            if st.button("Fechar aviso", key="fechar_novo_zap", use_container_width=True):
                st.session_state.pop("ultimo_contrato_zap", None)
                st.rerun()
        st.divider()

    if not clientes:
        st.info("Cadastre um cliente primeiro na aba **Clientes**.")
        st.button("Ir para Clientes", on_click=lambda: st.session_state.update({"ir_para_aba": "Clientes"}))
    else:
        mapa_cli = {c["id"]: c for c in clientes}
        ids_cli = list(mapa_cli.keys())
        ver = st.session_state.get("novo_con_ver", 0)
        pre_cli = st.session_state.pop("preselecao_cliente_novo", None)
        pre_taxa = st.session_state.pop("preselecao_taxa_nova", None)
        pre_per = st.session_state.pop("preselecao_per_nova", None)

        idx_cli = ids_cli.index(pre_cli) if pre_cli in ids_cli else 0
        default_taxa = float(pre_taxa) if pre_taxa is not None else 5.0
        idx_per = PERIODICIDADES.index(pre_per) if pre_per in PERIODICIDADES else 0

        f1, f2 = st.columns([2.2, 1.5])
        with f1:
            cid_sel = st.selectbox(
                "Cliente *",
                options=ids_cli,
                index=idx_cli,
                format_func=lambda cid: (
                    f"{mapa_cli[cid]['nome']}"
                    + (f" — {mapa_cli[cid]['cidade']}" if mapa_cli[cid]["cidade"] else "")
                    + (f" ({mapa_cli[cid]['cpf_cnpj']})" if mapa_cli[cid]["cpf_cnpj"] else "")
                ),
                key=f"nc_cli_{ver}",
            )
        with f2:
            desc_novo = st.text_input("Referência (opcional)", placeholder="Ex.: Acordo dezembro", key=f"nc_desc_{ver}")

        f3, f4, f5, f6 = st.columns(4)
        with f3:
            dt_ini_novo = st.date_input("Data de início", value=hoje, format="DD/MM/YYYY", key=f"nc_dt_{ver}")
        with f4:
            val_ini_novo = st.number_input("Valor liberado (R$)", min_value=0.01, value=1000.0, step=100.0, format="%.2f", key=f"nc_val_{ver}")
        with f5:
            taxa_nova = st.number_input("Taxa de juros (%)", min_value=0.0, value=default_taxa, step=0.25, format="%.2f", key=f"nc_tax_{ver}")
        with f6:
            per_nova = st.selectbox("Periodicidade", PERIODICIDADES, index=idx_per, key=f"nc_per_{ver}")

        chave_pix_novo_id = None
        if chaves_ativas:
            mapa_pix_novo = {k["id"]: k for k in chaves_ativas}
            opcoes_pix_novo = [None] + list(mapa_pix_novo.keys())
            chave_pix_novo_id = st.selectbox(
                "Chave Pix vinculada a este contrato (opcional)",
                options=opcoes_pix_novo,
                index=0,
                format_func=lambda kid: (
                    "Usar chave padrão do sistema"
                    if kid is None
                    else (
                        f"{mapa_pix_novo[kid]['apelido']}"
                        f"{' (padrão)' if mapa_pix_novo[kid]['padrao'] else ''}"
                        f" — {ROTULOS_TIPO_PIX.get(mapa_pix_novo[kid]['tipo'], mapa_pix_novo[kid]['tipo'])}: "
                        f"{mapa_pix_novo[kid]['chave']}"
                    )
                ),
                key=f"nc_pix_{ver}",
            )

        val_dec = arredondar(val_ini_novo)
        taxa_dec = Decimal(str(round(taxa_nova, 4)))
        cli_obj = mapa_cli[cid_sel]
        calc_prev = calcular_evolucao_saldo(
            valor_inicial=val_dec,
            taxa_percentual=taxa_dec,
            data_inicio=dt_ini_novo,
            periodicidade=per_nova,
            pagamentos=[],
            data_referencia=dt_ini_novo,
            ajustes=[],
        )
        msg_prev = gerar_mensagem_novo_contrato(
            nome_cliente=cli_obj["nome"],
            valor_inicial=val_dec,
            taxa_percentual=taxa_dec,
            periodicidade=per_nova,
            data_inicio=dt_ini_novo,
            primeiro_vencimento=calc_prev["proxima_capitalizacao"],
            juro_primeiro_periodo=calc_prev["juro_proximo_periodo"],
            descricao=desc_novo.strip(),
        )

        st.markdown("**Prévia antes de registrar**")
        pv1, pv2, pv3 = st.columns(3)
        pv1.metric("1º vencimento", calc_prev["proxima_capitalizacao"].strftime("%d/%m/%Y"))
        pv2.metric("Juro previsto (1º período)", fmt_brl(calc_prev["juro_proximo_periodo"]))
        d2 = avancar_data(dt_ini_novo, per_nova, 2).strftime("%d/%m/%Y")
        d3 = avancar_data(dt_ini_novo, per_nova, 3).strftime("%d/%m/%Y")
        pv3.metric("Próximos ciclos", f"{d2} · {d3}")

        st.caption("Prévia da mensagem do WhatsApp:")
        st.code(msg_prev, language=None)

        btn_c1, btn_c2 = st.columns([2, 1])
        with btn_c1:
            criar_btn = st.button("Registrar contrato", type="primary", use_container_width=True)
        with btn_c2:
            st.button(
                "➕ Cadastrar outro cliente",
                key="nc_go_cli",
                on_click=lambda: st.session_state.update({"ir_para_aba": "Clientes"}),
                use_container_width=True,
            )

        if criar_btn:
            tok_nc_k = f"tok_nc_{ver}"
            tok_nc = _req_token(tok_nc_k)
            try:
                with SessionLocal() as db:
                    novo = Contrato(
                        cliente_id=cid_sel,
                        chave_pix_id=chave_pix_novo_id,
                        descricao=desc_novo.strip() or None,
                        data_inicio=dt_ini_novo,
                        valor_inicial=val_dec,
                        taxa_juros=taxa_dec,
                        periodicidade=per_nova,
                        ativo=True,
                        idempotency_key=tok_nc,
                        criado_em=utcnow(),
                    )
                    db.add(novo)
                    db.flush()
                    registrar_log(
                        "INFO",
                        "contrato_criado",
                        f"{cli_obj['nome']} | {fmt_brl(val_dec)} | {taxa_dec:.2f}% {per_nova}",
                        contrato_id=novo.id,
                        db=db,
                    )
                    db.commit()
                    db.refresh(novo)
                _rotacionar_req_token(tok_nc_k)
                st.session_state["ultimo_contrato_zap"] = {
                    "telefone": cli_obj["telefone"],
                    "mensagem": msg_prev,
                }
                st.session_state["novo_con_ver"] = ver + 1
                st.rerun()
            except IntegrityError:
                _rotacionar_req_token(tok_nc_k)
                st.info("Contrato já registrado (clique duplo bloqueado).")


# ------------------------------------------------------------------------------
# ABA 6: CHAVES PIX
# ------------------------------------------------------------------------------
elif aba == "Chaves Pix":
    flash_pix = st.session_state.pop("pix_flash", None)
    if flash_pix:
        st.success(flash_pix)

    vinculos_por_chave: dict[int, int] = {}
    for c in contratos:
        cid_p = c.get("chave_pix_id")
        if cid_p:
            vinculos_por_chave[cid_p] = vinculos_por_chave.get(cid_p, 0) + 1

    pk1, pk2, pk3, pk4 = st.columns(4)
    pk1.metric("Chaves cadastradas", len(chaves_pix))
    pk2.metric("Chaves ativas", len(chaves_ativas))
    pk3.metric("Chave padrão", chave_pix_padrao["apelido"] if chave_pix_padrao else "Nenhuma")
    pk4.metric("Contratos c/ chave própria", sum(vinculos_por_chave.values()))

    pix_form_ver = st.session_state.get("pix_form_ver", 0)
    with st.expander("➕ Cadastrar nova chave Pix", expanded=(len(chaves_pix) == 0)):
        with st.form(f"form_nova_chave_pix_{pix_form_ver}"):
            np1, np2 = st.columns(2)
            with np1:
                n_apelido = st.text_input("Apelido da conta *", placeholder="Ex.: Itaú - Principal", key=f"np_apel_{pix_form_ver}")
                n_tipo = st.selectbox(
                    "Tipo da chave *",
                    options=TIPOS_CHAVE_PIX,
                    format_func=lambda t: ROTULOS_TIPO_PIX[t],
                    key=f"np_tipo_{pix_form_ver}",
                )
                n_chave = st.text_input("Chave Pix *", placeholder="Ex.: 000.000.000-00, 88999990000, email@...", key=f"np_chv_{pix_form_ver}")
            with np2:
                n_titular = st.text_input("Nome do favorecido *", placeholder="Nome exibido para o cliente", key=f"np_tit_{pix_form_ver}")
                n_banco = st.text_input("Banco / instituição (opcional)", placeholder="Ex.: Itaú, Nubank, Banco do Brasil", key=f"np_bco_{pix_form_ver}")
                n_padrao = st.checkbox("Definir como chave padrão das cobranças", value=(len(chaves_ativas) == 0), key=f"np_pad_{pix_form_ver}")
            salvar_pix = st.form_submit_button("Cadastrar chave Pix", use_container_width=True)

        if salvar_pix:
            ok_pix, erro_pix = validar_chave_pix(n_tipo, n_chave)
            if not n_apelido.strip() or not n_titular.strip():
                st.warning("Preencha o apelido da conta e o nome do favorecido.")
            elif not ok_pix:
                st.warning(erro_pix)
            else:
                chave_norm = normalizar_chave_pix(n_tipo, n_chave)
                dup_pix = next((k for k in chaves_pix if k["tipo"] == n_tipo and k["chave"] == chave_norm), None)
                if dup_pix:
                    st.warning(f"Essa chave já está cadastrada como **{dup_pix['apelido']}**.")
                else:
                    marcar_padrao = n_padrao or (len(chaves_ativas) == 0)
                    with SessionLocal() as db:
                        if marcar_padrao:
                            db.query(ChavePix).update({ChavePix.padrao: False})
                        db.add(
                            ChavePix(
                                apelido=n_apelido.strip(),
                                tipo=n_tipo,
                                chave=chave_norm,
                                titular=n_titular.strip(),
                                banco=n_banco.strip() or None,
                                padrao=marcar_padrao,
                                ativa=True,
                            )
                        )
                        registrar_log("INFO", "pix_criada", f"{n_apelido.strip()} ({n_tipo})", db=db)
                        db.commit()
                    _limpar_cache_pix_ui()
                    st.session_state["pix_form_ver"] = pix_form_ver + 1
                    st.session_state["pix_flash"] = f"Chave **{n_apelido.strip()}** cadastrada!"
                    st.rerun()

    if not chaves_pix:
        st.info("Nenhuma chave Pix cadastrada ainda.")
    else:
        for k in chaves_pix:
            rotulo = ROTULOS_TIPO_PIX.get(k["tipo"], k["tipo"])
            tag = "⭐ " if k["padrao"] else ("🟢 " if k["ativa"] else "⚪ ")
            status_txt = "Padrão" if k["padrao"] else ("Ativa" if k["ativa"] else "Inativa")
            qtd_vinc = vinculos_por_chave.get(k["id"], 0)
            vinc_txt = f" · {qtd_vinc} contrato(s)" if qtd_vinc else ""
            titulo = f"{tag}{k['apelido']} ({status_txt}) | {rotulo}: {k['chave']}{vinc_txt}"

            with st.expander(titulo, expanded=False):
                st.caption("Copiar apenas a chave:")
                st.code(k["chave"], language=None)
                info_linha = f"**Favorecido:** {k['titular']}"
                if k["banco"]:
                    info_linha += f"  |  **Banco:** {k['banco']}"
                st.markdown(info_linha)

                ba1, ba2 = st.columns(2)
                with ba1:
                    if not k["padrao"]:
                        if st.button("⭐ Definir como padrão", key=f"pix_set_pad_{k['id']}", use_container_width=True):
                            with SessionLocal() as db:
                                db.query(ChavePix).update({ChavePix.padrao: False})
                                obj = db.query(ChavePix).filter(ChavePix.id == k["id"]).first()
                                if obj:
                                    obj.padrao = True
                                    obj.ativa = True
                                registrar_log("INFO", "pix_padrao", f"{k['apelido']}", db=db)
                                db.commit()
                            _limpar_cache_pix_ui()
                            st.session_state["pix_flash"] = f"**{k['apelido']}** definida como padrão."
                            st.rerun()
                with ba2:
                    rot_status = "Desativar chave" if k["ativa"] else "Reativar chave"
                    if st.button(rot_status, key=f"pix_tog_{k['id']}", use_container_width=True):
                        with SessionLocal() as db:
                            obj = db.query(ChavePix).filter(ChavePix.id == k["id"]).first()
                            if obj:
                                obj.ativa = not k["ativa"]
                                if not obj.ativa:
                                    obj.padrao = False
                                registrar_log("INFO", "pix_toggle", f"{k['apelido']} -> ativa={obj.ativa}", db=db)
                                db.commit()
                        _limpar_cache_pix_ui()
                        st.rerun()

                with st.form(f"form_ed_pix_{k['id']}"):
                    ep1, ep2 = st.columns(2)
                    with ep1:
                        e_ap = st.text_input("Apelido *", value=k["apelido"], key=f"ep_ap_{k['id']}")
                        idx_tp = TIPOS_CHAVE_PIX.index(k["tipo"]) if k["tipo"] in TIPOS_CHAVE_PIX else 0
                        e_tp = st.selectbox(
                            "Tipo *",
                            options=TIPOS_CHAVE_PIX,
                            index=idx_tp,
                            format_func=lambda t: ROTULOS_TIPO_PIX[t],
                            key=f"ep_tp_{k['id']}",
                        )
                        e_ch = st.text_input("Chave Pix *", value=k["chave"], key=f"ep_ch_{k['id']}")
                    with ep2:
                        e_tit = st.text_input("Favorecido *", value=k["titular"], key=f"ep_tit_{k['id']}")
                        e_bco = st.text_input("Banco (opcional)", value=k["banco"], key=f"ep_bco_{k['id']}")
                    salvar_ed_pix = st.form_submit_button("Salvar alterações da chave", use_container_width=True)

                if salvar_ed_pix:
                    ok_ed, erro_ed = validar_chave_pix(e_tp, e_ch)
                    if not e_ap.strip() or not e_tit.strip():
                        st.warning("Apelido e favorecido não podem ficar vazios.")
                    elif not ok_ed:
                        st.warning(erro_ed)
                    else:
                        chave_ed_norm = normalizar_chave_pix(e_tp, e_ch)
                        dup_ed = next(
                            (
                                other
                                for other in chaves_pix
                                if other["id"] != k["id"] and other["tipo"] == e_tp and other["chave"] == chave_ed_norm
                            ),
                            None,
                        )
                        if dup_ed:
                            st.warning(f"Essa chave já pertence ao cadastro **{dup_ed['apelido']}**.")
                        else:
                            with SessionLocal() as db:
                                obj = db.query(ChavePix).filter(ChavePix.id == k["id"]).first()
                                if obj:
                                    obj.apelido = e_ap.strip()
                                    obj.tipo = e_tp
                                    obj.chave = chave_ed_norm
                                    obj.titular = e_tit.strip()
                                    obj.banco = e_bco.strip() or None
                                    registrar_log("INFO", "pix_editada", f"{e_ap.strip()}", db=db)
                                    db.commit()
                            _limpar_cache_pix_ui()
                            st.session_state["pix_flash"] = f"Chave **{e_ap.strip()}** atualizada."
                            st.rerun()

                st.divider()
                dx1, dx2 = st.columns([3, 1.2])
                aviso_vinc = f" ({qtd_vinc} contrato(s) voltarão a usar a chave padrão)" if qtd_vinc else ""
                conf_pix = dx1.checkbox(f"Confirmar exclusão desta chave{aviso_vinc}", key=f"cf_pix_{k['id']}")
                if dx2.button("Excluir chave", key=f"del_pix_{k['id']}", disabled=not conf_pix, use_container_width=True):
                    with SessionLocal() as db:
                        db.query(Contrato).filter(Contrato.chave_pix_id == k["id"]).update({Contrato.chave_pix_id: None})
                        obj = db.query(ChavePix).filter(ChavePix.id == k["id"]).first()
                        if obj:
                            db.delete(obj)
                        registrar_log("WARN", "pix_excluida", f"{k['apelido']}", db=db, podar=True)
                        db.commit()
                    _limpar_cache_pix_ui()
                    st.session_state["pix_flash"] = f"Chave **{k['apelido']}** excluída."
                    st.rerun()


# ABA 7: BI (REFATORADA — FOTO x FILME + DECIMAL + JUROS PRIMEIRO + PLOTLY 2x2)
# ------------------------------------------------------------------------------
def _bi_para_date(val) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    return hoje_brasil()


def _bi_to_decimal(val) -> Decimal:
    if isinstance(val, Decimal):
        return val
    if val is None or val == "":
        return Decimal("0.00")
    return Decimal(str(val))


def _bi_float(val) -> float:
    return float(arredondar(_bi_to_decimal(val)))


def _bi_to_excel_bytes(
    df: pd.DataFrame,
    nome_aba: str = "Dados",
    colunas_brl: list[str] | None = None,
    colunas_pct: list[str] | None = None,
    colunas_int: list[str] | None = None,
) -> bytes:
    """Exporta DataFrame para Excel (.xlsx) com tipos numéricos reais e formatação openpyxl."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    sheet_name = re.sub(r"[\\/*?:\[\]]", "_", nome_aba).strip()[:31] or "Dados"
    df_xlsx = df.copy()
    set_brl = set(colunas_brl or [])
    set_pct = set(colunas_pct or [])
    set_int = set(colunas_int or [])

    for col in set_pct:
        if col in df_xlsx.columns:
            df_xlsx[col] = pd.to_numeric(df_xlsx[col], errors="coerce") / 100.0

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_xlsx.to_excel(writer, index=False, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]

        header_fill = PatternFill(fill_type="solid", start_color="0F4C5C", end_color="0F4C5C")
        header_font = Font(bold=True, color="FFFFFF")
        zebra_fill = PatternFill(fill_type="solid", start_color="F8FAFC", end_color="F8FAFC")
        thin_side = Side(style="thin", color="CBD5E1")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        n_rows = len(df_xlsx) + 1
        n_cols = len(df_xlsx.columns)

        for c_idx, col_name in enumerate(df_xlsx.columns, start=1):
            hcell = ws.cell(row=1, column=c_idx)
            hcell.fill = header_fill
            hcell.font = header_font
            hcell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            hcell.border = cell_border

            max_len = len(str(col_name))
            for r_idx in range(2, n_rows + 1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.border = cell_border
                if r_idx % 2 == 1:
                    cell.fill = zebra_fill

                if col_name in set_brl and isinstance(cell.value, (int, float)):
                    cell.number_format = 'R$ #,##0.00'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    txt_len = len(f"R$ {cell.value:,.2f}")
                elif col_name in set_pct and isinstance(cell.value, (int, float)):
                    cell.number_format = "0.00%"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    txt_len = len(f"{cell.value * 100:,.2f}%")
                elif col_name in set_int and isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    txt_len = len(f"{int(cell.value):,}")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                    txt_len = len(str(cell.value)) if cell.value is not None else 0

                if txt_len > max_len:
                    max_len = txt_len

            ws.column_dimensions[get_column_letter(c_idx)].width = max(12, min(42, max_len + 4))

        ws.row_dimensions[1].height = 24
        ws.freeze_panes = "A2"
        if n_cols >= 1:
            ws.auto_filter.ref = f"A1:{get_column_letter(n_cols)}{n_rows}"

    return buf.getvalue()


def _bi_render_downloads(
    df: pd.DataFrame,
    prefixo: str,
    key_suffix: str,
    colunas_brl: list[str] | None = None,
    colunas_pct: list[str] | None = None,
    colunas_int: list[str] | None = None,
):
    """Renderiza botões de exportação Excel (.xlsx) e CSV."""
    c_x, c_c, _ = st.columns([1.2, 1.0, 4.0])
    with c_x:
        if not df.empty:
            st.download_button(
                "📥 Exportar Excel (.xlsx)",
                data=_bi_to_excel_bytes(
                    df,
                    prefixo,
                    colunas_brl=colunas_brl,
                    colunas_pct=colunas_pct,
                    colunas_int=colunas_int,
                ),
                file_name=f"{prefixo}_{hoje_brasil().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"bi_xlsx_{key_suffix}",
                use_container_width=True,
            )
    with c_c:
        if not df.empty:
            st.download_button(
                "📄 Exportar CSV",
                data=df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
                file_name=f"{prefixo}_{hoje_brasil().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                key=f"bi_csv_{key_suffix}",
                use_container_width=True,
            )


def _bi_card_html(label: str, value: str, sub: str, accent: str = "", val_cls: str = "") -> str:
    cls = f"bi-card {accent}".strip()
    vcls = f"bi-value {val_cls}".strip()
    return (
        f'<div class="{cls}">'
        f'<div class="bi-label">{label}</div>'
        f'<div class="{vcls}">{value}</div>'
        f'<div class="bi-sub">{sub}</div>'
        f'</div>'
    )


def _bi_classificar_tipo_pg(juros_pg: Decimal, capital_pg: Decimal) -> str:
    if juros_pg > Decimal("0.00") and capital_pg > Decimal("0.00"):
        return "Misto"
    if juros_pg > Decimal("0.00"):
        return "Juros"
    if capital_pg > Decimal("0.00"):
        return "Capital"
    return "Outro"


def _bi_construir_base(contratos_carteira: list[dict], hoje_ref: date):
    """Constrói base consolidada da carteira usando exclusivamente os dados já carregados."""
    movs_saidas = []
    movs_entradas = []
    pos_contratos = []
    previsao_atrasos = []

    for ct in contratos_carteira:
        cid = ct["id"]
        cliente_nome = ct.get("cliente_nome", "—")
        cidade = ct.get("cliente_cidade") or "Não informada"
        periodicidade = (ct.get("periodicidade") or "mensal").lower()
        calc = ct.get("calc") or {}
        situacao_ct = (calc.get("situacao") or "em_dia").lower()
        status_ct = "quitado" if situacao_ct == "quitado" else "ativo"

        dt_ini = _bi_para_date(ct.get("data_inicio") or hoje_ref)
        val_ini = arredondar(_bi_to_decimal(ct.get("valor_inicial", 0)))
        taxa = _bi_to_decimal(ct.get("taxa_juros", 0))
        pags = ct.get("pagamentos") or []
        ajs = ct.get("ajustes") or []

        movs_saidas.append({
            "contrato_id": cid,
            "cliente": cliente_nome,
            "cidade": cidade,
            "periodicidade": periodicidade.title(),
            "data": dt_ini,
            "tipo": "Contrato Inicial",
            "valor": val_ini,
            "obs": ct.get("descricao") or "",
        })
        for a in ajs:
            if (a.get("tipo") or "").lower() in ("acrescimo", "acréscimo", "aporte"):
                movs_saidas.append({
                    "contrato_id": cid,
                    "cliente": cliente_nome,
                    "cidade": cidade,
                    "periodicidade": periodicidade.title(),
                    "data": _bi_para_date(a.get("data")),
                    "tipo": "Aporte / Acréscimo",
                    "valor": arredondar(_bi_to_decimal(a.get("valor", 0))),
                    "obs": a.get("motivo") or "",
                })

        alocados = calc.get("pagamentos_alocados") or pags
        consec_juros = 0
        max_consec_juros = 0
        ultimo_pg_data = None
        for p in sorted(alocados, key=lambda x: _bi_para_date(x.get("data"))):
            dt_p = _bi_para_date(p.get("data"))
            v_p = arredondar(_bi_to_decimal(p.get("valor", 0)))
            j_p = arredondar(_bi_to_decimal(p.get("juros_pago", 0)))
            c_p = arredondar(_bi_to_decimal(p.get("capital_pago", 0)))
            tipo_p = _bi_classificar_tipo_pg(j_p, c_p)
            if tipo_p == "Juros":
                consec_juros += 1
                max_consec_juros = max(max_consec_juros, consec_juros)
            elif c_p > Decimal("0.00"):
                consec_juros = 0
            ultimo_pg_data = dt_p
            movs_entradas.append({
                "contrato_id": cid,
                "cliente": cliente_nome,
                "cidade": cidade,
                "periodicidade": periodicidade.title(),
                "status_contrato": status_ct.title(),
                "data": dt_p,
                "valor": v_p,
                "juros_pago": j_p,
                "capital_pago": c_p,
                "tipo": tipo_p,
                "obs": p.get("observacao") or p.get("obs") or "",
            })

        principal_ab = arredondar(_bi_to_decimal(calc.get("principal_aberto", calc.get("principal_atual", 0))))
        juros_ab = arredondar(_bi_to_decimal(calc.get("juros_aberto", calc.get("juros_em_aberto", 0))))
        saldo_ab = arredondar(_bi_to_decimal(calc.get("saldo_devedor", calc.get("saldo_atual", 0))))
        juros_gerados = arredondar(_bi_to_decimal(calc.get("total_juros", juros_ab)))
        juros_pagos = arredondar(_bi_to_decimal(calc.get("juros_recebidos_total", 0)))
        capital_pago = arredondar(_bi_to_decimal(calc.get("capital_recebido_total", 0)))
        total_pago = arredondar(_bi_to_decimal(calc.get("total_pago", 0)))
        prox_venc_raw = calc.get("data_cobranca") or calc.get("proximo_vencimento")
        prox_venc = _bi_para_date(prox_venc_raw) if prox_venc_raw else None

        dias_atraso = int(calc.get("dias_atraso") or 0)
        total_aportado = arredondar(
            val_ini + sum(
                (_bi_to_decimal(a.get("valor", 0)) for a in ajs if (a.get("tipo") or "").lower() in ("acrescimo", "acréscimo", "aporte")),
                Decimal("0.00"),
            )
        )
        saldo_liquido = arredondar(total_pago - total_aportado)

        pos_contratos.append({
            "contrato_id": cid,
            "cliente": cliente_nome,
            "cidade": cidade,
            "periodicidade": periodicidade.title(),
            "status": status_ct.title(),
            "data_inicio": dt_ini,
            "taxa": taxa,
            "capital_emprestado": total_aportado,
            "capital_pago": capital_pago,
            "saldo_principal": principal_ab,
            "juros_gerados": juros_gerados,
            "juros_pagos": juros_pagos,
            "juros_aberto": juros_ab,
            "total_praca": saldo_ab,
            "total_pago": total_pago,
            "saldo_liquido": saldo_liquido,
            "dias_atraso": dias_atraso,
            "prox_vencimento": prox_venc,
            "ultimo_pagamento": ultimo_pg_data,
            "alerta_rolagem": max_consec_juros >= 3,
            "seq_so_juros": max_consec_juros,
        })

        if status_ct == "ativo" and saldo_ab > Decimal("0.01") and prox_venc:
            diff = (prox_venc - hoje_ref).days
            if diff <= 30:
                val_prev = arredondar(_bi_to_decimal(calc.get("valor_cobranca", saldo_ab * taxa / Decimal("100"))))
                previsao_atrasos.append({
                    "contrato_id": cid,
                    "cliente": cliente_nome,
                    "cidade": cidade,
                    "periodicidade": periodicidade.title(),
                    "vencimento": prox_venc,
                    "dias_atraso": max(0, -diff),
                    "valor_previsto": val_prev,
                    "saldo_total": saldo_ab,
                    "situacao": "Vencido" if diff < 0 else ("Vence hoje" if diff == 0 else f"Em {diff}d"),
                })

    return pos_contratos, movs_entradas, movs_saidas, previsao_atrasos


def render_aba_bi(contratos_carteira: list[dict], hoje_ref: date):
    st.subheader("BI — Inteligência Financeira da Carteira")

    col_t, col_r = st.columns([5, 1])
    with col_t:
        st.caption("Matemática em Decimal • Regras oficiais de financeiro.py (Juros primeiro FIFO) • Valores em R$ PT-BR")
    with col_r:
        if st.button("🔄 Atualizar BI", key="bi_btn_refresh", use_container_width=True):
            st.rerun()

    pos_all, ent_all, sai_all, prev_all = _bi_construir_base(contratos_carteira, hoje_ref)

    modo_periodo = st.segmented_control(
        "Período do Fluxo",
        options=["Dia", "Mês", "Personalizado", "Tudo"],
        default="Mês",
        key="bi_modo_periodo",
    ) or "Mês"

    if modo_periodo == "Dia":
        d_ini_f = d_fim_f = st.date_input("Data de referência", value=hoje_ref, key="bi_dia_ref")
    elif modo_periodo == "Mês":
        c_m1, c_m2 = st.columns([1.2, 3.8])
        with c_m1:
            mes_ref = st.date_input("Mês de referência", value=hoje_ref.replace(day=1), key="bi_mes_ref")
        d_ini_f = mes_ref.replace(day=1)
        if mes_ref.month == 12:
            d_fim_f = date(mes_ref.year, 12, 31)
        else:
            d_fim_f = date(mes_ref.year, mes_ref.month + 1, 1) - timedelta(days=1)
        with c_m2:
            st.caption(f"Intervalo ativo do fluxo: **{d_ini_f.strftime('%d/%m/%Y')}** até **{d_fim_f.strftime('%d/%m/%Y')}**")
    elif modo_periodo == "Personalizado":
        c_p1, c_p2 = st.columns(2)
        with c_p1:
            d_ini_f = st.date_input("De", value=hoje_ref.replace(day=1), key="bi_per_ini")
        with c_p2:
            d_fim_f = st.date_input("Até", value=hoje_ref, key="bi_per_fim")
        if d_ini_f > d_fim_f:
            d_ini_f, d_fim_f = d_fim_f, d_ini_f
    else:
        d_ini_f = date(2000, 1, 1)
        d_fim_f = date(2100, 12, 31)

    clientes_op = sorted({r["cliente"] for r in pos_all})
    cidades_op = sorted({r["cidade"] for r in pos_all})
    with st.expander("Filtros secundários (Cliente, Cidade, Periodicidade, Status)", expanded=False):
        fc1, fc2, fc3, fc4 = st.columns(4)
        f_cli = fc1.multiselect("Cliente", clientes_op, key="bi_f_cli")
        f_cid = fc2.multiselect("Cidade", cidades_op, key="bi_f_cid")
        opcoes_per_bi = ["Diario", "Semanal", "Mensal"]
        for _p in PERIODICIDADES:
            _pn = norm_busca(_p).title()
            if _pn and _pn not in opcoes_per_bi:
                opcoes_per_bi.append(_pn)
        f_per = fc3.multiselect("Periodicidade", opcoes_per_bi, key="bi_f_per")
        f_sta = fc4.multiselect("Status", ["Ativo", "Quitado"], key="bi_f_sta")

    def _ok_sec(item):
        if f_cli and item.get("cliente") not in f_cli:
            return False
        if f_cid and item.get("cidade") not in f_cid:
            return False
        if f_per and norm_busca(item.get("periodicidade", "")).title() not in f_per:
            return False
        if f_sta and item.get("status", item.get("status_contrato", "")) not in f_sta:
            return False
        return True

    pos_f = [r for r in pos_all if _ok_sec(r)]
    pos_ativos = [r for r in pos_f if r["status"] == "Ativo" and r["total_praca"] > Decimal("0.01")]
    pos_quitados = [r for r in pos_f if r["status"] != "Ativo" or r["total_praca"] <= Decimal("0.01")]

    ent_f_sec = [r for r in ent_all if _ok_sec(r)]
    sai_f_sec = [r for r in sai_all if _ok_sec(r)]
    ent_per = [r for r in ent_f_sec if d_ini_f <= r["data"] <= d_fim_f]
    sai_per = [r for r in sai_f_sec if d_ini_f <= r["data"] <= d_fim_f]
    prev_f = [r for r in prev_all if _ok_sec(r)]

    st.markdown('<div class="bi-section-title">Bloco 1 — Posição Atual da Carteira ("Foto" — independe do filtro de período)</div>', unsafe_allow_html=True)

    cap_rua = arredondar(sum((r["saldo_principal"] for r in pos_ativos), Decimal("0.00")))
    juros_ab_tot = arredondar(sum((r["juros_aberto"] for r in pos_ativos), Decimal("0.00")))
    dinheiro_praca = arredondar(cap_rua + juros_ab_tot)
    em_atraso_list = [r for r in pos_ativos if r["dias_atraso"] > 0]
    val_atraso = arredondar(sum((r["total_praca"] for r in em_atraso_list), Decimal("0.00")))
    pct_atraso = (val_atraso / dinheiro_praca * Decimal("100")) if dinheiro_praca > Decimal("0.00") else Decimal("0.00")

    ticket_medio = (dinheiro_praca / Decimal(len(pos_ativos))) if pos_ativos else Decimal("0.00")
    taxa_pond = (
        sum((r["taxa"] * r["total_praca"] for r in pos_ativos), Decimal("0.00")) / dinheiro_praca
        if dinheiro_praca > Decimal("0.00") else Decimal("0.00")
    )
    prev_vencidos = arredondar(sum((r["valor_previsto"] for r in prev_f if r["vencimento"] < hoje_ref), Decimal("0.00")))
    prev_7d = arredondar(sum((r["valor_previsto"] for r in prev_f if hoje_ref <= r["vencimento"] <= hoje_ref + timedelta(days=7)), Decimal("0.00")))
    prev_30d = arredondar(sum((r["valor_previsto"] for r in prev_f if hoje_ref <= r["vencimento"] <= hoje_ref + timedelta(days=30)), Decimal("0.00")))
    prev_30d_total = arredondar(prev_vencidos + prev_30d)

    cards_b1 = (
        '<div class="bi-grid-4">'
        + _bi_card_html("Dinheiro na Praça", fmt_brl(dinheiro_praca), f"Principal: {fmt_brl(cap_rua)} + Juros: {fmt_brl(juros_ab_tot)}")
        + _bi_card_html("Capital Principal na Rua", fmt_brl(cap_rua), "Capital próprio ainda não retornado", accent="accent-slate")
        + _bi_card_html("Juros em Aberto", fmt_brl(juros_ab_tot), "Juros acumulados ainda não recebidos", accent="accent-amber")
        + _bi_card_html(
            "Em Atraso",
            fmt_brl(val_atraso),
            f"{str(arredondar(pct_atraso)).replace('.', ',')}% da carteira • {len(em_atraso_list)} contrato(s)",
            accent="accent-rose",
            val_cls="negative" if val_atraso > Decimal("0.00") else "",
        )
        + '</div>'
    )
    st.markdown(cards_b1, unsafe_allow_html=True)

    st.markdown(
        f'<div class="bi-strip">'
        f'<span>Contratos Ativos: <strong>{len(pos_ativos)}</strong></span>'
        f'<span>•</span><span>Contratos Quitados: <strong>{len(pos_quitados)}</strong></span>'
        f'<span>•</span><span>Ticket Médio: <strong>{fmt_brl(ticket_medio)}</strong></span>'
        f'<span>•</span><span>Taxa Média Ponderada: <strong>{str(arredondar(taxa_pond)).replace(".", ",")}%</strong></span>'
        f'<span>•</span><span>Vencidos (juros prev.): <strong>{fmt_brl(prev_vencidos)}</strong></span>'
        f'<span>•</span><span>A vencer 7d: <strong>{fmt_brl(prev_7d)}</strong></span>'
        f'<span>•</span><span>A vencer 30d: <strong>{fmt_brl(prev_30d)}</strong></span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="bi-section-title">Bloco 2 — Movimentação do Período ("Filme" — obedece ao filtro de período)</div>', unsafe_allow_html=True)

    cap_saiu = arredondar(sum((r["valor"] for r in sai_per), Decimal("0.00")))
    ent_tot = arredondar(sum((r["valor"] for r in ent_per), Decimal("0.00")))
    cap_rec = arredondar(sum((r["capital_pago"] for r in ent_per), Decimal("0.00")))
    juros_rec = arredondar(sum((r["juros_pago"] for r in ent_per), Decimal("0.00")))
    fluxo_liq = arredondar(ent_tot - cap_saiu)

    yield_efetivo = (juros_rec / dinheiro_praca * Decimal("100")) if dinheiro_praca > Decimal("0.00") else Decimal("0.00")
    efic_cobranca = (ent_tot / prev_30d_total * Decimal("100")) if prev_30d_total > Decimal("0.00") else Decimal("0.00")

    cards_b2 = (
        '<div class="bi-grid-5">'
        + _bi_card_html("Capital Desembolsado", fmt_brl(cap_saiu), f"{len(sai_per)} operação(ões) de saída", accent="accent-slate")
        + _bi_card_html("Entradas Totais (Cash-In)", fmt_brl(ent_tot), f"{len(ent_per)} pagamento(s) no período", accent="accent-emerald")
        + _bi_card_html("Capital Recuperado", fmt_brl(cap_rec), "Retorno de principal ao caixa")
        + _bi_card_html("Juros / Resultado Recebido", fmt_brl(juros_rec), "Lucro realizado no caixa", accent="accent-emerald", val_cls="positive" if juros_rec > Decimal("0.00") else "")
        + _bi_card_html(
            "Fluxo de Caixa Líquido",
            fmt_brl(fluxo_liq),
            "Entradas − Saídas do período",
            accent="accent-emerald" if fluxo_liq >= Decimal("0.00") else "accent-rose",
            val_cls="positive" if fluxo_liq > Decimal("0.00") else ("negative" if fluxo_liq < Decimal("0.00") else ""),
        )
        + '</div>'
    )
    st.markdown(cards_b2, unsafe_allow_html=True)

    st.markdown(
        f'<div class="bi-strip">'
        f'<span>Yield Efetivo do Período (Juros / Carteira): <strong>{str(arredondar(yield_efetivo)).replace(".", ",")}%</strong></span>'
        f'<span>•</span><span>Eficiência de Cobrança (vs. Venc. + Prev. 30d): <strong>{str(arredondar(efic_cobranca)).replace(".", ",")}%</strong></span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="bi-section-title">Bloco 3 — Gráficos (Visão Analítica 2x2)</div>', unsafe_allow_html=True)

    meses_map = {}
    for r in ent_f_sec:
        mk = r["data"].strftime("%Y-%m")
        d = meses_map.setdefault(mk, {"ent": Decimal("0"), "sai": Decimal("0"), "cap": Decimal("0"), "jur": Decimal("0")})
        d["ent"] += r["valor"]
        d["cap"] += r["capital_pago"]
        d["jur"] += r["juros_pago"]
    for r in sai_f_sec:
        mk = r["data"].strftime("%Y-%m")
        d = meses_map.setdefault(mk, {"ent": Decimal("0"), "sai": Decimal("0"), "cap": Decimal("0"), "jur": Decimal("0")})
        d["sai"] += r["valor"]

    meses_ord = sorted(meses_map.keys())
    g1, g2 = st.columns(2)
    with g1:
        if meses_ord:
            fig_es = go.Figure()
            fig_es.add_bar(name="Entradas", x=meses_ord, y=[float(meses_map[m]["ent"]) for m in meses_ord], marker_color="#15803D")
            fig_es.add_bar(name="Saídas", x=meses_ord, y=[float(meses_map[m]["sai"]) for m in meses_ord], marker_color="#64748B")
            fig_es.add_scatter(name="Fluxo Líquido", x=meses_ord, y=[float(meses_map[m]["ent"] - meses_map[m]["sai"]) for m in meses_ord], mode="lines+markers", line=dict(color="#0F4C5C", width=2.5))
            fig_es.update_layout(title="Entradas vs. Saídas por Mês + Fluxo Líquido", barmode="group", template="plotly_white", height=340, margin=dict(l=20, r=20, t=45, b=20), legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
            st.plotly_chart(fig_es, use_container_width=True)
        else:
            st.info("Sem movimentações para exibir o gráfico mensal.")

    with g2:
        if meses_ord:
            fig_comp = go.Figure()
            fig_comp.add_bar(name="Capital Recuperado", x=meses_ord, y=[float(meses_map[m]["cap"]) for m in meses_ord], marker_color="#0F4C5C")
            fig_comp.add_bar(name="Juros Recebidos", x=meses_ord, y=[float(meses_map[m]["jur"]) for m in meses_ord], marker_color="#10B981")
            fig_comp.update_layout(title="Composição das Entradas por Mês (Juros vs. Capital)", barmode="stack", template="plotly_white", height=340, margin=dict(l=20, r=20, t=45, b=20), legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
            st.plotly_chart(fig_comp, use_container_width=True)
        else:
            st.info("Sem entradas para compor o gráfico.")

    g3, g4 = st.columns(2)
    with g3:
        buckets = ["Em dia", "A vencer em 7d", "Atraso 1–7d", "Atraso 8–15d", "Atraso 16–30d", "Atraso 31–60d", "+60d"]
        b_vals = {b: Decimal("0.00") for b in buckets}
        for r in pos_ativos:
            da = r["dias_atraso"]
            if da == 0:
                if r["prox_vencimento"] and r["prox_vencimento"] <= hoje_ref + timedelta(days=7):
                    b_vals["A vencer em 7d"] += r["total_praca"]
                else:
                    b_vals["Em dia"] += r["total_praca"]
            elif da <= 7:
                b_vals["Atraso 1–7d"] += r["total_praca"]
            elif da <= 15:
                b_vals["Atraso 8–15d"] += r["total_praca"]
            elif da <= 30:
                b_vals["Atraso 16–30d"] += r["total_praca"]
            elif da <= 60:
                b_vals["Atraso 31–60d"] += r["total_praca"]
            else:
                b_vals["+60d"] += r["total_praca"]

        fig_aging = go.Figure(go.Bar(
            x=buckets,
            y=[float(b_vals[b]) for b in buckets],
            marker_color=["#15803D", "#0F4C5C", "#F59E0B", "#EA580C", "#DC2626", "#991B1B", "#7F1D1D"],
            text=[fmt_brl(b_vals[b]) for b in buckets],
            textposition="outside",
        ))
        fig_aging.update_layout(title="Aging / Situação da Carteira", template="plotly_white", height=340, margin=dict(l=20, r=20, t=45, b=35))
        st.plotly_chart(fig_aging, use_container_width=True)

    with g4:
        cli_exp = {}
        for r in pos_ativos:
            cli_exp[r["cliente"]] = cli_exp.get(r["cliente"], Decimal("0.00")) + r["total_praca"]
        top10 = sorted(cli_exp.items(), key=lambda x: x[1], reverse=True)[:10]
        if top10:
            nomes = [k for k, _ in top10][::-1]
            vals = [float(v) for _, v in top10][::-1]
            txts = [
                f"{fmt_brl(v)} ({str(arredondar(v / dinheiro_praca * Decimal('100'))).replace('.', ',')}%)"
                if dinheiro_praca > Decimal("0") else fmt_brl(v)
                for _, v in top10
            ][::-1]
            fig_rk = go.Figure(go.Bar(y=nomes, x=vals, orientation="h", marker_color="#0F4C5C", text=txts, textposition="auto"))
            fig_rk.update_layout(title="Concentração de Risco — Top 10 Clientes", template="plotly_white", height=340, margin=dict(l=20, r=20, t=45, b=20))
            st.plotly_chart(fig_rk, use_container_width=True)
        else:
            st.info("Sem contratos ativos para ranking de risco.")

    st.markdown('<div class="bi-section-title">Bloco 4 — Detalhamento e Exportação (Excel / CSV)</div>', unsafe_allow_html=True)
    sb1, sb2, sb3, sb4, sb5 = st.tabs(["Posição Completa", "Entradas", "Saídas", "Previsão & Atrasos", "Ranking de Clientes"])

    with sb1:
        visao = st.radio("Visualização", ["Por Contrato", "Por Cliente"], horizontal=True, key="bi_visao_pos")
        cols_brl_pos = [
            "Capital Emprestado",
            "Capital Pago",
            "Saldo Principal",
            "Juros Gerados",
            "Juros Pagos",
            "Juros em Aberto",
            "Total na Praça",
            "Saldo Líquido",
        ]
        if visao == "Por Contrato":
            rows_p = [{
                "Contrato": f"#{r['contrato_id']}",
                "Cliente": r["cliente"],
                "Cidade": r["cidade"],
                "Capital Emprestado": _bi_float(r["capital_emprestado"]),
                "Capital Pago": _bi_float(r["capital_pago"]),
                "Saldo Principal": _bi_float(r["saldo_principal"]),
                "Juros Gerados": _bi_float(r["juros_gerados"]),
                "Juros Pagos": _bi_float(r["juros_pagos"]),
                "Juros em Aberto": _bi_float(r["juros_aberto"]),
                "Total na Praça": _bi_float(r["total_praca"]),
                "Saldo Líquido": _bi_float(r["saldo_liquido"]),
                "Dias de Atraso": int(r["dias_atraso"]),
                "Status": r["status"],
                "Último Pagamento": r["ultimo_pagamento"].strftime("%d/%m/%Y") if r["ultimo_pagamento"] else "—",
            } for r in pos_f]
        else:
            ag = {}
            for r in pos_f:
                g = ag.setdefault(r["cliente"], {
                    "cidade": r["cidade"], "cap_emp": Decimal("0"), "cap_pg": Decimal("0"),
                    "s_princ": Decimal("0"), "j_ger": Decimal("0"), "j_pg": Decimal("0"),
                    "j_ab": Decimal("0"), "t_praca": Decimal("0"), "s_liq": Decimal("0"),
                    "max_atraso": 0, "ult_pg": None, "ativos": 0,
                })
                g["cap_emp"] += r["capital_emprestado"]
                g["cap_pg"] += r["capital_pago"]
                g["s_princ"] += r["saldo_principal"]
                g["j_ger"] += r["juros_gerados"]
                g["j_pg"] += r["juros_pagos"]
                g["j_ab"] += r["juros_aberto"]
                g["t_praca"] += r["total_praca"]
                g["s_liq"] += r["saldo_liquido"]
                g["max_atraso"] = max(g["max_atraso"], r["dias_atraso"])
                if r["status"] == "Ativo":
                    g["ativos"] += 1
                if r["ultimo_pagamento"] and (g["ult_pg"] is None or r["ultimo_pagamento"] > g["ult_pg"]):
                    g["ult_pg"] = r["ultimo_pagamento"]
            rows_p = [{
                "Cliente": cli,
                "Cidade": g["cidade"],
                "Capital Emprestado": _bi_float(g["cap_emp"]),
                "Capital Pago": _bi_float(g["cap_pg"]),
                "Saldo Principal": _bi_float(g["s_princ"]),
                "Juros Gerados": _bi_float(g["j_ger"]),
                "Juros Pagos": _bi_float(g["j_pg"]),
                "Juros em Aberto": _bi_float(g["j_ab"]),
                "Total na Praça": _bi_float(g["t_praca"]),
                "Saldo Líquido": _bi_float(g["s_liq"]),
                "Dias de Atraso": int(g["max_atraso"]),
                "Status": "Ativo" if g["ativos"] > 0 else "Quitado",
                "Último Pagamento": g["ult_pg"].strftime("%d/%m/%Y") if g["ult_pg"] else "—",
            } for cli, g in sorted(ag.items(), key=lambda x: x[1]["t_praca"], reverse=True)]
        df_pos = pd.DataFrame(rows_p)
        cfg_pos = {col: st.column_config.NumberColumn(format="R$ %.2f") for col in cols_brl_pos}
        cfg_pos["Dias de Atraso"] = st.column_config.NumberColumn(format="%d")
        st.dataframe(df_pos, use_container_width=True, hide_index=True, column_config=cfg_pos)
        _bi_render_downloads(df_pos, "posicao_completa", "pos", colunas_brl=cols_brl_pos, colunas_int=["Dias de Atraso"])

    with sb2:
        f_tipo_e = st.segmented_control("Filtrar tipo de entrada", options=["Todos", "Juros", "Capital", "Misto"], default="Todos", key="bi_ent_tipo") or "Todos"
        ent_show = [r for r in ent_per if f_tipo_e == "Todos" or r["tipo"] == f_tipo_e]
        cols_brl_ent = ["Valor Total", "Juros / Result.", "Capital Recup."]
        df_ent = pd.DataFrame([{
            "Data": r["data"].strftime("%d/%m/%Y"),
            "Contrato": f"#{r['contrato_id']}",
            "Cliente": r["cliente"],
            "Tipo": r["tipo"],
            "Valor Total": _bi_float(r["valor"]),
            "Juros / Result.": _bi_float(r["juros_pago"]),
            "Capital Recup.": _bi_float(r["capital_pago"]),
            "Obs.": r["obs"],
        } for r in sorted(ent_show, key=lambda x: x["data"], reverse=True)])
        cfg_ent = {col: st.column_config.NumberColumn(format="R$ %.2f") for col in cols_brl_ent}
        st.dataframe(df_ent, use_container_width=True, hide_index=True, column_config=cfg_ent)
        _bi_render_downloads(df_ent, "entradas_periodo", "ent", colunas_brl=cols_brl_ent)

    with sb3:
        cols_brl_sai = ["Valor Desembolsado"]
        df_sai = pd.DataFrame([{
            "Data": r["data"].strftime("%d/%m/%Y"),
            "Contrato": f"#{r['contrato_id']}",
            "Cliente": r["cliente"],
            "Cidade": r["cidade"],
            "Tipo": r["tipo"],
            "Valor Desembolsado": _bi_float(r["valor"]),
            "Obs.": r["obs"],
        } for r in sorted(sai_per, key=lambda x: x["data"], reverse=True)])
        cfg_sai = {col: st.column_config.NumberColumn(format="R$ %.2f") for col in cols_brl_sai}
        st.dataframe(df_sai, use_container_width=True, hide_index=True, column_config=cfg_sai)
        _bi_render_downloads(df_sai, "saidas_periodo", "sai", colunas_brl=cols_brl_sai)

    with sb4:
        prev_ord = sorted(prev_f, key=lambda x: (-x["dias_atraso"], x["vencimento"]))
        cols_brl_prev = ["Juro Previsto", "Saldo Total"]
        df_prev = pd.DataFrame([{
            "Contrato": f"#{r['contrato_id']}",
            "Cliente": r["cliente"],
            "Cidade": r["cidade"],
            "Vencimento": r["vencimento"].strftime("%d/%m/%Y"),
            "Dias de Atraso": int(r["dias_atraso"]),
            "Situação": r["situacao"],
            "Juro Previsto": _bi_float(r["valor_previsto"]),
            "Saldo Total": _bi_float(r["saldo_total"]),
        } for r in prev_ord])
        cfg_prev = {col: st.column_config.NumberColumn(format="R$ %.2f") for col in cols_brl_prev}
        cfg_prev["Dias de Atraso"] = st.column_config.NumberColumn(format="%d")
        st.dataframe(df_prev, use_container_width=True, hide_index=True, column_config=cfg_prev)
        _bi_render_downloads(df_prev, "previsao_atrasos", "prev", colunas_brl=cols_brl_prev, colunas_int=["Dias de Atraso"])

    with sb5:
        rk_map = {}
        for r in pos_f:
            g = rk_map.setdefault(r["cliente"], {
                "t_praca": Decimal("0"), "j_pg": Decimal("0"), "s_liq": Decimal("0"),
                "atrasos": 0, "rolagem": False, "seq_j": 0,
            })
            g["t_praca"] += r["total_praca"]
            g["j_pg"] += r["juros_pagos"]
            g["s_liq"] += r["saldo_liquido"]
            if r["dias_atraso"] > 0:
                g["atrasos"] += 1
            if r["alerta_rolagem"]:
                g["rolagem"] = True
            g["seq_j"] = max(g["seq_j"], r["seq_so_juros"])
        cols_brl_rk = ["Total na Praça", "Lucro Gerado (Juros Pagos)", "Saldo Líquido (Payback)"]
        df_rk = pd.DataFrame([{
            "Cliente": cli,
            "Total na Praça": _bi_float(g["t_praca"]),
            "% da Praça": _bi_float(g["t_praca"] / dinheiro_praca * Decimal("100")) if dinheiro_praca > Decimal("0") else 0.0,
            "Lucro Gerado (Juros Pagos)": _bi_float(g["j_pg"]),
            "Saldo Líquido (Payback)": _bi_float(g["s_liq"]),
            "Nº Atrasos": int(g["atrasos"]),
            "Alerta de Rolagem (>=3x só juros)": f"⚠️ Sim ({g['seq_j']}x)" if g["rolagem"] else "Não",
        } for cli, g in sorted(rk_map.items(), key=lambda x: x[1]["t_praca"], reverse=True)])
        cfg_rk = {col: st.column_config.NumberColumn(format="R$ %.2f") for col in cols_brl_rk}
        cfg_rk["% da Praça"] = st.column_config.NumberColumn(format="%.2f%%")
        cfg_rk["Nº Atrasos"] = st.column_config.NumberColumn(format="%d")
        st.dataframe(df_rk, use_container_width=True, hide_index=True, column_config=cfg_rk)
        _bi_render_downloads(
            df_rk,
            "ranking_clientes",
            "rk",
            colunas_brl=cols_brl_rk,
            colunas_pct=["% da Praça"],
            colunas_int=["Nº Atrasos"],
        )


if aba == "BI":
    render_aba_bi(contratos, data_ref)


# ------------------------------------------------------------------------------
# ABA 8: SISTEMA / DIAGNÓSTICO (SOMENTE LEITURA + BACKUP + AUDITORIA)
# ------------------------------------------------------------------------------
elif aba == "Sistema":
    st.markdown(f"### Sistema & Diagnóstico ({APP_VERSION})")
    ok_db, lat_ms, det_db = testar_conexao()
    agora_f = agora_fortaleza()
    agora_u = datetime.now(timezone.utc)

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Versão", APP_VERSION, "Regra: Juros primeiro", delta_color="off")
    s2.metric("Conexão Banco", "Online" if ok_db else "Erro", f"{lat_ms:.0f} ms · {'PostgreSQL' if is_postgres() else 'SQLite'}", delta_color="off" if ok_db else "inverse")
    s3.metric("Relógio Fortaleza", agora_f.strftime("%d/%m %H:%M"), f"UTC: {agora_u.strftime('%H:%M')}", delta_color="off")
    s4.metric("Planilha 15 dias", "Ativa" if ENABLE_PLANILHA_15D else "Desativada", "ENABLE_PLANILHA_15D", delta_color="off")

    if not ok_db:
        st.error(f"Falha no ping do banco: {det_db}")

    st.divider()
    st.markdown("### Backup geral & contingência")
    _render_painel_backup("sistema", ativos, hoje)

    st.divider()
    st.markdown("### Contagem de registros no banco (ativos x excluídos logicamente)")
    with SessionLocal() as db:
        linhas_cnt = [
            ("clientes", db.query(Cliente).filter(Cliente.ativo.is_(True)).count(), db.query(Cliente).filter(Cliente.ativo.is_(False)).count()),
            ("chaves_pix", db.query(ChavePix).count(), 0),
            ("contratos", db.query(Contrato).filter(Contrato.ativo.is_(True)).count(), db.query(Contrato).filter(Contrato.ativo.is_(False)).count()),
            ("pagamentos", db.query(Pagamento).filter(Pagamento.ativo.is_(True)).count(), db.query(Pagamento).filter(Pagamento.ativo.is_(False)).count()),
            ("ajustes_saldo", db.query(AjusteSaldo).filter(AjusteSaldo.ativo.is_(True)).count(), db.query(AjusteSaldo).filter(AjusteSaldo.ativo.is_(False)).count()),
            ("app_logs", db.query(AppLog).count(), 0),
        ]
        logs_rec = db.query(AppLog).order_by(AppLog.id.desc()).limit(50).all()
        con_excl = db.query(Contrato).filter(Contrato.ativo.is_(False)).order_by(Contrato.excluido_em.desc()).limit(20).all()
        pag_excl = db.query(Pagamento).filter(Pagamento.ativo.is_(False)).order_by(Pagamento.excluido_em.desc()).limit(20).all()

    st.dataframe(
        pd.DataFrame([{"Tabela": t, "Ativos": a, "Excluídos (auditoria)": e} for t, a, e in linhas_cnt]),
        hide_index=True,
        use_container_width=True,
    )

    st.markdown("### Logs recentes (somente leitura)")
    st.caption(f"Retenção automática: últimos {MAX_LOGS_RETENCAO} registros ou {DIAS_LOGS_RETENCAO} dias.")
    if logs_rec:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Data/Hora (Fortaleza)": fmt_dt_fortaleza(lg.criado_em),
                        "Nível": lg.nivel,
                        "Ação": lg.acao,
                        "Contrato": f"#{lg.contrato_id}" if lg.contrato_id else "—",
                        "Detalhe": lg.detalhe or "—",
                    }
                    for lg in logs_rec
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption("Nenhum log registrado ainda.")

    with st.expander("Exclusões lógicas recentes (auditoria)", expanded=False):
        if con_excl or pag_excl:
            if con_excl:
                st.markdown("**Contratos excluídos**")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "#ID": x.id,
                                "Excluído em": fmt_dt_fortaleza(x.excluido_em),
                                "Valor inicial (R$)": float(x.valor_inicial),
                                "Referência": x.descricao or "—",
                            }
                            for x in con_excl
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
            if pag_excl:
                st.markdown("**Pagamentos estornados**")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Pag #ID": x.id,
                                "Contrato": f"#{x.contrato_id}",
                                "Data pag.": x.data_pagamento.strftime("%d/%m/%Y"),
                                "Valor (R$)": float(x.valor),
                                "Estornado em": fmt_dt_fortaleza(x.excluido_em),
                            }
                            for x in pag_excl
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
        else:
            st.caption("Nenhuma exclusão lógica registrada.")
