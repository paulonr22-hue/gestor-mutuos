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
    if chave_ss not in st.session_state:
        st.session_state[chave_ss] = str(uuid.uuid4())
    return st.session_state[chave_ss]


def _rotacionar_req_token(chave_ss: str) -> None:
    st.session_state[chave_ss] = str(uuid.uuid4())


# ------------------------------------------------------------------------------
# Planilha enxuta de contingência (15 dias) — SOMENTE sob demanda
# ------------------------------------------------------------------------------
def gerar_planilha_15dias_xlsx(ativos: list[dict], hoje_ref: date) -> tuple[bytes, int]:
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
    st.session_state["filtro_cob"] = "Vence hoje"
    st.session_state["filtro_cid_cob"] = "Todas"
    st.session_state["filtro_per_cob"] = "Todas"
    st.session_state["ordem_cob"] = "Mais urgentes (vencimento)"
    st.session_state.pop("cob_datas_multi", None)
    st.session_state.pop("cob_dt_ini", None)
    st.session_state.pop("cob_dt_fim", None)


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
ontem = hoje - timedelta(days=1)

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
    data_ref = st.date_input("Data de referência", value=ontem, format="DD/MM/YYYY")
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
        st.cache_data.clear()
        st.rerun()
    st.divider()
    if st.button("Sair", use_container_width=True):
        st.query_params.pop("s", None)
        st.session_state["autenticado"] = False
        st.rerun()

data_pag_padrao = data_ref - timedelta(days=1)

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

    opcoes_filtro_cob = [
        "Vence hoje",
        "Prioridade (vencidos, hoje e próx. 7d)",
        "Somente vencidos",
        "Atraso > 30 dias",
        "Próx. 3 dias",
        "Próx. 7 dias",
        "Próx. 15 dias",
        "Próx. 30 dias",
        "Várias datas (seleção múltipla)",
        "Intervalo de datas",
        "Todos em aberto",
    ]
    if st.session_state.get("filtro_cob") not in opcoes_filtro_cob:
        st.session_state["filtro_cob"] = "Vence hoje"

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
            opcoes_filtro_cob,
            key="filtro_cob",
        )
    with fc3:
        filtro_cid_cob = st.selectbox("Cidade", opcoes_cid, key="filtro_cid_cob")

    datas_cob_sel: set[date] = set()
    dt_ini_cob: date | None = None
    dt_fim_cob: date | None = None
    if filtro_cob == "Várias datas (seleção múltipla)":
        datas_disp = sorted({c["calc"]["data_cobranca"] for c in ativos})
        datas_esc = st.multiselect(
            "Selecione uma ou mais datas de vencimento",
            options=datas_disp,
            format_func=lambda d: d.strftime("%d/%m/%Y"),
            key="cob_datas_multi",
        )
        datas_cob_sel = set(datas_esc)
    elif filtro_cob == "Intervalo de datas":
        di_c, df_c = st.columns(2)
        with di_c:
            dt_ini_cob = st.date_input("Vencimento de", value=data_ref, format="DD/MM/YYYY", key="cob_dt_ini")
        with df_c:
            dt_fim_cob = st.date_input("Vencimento até", value=data_ref + timedelta(days=7), format="DD/MM/YYYY", key="cob_dt_fim")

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
    if filtro_cob == "Vence hoje":
        lista_cob = vence_hoje
    elif filtro_cob == "Prioridade (vencidos, hoje e próx. 7d)":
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
    elif filtro_cob == "Próx. 3 dias":
        lista_cob = [c for c in lista_cob if c["calc"]["situacao"] in ("em_dia", "futuro") and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 3]
    elif filtro_cob == "Próx. 7 dias":
        lista_cob = prox_7
    elif filtro_cob == "Próx. 15 dias":
        lista_cob = [c for c in lista_cob if c["calc"]["situacao"] in ("em_dia", "futuro") and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 15]
    elif filtro_cob == "Próx. 30 dias":
        lista_cob = prox_30
    elif filtro_cob == "Várias datas (seleção múltipla)":
        lista_cob = [c for c in lista_cob if c["calc"]["data_cobranca"] in datas_cob_sel] if datas_cob_sel else []
    elif filtro_cob == "Intervalo de datas" and dt_ini_cob and dt_fim_cob:
        d_min, d_max = min(dt_ini_cob, dt_fim_cob), max(dt_ini_cob, dt_fim_cob)
        lista_cob = [c for c in lista_cob if d_min <= c["calc"]["data_cobranca"] <= d_max]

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
                        dt_pag = st.date_input("Data do pagamento", value=data_pag_padrao, format="DD/MM/YYYY", key=f"dt_cob_{c['id']}")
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
                        st.cache_data.clear()
                        st.rerun()


# ------------------------------------------------------------------------------
# ABA 2: BAIXAS (ROTINA DIÁRIA RÁPIDA + BACKUP .JSON.GZ + PLANILHA 15 DIAS)
# ------------------------------------------------------------------------------
elif aba == "Baixas":
    _render_banner_comprovante(modo_whatsapp)

    with st.expander("📦 Backup diário e contingência", expanded=True):
        _render_painel_backup("baixas", ativos, hoje)

    opcoes_bx = [
        "Vencidos (dia anterior)",
        "Vencidos e hoje",
        "Próx. 7 dias (incl. vencidos)",
        "Todos em aberto",
    ]
    if st.session_state.get("filtro_bx") not in opcoes_bx:
        st.session_state["filtro_bx"] = "Vencidos (dia anterior)"

    bc_f1, bc_f2 = st.columns([2.2, 1.5])
    with bc_f1:
        busca_bx = st.text_input(
            "Buscar contrato para dar baixa",
            placeholder="Nome, telefone, cidade, referência ou #ID...",
            key="busca_bx",
        ).strip()
    with bc_f2:
        filtro_bx = st.selectbox(
            "Filtrar lista",
            opcoes_bx,
            key="filtro_bx",
        )

    eh_filtro_dia_anterior = filtro_bx == "Vencidos (dia anterior)"
    dt_bx_padrao = data_pag_padrao if eh_filtro_dia_anterior else data_ref
    filtro_slug = re.sub(r"\W+", "_", norm_busca(filtro_bx)).strip("_")

    lista_bx = ativos
    if eh_filtro_dia_anterior:
        lista_bx = [
            c
            for c in lista_bx
            if c["calc"]["situacao"] == "vencido" and c["calc"]["data_cobranca"] == data_pag_padrao
        ]
    elif filtro_bx == "Vencidos e hoje":
        lista_bx = [c for c in lista_bx if c["calc"]["situacao"] in ("vencido", "hoje")]
    elif filtro_bx == "Próx. 7 dias (incl. vencidos)":
        lista_bx = [
            c
            for c in lista_bx
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 7
        ]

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
    lista_bx = sorted(lista_bx, key=lambda c: (ordem_sit.get(c["calc"]["situacao"], 9), c["calc"]["data_cobranca"], c["id"]))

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
                ch_d = f"dt_bx_{filtro_slug}_{c['id']}"
                tok_k = f"tok_bx_{c['id']}"
                if ch_v not in st.session_state:
                    dv = float(calc["valor_cobranca"]) if float(calc["valor_cobranca"]) > 0 else float(calc["saldo_devedor"])
                    st.session_state[ch_v] = max(0.01, round(dv, 2))
                if ch_o not in st.session_state:
                    st.session_state[ch_o] = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"

                i1, i2, i3, i4 = st.columns([1.2, 1.2, 2.2, 1.2])
                with i1:
                    dt_bx = st.date_input("Data", value=dt_bx_padrao, format="DD/MM/YYYY", key=ch_d)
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
                    st.cache_data.clear()
                    st.rerun()