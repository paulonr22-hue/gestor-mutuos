import base64
import hashlib
import hmac
import html
import io
import json
import os
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.orm import joinedload, selectinload

from database import SessionLocal, init_db, Cliente, Contrato, Pagamento, AjusteSaldo
from financeiro import calcular_evolucao_saldo, arredondar, avancar_periodo

# ------------------------------------------------------------------
# CONFIGURAÇÃO DA PÁGINA
# ------------------------------------------------------------------
st.set_page_config(
    page_title="Gestor de Mútuos",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ------------------------------------------------------------------
# DESIGN SYSTEM (TEMA CLARO BLINDADO — ALTO CONTRASTE E RESPONSIVO)
# ------------------------------------------------------------------
st.markdown(
    """
<style>
:root {
    color-scheme: light;
    --bg-app: #F4F6F9;
    --surface: #FFFFFF;
    --navy: #0F172A;
    --navy-soft: #1E293B;
    --primary: #1D4ED8;
    --primary-hover: #1E40AF;
    --primary-light: #EFF6FF;
    --emerald: #059669;
    --emerald-bg: #ECFDF5;
    --amber: #D97706;
    --amber-bg: #FFFBEB;
    --rose: #DC2626;
    --rose-bg: #FEF2F2;
    --border: #E2E8F0;
    --border-input: #CBD5E1;
    --text-main: #0F172A;
    --text-muted: #475569;
}

/* Canvas e cabeçalho */
html, body, .stApp {
    background-color: var(--bg-app) !important;
    color: var(--text-main) !important;
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
}
header[data-testid="stHeader"] {
    background-color: rgba(244, 246, 249, 0.94) !important;
}
header[data-testid="stHeader"] button,
header[data-testid="stHeader"] span,
header[data-testid="stHeader"] svg {
    color: #334155 !important;
    fill: #334155 !important;
}
.block-container {
    padding-top: 1.5rem;
    padding-bottom: 2.5rem;
    max-width: 1380px;
}

/* Contraste forçado no painel principal */
[data-testid="stMain"] h1,
[data-testid="stMain"] h2,
[data-testid="stMain"] h3,
[data-testid="stMain"] h4,
[data-testid="stMain"] strong,
[data-testid="stMain"] .page-title,
[data-testid="stMain"] .card-title {
    color: var(--text-main) !important;
}
[data-testid="stMain"] p,
[data-testid="stMain"] .page-sub,
[data-testid="stMain"] .card-sub,
[data-testid="stMain"] [data-testid="stWidgetLabel"] label,
[data-testid="stMain"] [data-testid="stWidgetLabel"] p,
[data-testid="stMain"] [data-testid="stCaptionContainer"] p,
[data-testid="stMain"] div[role="radiogroup"] label p,
[data-testid="stMain"] [data-testid="stCheckbox"] label p,
[data-testid="stMain"] [data-testid="stToggle"] label p {
    color: #334155 !important;
}

/* Campos de entrada (claro + borda nítida + texto escuro) */
[data-testid="stMain"] [data-baseweb="input"],
[data-testid="stMain"] [data-baseweb="base-input"],
[data-testid="stMain"] [data-baseweb="select"] > div,
[data-testid="stMain"] [data-baseweb="textarea"],
[data-testid="stMain"] [data-testid="stNumberInputContainer"] {
    background-color: #FFFFFF !important;
    border-color: var(--border-input) !important;
    color: #0F172A !important;
    border-radius: 8px;
}
[data-testid="stMain"] [data-baseweb="input"]:focus-within,
[data-testid="stMain"] [data-baseweb="select"] > div:focus-within,
[data-testid="stMain"] [data-baseweb="textarea"]:focus-within {
    border-color: var(--primary) !important;
    box-shadow: 0 0 0 1px var(--primary) !important;
}
[data-testid="stMain"] input,
[data-testid="stMain"] textarea,
[data-testid="stMain"] [data-baseweb="select"] span,
[data-testid="stMain"] [data-baseweb="select"] div {
    color: #0F172A !important;
    -webkit-text-fill-color: #0F172A !important;
}
[data-testid="stMain"] input::placeholder,
[data-testid="stMain"] textarea::placeholder {
    color: #64748B !important;
    -webkit-text-fill-color: #64748B !important;
}
[data-testid="stMain"] [data-baseweb="select"] svg,
[data-testid="stMain"] [data-testid="stDateInput"] svg {
    color: #334155 !important;
    fill: #334155 !important;
}
[data-testid="stMain"] button[data-testid="stNumberInputStepDown"],
[data-testid="stMain"] button[data-testid="stNumberInputStepUp"] {
    background-color: #F1F5F9 !important;
    color: #0F172A !important;
    border-color: var(--border-input) !important;
}
[data-testid="stMain"] button[data-testid="stNumberInputStepDown"] svg,
[data-testid="stMain"] button[data-testid="stNumberInputStepUp"] svg {
    fill: #0F172A !important;
}
[data-testid="stMain"] [data-testid="stFileUploaderDropzone"] {
    background-color: #F8FAFC !important;
    border: 1px dashed var(--border-input) !important;
    color: #0F172A !important;
}
[data-testid="stMain"] [data-testid="stFileUploaderDropzone"] span,
[data-testid="stMain"] [data-testid="stFileUploaderDropzone"] small {
    color: #334155 !important;
}

/* Menus suspensos (dropdowns) e expanders */
div[data-baseweb="popover"],
div[data-baseweb="popover"] ul[role="listbox"],
div[data-baseweb="popover"] [data-baseweb="menu"] {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
}
div[data-baseweb="popover"] li,
div[data-baseweb="popover"] [role="option"] {
    color: #0F172A !important;
    background-color: #FFFFFF !important;
}
div[data-baseweb="popover"] [role="option"]:hover,
div[data-baseweb="popover"] [aria-selected="true"] {
    background-color: #EFF6FF !important;
    color: #1D4ED8 !important;
}
[data-testid="stMain"] [data-testid="stExpander"] {
    background-color: #FFFFFF !important;
    border: 1px solid var(--border) !important;
    border-radius: 10px !important;
}
[data-testid="stMain"] [data-testid="stExpander"] summary,
[data-testid="stMain"] [data-testid="stExpander"] summary p {
    color: #0F172A !important;
    font-weight: 600 !important;
}

/* Sidebar escura executiva */
section[data-testid="stSidebar"] {
    background-color: var(--navy) !important;
    border-right: 1px solid #1E293B;
}
section[data-testid="stSidebar"] > div:first-child {
    padding-top: 1.25rem;
}
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {
    color: #E2E8F0 !important;
}
.sb-brand {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    padding: 0.15rem 0.25rem 1rem 0.25rem;
    margin-bottom: 0.9rem;
    border-bottom: 1px solid rgba(148, 163, 184, 0.2);
}
.sb-logo {
    width: 36px;
    height: 36px;
    border-radius: 10px;
    background: linear-gradient(135deg, #2563EB 0%, #0EA5E9 100%);
    display: flex;
    align-items: center;
    justify-content: center;
    color: #FFFFFF !important;
    font-weight: 800;
    font-size: 1.05rem;
    flex-shrink: 0;
}
.sb-title {
    color: #F8FAFC !important;
    font-weight: 700;
    font-size: 0.98rem;
    line-height: 1.15;
}
.sb-sub {
    color: #94A3B8 !important;
    font-size: 0.72rem;
    letter-spacing: 0.02em;
}
.sb-section {
    color: #94A3B8 !important;
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin: 0.65rem 0 0.4rem 0.3rem;
}
section[data-testid="stSidebar"] div[role="radiogroup"] {
    gap: 0.22rem;
}
section[data-testid="stSidebar"] div[role="radiogroup"] > label {
    width: 100%;
    margin: 0;
    padding: 0.56rem 0.8rem;
    border-radius: 8px;
    border: 1px solid transparent;
    background: transparent !important;
    cursor: pointer;
    transition: background-color 0.12s ease;
}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
    background: rgba(148, 163, 184, 0.14) !important;
}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked),
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has([aria-checked="true"]),
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input[tabindex="0"]) {
    background: #1D4ED8 !important;
    border-color: rgba(96, 165, 250, 0.55) !important;
}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p,
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has([aria-checked="true"]) p,
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input[tabindex="0"]) p {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}
section[data-testid="stSidebar"] input[type="radio"] {
    accent-color: #60A5FA;
}
.sb-ref {
    margin-top: 0.9rem;
    padding: 0.6rem 0.75rem;
    border-radius: 8px;
    background: rgba(30, 41, 59, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.18);
    font-size: 0.76rem;
    color: #CBD5E1 !important;
    text-align: center;
}
.sb-user {
    margin-top: 0.55rem;
    padding: 0.5rem 0.75rem;
    border-radius: 8px;
    background: rgba(29, 78, 216, 0.18);
    border: 1px solid rgba(96, 165, 250, 0.3);
    font-size: 0.78rem;
    color: #E2E8F0 !important;
    text-align: center;
}
section[data-testid="stSidebar"] button {
    background-color: rgba(255, 255, 255, 0.08) !important;
    color: #F1F5F9 !important;
    border: 1px solid rgba(148, 163, 184, 0.35) !important;
    border-radius: 8px !important;
    font-size: 0.82rem !important;
}
section[data-testid="stSidebar"] button:hover {
    background-color: rgba(255, 255, 255, 0.15) !important;
    border-color: rgba(148, 163, 184, 0.6) !important;
}

/* Cabeçalho da página */
.page-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 1rem;
    flex-wrap: wrap;
    padding-bottom: 0.85rem;
    margin-bottom: 1.15rem;
    border-bottom: 1px solid var(--border);
}
.page-title {
    font-size: 1.55rem;
    font-weight: 700;
    color: var(--text-main) !important;
    letter-spacing: -0.02em;
    line-height: 1.2;
    margin: 0;
}
.page-sub {
    font-size: 0.88rem;
    color: var(--text-muted) !important;
    margin: 0.2rem 0 0 0;
}
.page-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    background: #FFFFFF;
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 0.32rem 0.8rem;
    font-size: 0.78rem;
    font-weight: 600;
    color: #334155 !important;
    white-space: nowrap;
}

/* KPI Cards */
.kpi-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 1rem 1.1rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    height: 100%;
    position: relative;
    overflow: hidden;
    margin-bottom: 0.35rem;
}
.kpi-card::before {
    content: "";
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    width: 4px;
    background: var(--accent, #1D4ED8);
}
.kpi-label {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.055em;
    color: var(--text-muted) !important;
    margin-bottom: 0.35rem;
}
.kpi-value {
    font-size: 1.48rem;
    font-weight: 700;
    color: var(--text-main) !important;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    line-height: 1.2;
}
.kpi-foot {
    font-size: 0.78rem;
    color: var(--text-muted) !important;
    margin-top: 0.45rem;
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex-wrap: wrap;
}
.kpi-badge {
    display: inline-block;
    padding: 0.1rem 0.45rem;
    border-radius: 999px;
    font-size: 0.7rem;
    font-weight: 700;
}
.badge-blue { background: #EFF6FF; color: #1D4ED8 !important; }
.badge-green { background: #ECFDF5; color: #059669 !important; }
.badge-amber { background: #FFFBEB; color: #B45309 !important; }
.badge-red { background: #FEF2F2; color: #DC2626 !important; }
.badge-slate { background: #F1F5F9; color: #475569 !important; }

/* Card strip compacto */
.info-strip {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0.85rem 1.1rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    flex-wrap: wrap;
    margin-bottom: 0.9rem;
}
.info-main {
    font-size: 0.96rem;
    font-weight: 700;
    color: var(--text-main) !important;
}
.info-meta {
    font-size: 0.8rem;
    color: var(--text-muted) !important;
    margin-top: 0.15rem;
}

/* Cards de Cobrança */
.charge-card {
    background: #FFFFFF;
    border: 1px solid var(--border);
    border-left: 4px solid var(--accent, #1D4ED8);
    border-radius: 10px;
    padding: 0.9rem 1.1rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    flex-wrap: wrap;
    margin-bottom: 0.45rem;
}
.charge-name {
    font-size: 0.98rem;
    font-weight: 700;
    color: #0F172A !important;
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
}
.charge-meta {
    font-size: 0.8rem;
    color: #475569 !important;
    margin-top: 0.2rem;
}
.charge-right {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    flex-wrap: wrap;
    margin-left: auto;
}
.charge-amount-wrap {
    text-align: right;
}
.charge-amount-label {
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748B !important;
}
.charge-amount {
    font-size: 1.18rem;
    font-weight: 800;
    color: #0F172A !important;
    font-variant-numeric: tabular-nums;
}
.charge-sub-val {
    font-size: 0.74rem;
    color: #475569 !important;
    font-variant-numeric: tabular-nums;
}

.wa-link {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    text-decoration: none !important;
    background: #ECFDF5;
    color: #047857 !important;
    border: 1px solid #A7F3D0;
    border-radius: 8px;
    padding: 0.45rem 0.85rem;
    font-size: 0.82rem;
    font-weight: 600;
    white-space: nowrap;
}
.wa-link:hover {
    background: #D1FAE5;
}

/* Cards nativos st.container(border=True) */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: var(--surface) !important;
    border: 1px solid var(--border) !important;
    border-radius: 12px !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

/* Seções */
.card-title {
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--text-main) !important;
    margin: 0 0 0.15rem 0;
}
.card-sub {
    font-size: 0.78rem;
    color: var(--text-muted) !important;
    margin: 0 0 0.7rem 0;
}

/* Abas limpas */
div[data-baseweb="tab-list"] {
    gap: 0.35rem;
    border-bottom: 1px solid var(--border);
}
button[data-baseweb="tab"] {
    border-radius: 8px 8px 0 0;
    padding: 0.5rem 0.95rem;
    font-weight: 600;
    font-size: 0.86rem;
    color: #475569 !important;
}
button[data-baseweb="tab"][aria-selected="true"] {
    color: var(--primary) !important;
}

/* Estado vazio elegante */
.empty-box {
    background: var(--surface);
    border: 1px dashed #CBD5E1;
    border-radius: 12px;
    padding: 2rem 1.5rem;
    text-align: center;
    color: var(--text-muted) !important;
}
.empty-title {
    font-size: 1rem;
    font-weight: 700;
    color: var(--text-main) !important;
    margin-bottom: 0.25rem;
}

/* Botões principais e secundários */
[data-testid="stMain"] button[kind="primary"],
[data-testid="stMain"] button[data-testid="stBaseButton-primary"],
[data-testid="stMain"] button[data-testid="baseButton-primary"],
[data-testid="stMain"] button[data-testid="stFormSubmitButton"] {
    background-color: var(--primary) !important;
    border-color: var(--primary) !important;
    color: #FFFFFF !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
}
[data-testid="stMain"] button[kind="primary"] p,
[data-testid="stMain"] button[data-testid="stBaseButton-primary"] p,
[data-testid="stMain"] button[data-testid="baseButton-primary"] p,
[data-testid="stMain"] button[data-testid="stFormSubmitButton"] p {
    color: #FFFFFF !important;
}
[data-testid="stMain"] button[kind="primary"]:hover,
[data-testid="stMain"] button[data-testid="stBaseButton-primary"]:hover,
[data-testid="stMain"] button[data-testid="baseButton-primary"]:hover,
[data-testid="stMain"] button[data-testid="stFormSubmitButton"]:hover {
    background-color: var(--primary-hover) !important;
    border-color: var(--primary-hover) !important;
}
[data-testid="stMain"] button[kind="secondary"],
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"],
[data-testid="stMain"] button[data-testid="baseButton-secondary"] {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    border: 1px solid var(--border-input) !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
}
[data-testid="stMain"] button[kind="secondary"] p,
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"] p,
[data-testid="stMain"] button[data-testid="baseButton-secondary"] p {
    color: #0F172A !important;
}

/* Lista de próximas capitalizações */
.agenda-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0.55rem 0.15rem;
    border-bottom: 1px solid #F1F5F9;
    gap: 0.75rem;
}
.agenda-row:last-child {
    border-bottom: none;
}
.agenda-name {
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--text-main) !important;
}
.agenda-meta {
    font-size: 0.75rem;
    color: var(--text-muted) !important;
}
.agenda-val {
    font-size: 0.86rem;
    font-weight: 700;
    color: #059669 !important;
    font-variant-numeric: tabular-nums;
    text-align: right;
}

/* Ajustes para tela de celular */
@media (max-width: 768px) {
    .block-container {
        padding-top: 1rem;
        padding-left: 0.85rem;
        padding-right: 0.85rem;
    }
    .page-title {
        font-size: 1.3rem;
    }
    .kpi-value {
        font-size: 1.28rem;
    }
    .charge-right {
        margin-left: 0;
        width: 100%;
        justify-content: space-between;
    }
    .charge-amount-wrap {
        text-align: left;
    }
}

#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
</style>
""",
    unsafe_allow_html=True,
)


# ------------------------------------------------------------------
# FUSO HORÁRIO DO BRASIL (EVITA VIRAR O DIA ÀS 21h EM SERVIDORES UTC)
# ------------------------------------------------------------------
def hoje_brasil() -> date:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Fortaleza")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


# ------------------------------------------------------------------
# AUTENTICAÇÃO PERSISTENTE (NÃO PERDE O USUÁRIO AO RECARREGAR)
# ------------------------------------------------------------------
def _obter_segredo(chave: str) -> str | None:
    val = os.getenv(chave)
    if val:
        return str(val).strip()
    try:
        v = st.secrets.get(chave)
        return str(v).strip() if v is not None and str(v).strip() else None
    except Exception:
        return None


def _chave_sessao(usuario_cfg: str, senha_cfg: str) -> bytes:
    segredo = _obter_segredo("SESSION_SECRET") or f"{usuario_cfg}:{senha_cfg}:gestor-mutuos-v1"
    return hashlib.sha256(segredo.encode("utf-8")).digest()


def _gerar_token_sessao(usuario: str, chave: bytes, dias: int = 30) -> str:
    payload_bytes = json.dumps(
        {"u": usuario, "exp": int(time.time()) + dias * 86400},
        separators=(",", ":"),
    ).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig_bytes = hmac.new(chave, payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig_bytes).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def _validar_token_sessao(token: str, chave: bytes) -> str | None:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        esperada = base64.urlsafe_b64encode(
            hmac.new(chave, payload_b64.encode("ascii"), hashlib.sha256).digest()
        ).decode("ascii").rstrip("=")
        if not hmac.compare_digest(sig_b64.encode("utf-8"), esperada.encode("utf-8")):
            return None
        padding = "=" * (-len(payload_b64) % 4)
        dados = json.loads(base64.urlsafe_b64decode(payload_b64 + padding).decode("utf-8"))
        if int(dados.get("exp", 0)) <= int(time.time()):
            return None
        usuario = str(dados.get("u", "")).strip()
        return usuario or None
    except Exception:
        return None


def exigir_login() -> str:
    senha_cfg = _obter_segredo("APP_PASSWORD")
    usuario_cfg = _obter_segredo("APP_USER") or ""

    if not senha_cfg:
        st.error(
            "Configuração de acesso ausente: defina `APP_PASSWORD` (e opcionalmente `APP_USER`) "
            "no arquivo `.streamlit/secrets.toml` local ou em *Secrets* no Streamlit Community Cloud."
        )
        st.stop()

    chave = _chave_sessao(usuario_cfg, senha_cfg)

    if st.session_state.get("autenticado") and st.session_state.get("usuario_logado"):
        return st.session_state["usuario_logado"]

    # Restaura automaticamente o usuário conectado via token assinado (sobrevive a F5 e volta do WhatsApp)
    token_url = st.query_params.get("s")
    if isinstance(token_url, list):
        token_url = token_url[0] if token_url else None
    if token_url:
        usuario_token = _validar_token_sessao(token_url, chave)
        if usuario_token and (
            not usuario_cfg
            or hmac.compare_digest(
                usuario_token.lower().encode("utf-8"),
                usuario_cfg.lower().encode("utf-8"),
            )
        ):
            st.session_state["autenticado"] = True
            st.session_state["usuario_logado"] = usuario_token
            return usuario_token
        if "s" in st.query_params:
            del st.query_params["s"]

    _, col_centro, _ = st.columns([1, 1.35, 1])
    with col_centro:
        st.write("")
        with st.container(border=True):
            st.markdown(
                '<div style="text-align:center;margin-bottom:0.9rem;">'
                '<div class="sb-logo" style="margin:0 auto 0.55rem auto;width:44px;height:44px;font-size:1.25rem;">M</div>'
                '<div class="page-title" style="font-size:1.35rem;">Gestor de Mútuos</div>'
                '<div class="page-sub">Acesso restrito · Entre para continuar</div>'
                '</div>',
                unsafe_allow_html=True,
            )
            with st.form("form_login"):
                if usuario_cfg:
                    u_digitado = st.text_input("Usuário", placeholder="Seu usuário")
                else:
                    u_digitado = ""
                s_digitada = st.text_input("Senha", type="password", placeholder="Sua senha")
                manter = st.checkbox(
                    "Manter conectado neste aparelho (30 dias)",
                    value=True,
                    help="Salva um token assinado na URL para não deslogar ao atualizar ou voltar do WhatsApp.",
                )
                entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)

            if entrar:
                u_ok = (
                    not usuario_cfg
                    or hmac.compare_digest(
                        u_digitado.strip().lower().encode("utf-8"),
                        usuario_cfg.strip().lower().encode("utf-8"),
                    )
                )
                s_ok = hmac.compare_digest(
                    s_digitada.encode("utf-8"),
                    senha_cfg.encode("utf-8"),
                )
                if u_ok and s_ok:
                    usuario_final = usuario_cfg if usuario_cfg else "Administrador"
                    st.session_state["autenticado"] = True
                    st.session_state["usuario_logado"] = usuario_final
                    if manter:
                        st.query_params["s"] = _gerar_token_sessao(usuario_final, chave, dias=30)
                    st.rerun()
                else:
                    st.error("Usuário ou senha incorretos." if usuario_cfg else "Senha incorreta.")
    st.stop()


# Exige login ANTES de inicializar ou consultar o banco
usuario_logado = exigir_login()


# ------------------------------------------------------------------
# INICIALIZAÇÃO DO BANCO E CACHE
# ------------------------------------------------------------------
@st.cache_resource
def inicializar_banco():
    init_db()
    return True


inicializar_banco()

if "db_version" not in st.session_state:
    st.session_state["db_version"] = 0


def invalidar_cache():
    st.session_state["db_version"] += 1


def notificar(msg: str):
    invalidar_cache()
    st.session_state["flash_msg"] = msg
    st.rerun()


# ------------------------------------------------------------------
# UTILITÁRIOS PUROS
# ------------------------------------------------------------------
DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def fmt_brl_sinal(valor) -> str:
    v = float(valor or 0)
    if v > 0:
        return f"+ {fmt_brl(v)}"
    if v < 0:
        return fmt_brl(v)
    return "-"


def fmt_pct(valor: float, casas: int = 1) -> str:
    return f"{valor:,.{casas}f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def normalizar(texto) -> str:
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("utf-8")
    return s.lower().strip()


def apenas_digitos(texto) -> str:
    return "".join(ch for ch in str(texto or "") if ch.isdigit())


def link_whatsapp(telefone: str | None, modo_wa: str = "Celular (App)") -> str | None:
    d = apenas_digitos(telefone).lstrip("0")
    if len(d) < 10:
        return None
    if len(d) in (10, 11):
        d = "55" + d
    if modo_wa == "PC (Web)":
        return f"https://web.whatsapp.com/send?phone={d}"
    return f"https://wa.me/{d}"


def link_whatsapp_mensagem(
    telefone: str | None,
    mensagem: str,
    modo_wa: str = "Celular (App)",
) -> str | None:
    base = link_whatsapp(telefone, modo_wa)
    if not base:
        return None
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}text={quote(mensagem)}"


def norm_period(p: str) -> str:
    return str(p or "MENSAL").strip().upper().replace("Á", "A")


def label_period(p: str) -> str:
    mapa = {"DIARIO": "Diária", "SEMANAL": "Semanal", "MENSAL": "Mensal"}
    return mapa.get(norm_period(p), str(p).capitalize())


def corresponde_item(termo: str, obj_id: int, busca_blob: str, digitos_blob: str) -> bool:
    t = normalizar(termo)
    if not t:
        return True
    if t.startswith("#") and t[1:].isdigit():
        return str(obj_id) == t[1:]
    if t.isdigit() and str(obj_id) == t:
        return True
    if t in busca_blob:
        return True
    t_dig = apenas_digitos(t)
    if t_dig and len(t_dig) >= 3 and t_dig in digitos_blob:
        return True
    return False


def to_decimal_seguro(valor_float) -> Decimal:
    return arredondar(Decimal(f"{float(valor_float):.2f}"))


def parse_decimal_excel(val) -> Decimal:
    if pd.isna(val):
        raise ValueError("Valor numérico vazio.")
    if isinstance(val, (int, float, Decimal)):
        return Decimal(str(val))
    s = str(val).strip().replace("R$", "").replace(" ", "")
    if not s:
        raise ValueError("Valor numérico vazio.")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    return Decimal(s)


def parse_data_excel(val) -> date:
    if pd.isna(val):
        raise ValueError("Data vazia.")
    if isinstance(val, date) and not hasattr(val, "hour"):
        return val
    if hasattr(val, "date"):
        return val.date()
    s = str(val).strip()
    if not s:
        raise ValueError("Data vazia.")
    return pd.to_datetime(s, dayfirst=("/" in s)).date()


def pct_recuperado(valor_inicial: float, juros: float, ajustes: float, pago: float) -> float:
    base = max(0.0, valor_inicial + juros + max(0.0, ajustes))
    if base <= 0:
        return 100.0 if pago > 0 else 0.0
    return min(100.0, max(0.0, (pago / base) * 100.0))


def montar_mensagem_cobranca(
    contrato: dict,
    data_venc: date,
    valor_juro: float,
    data_referencia: date,
    em_atraso: bool = False,
) -> str:
    nome_limpo = contrato["cliente_nome"].strip()
    primeiro_nome = nome_limpo.split()[0] if nome_limpo else "cliente"
    desc = contrato["descricao"].strip()
    ref_txt = f" ({desc})" if desc else ""
    dt_txt = data_venc.strftime("%d/%m/%Y")
    juro_txt = fmt_brl(valor_juro)
    saldo_txt = fmt_brl(contrato["saldo_devedor"])
    hoje_ref = hoje_brasil()

    if em_atraso:
        dias = (data_referencia - data_venc).days
        return (
            f"Olá, {primeiro_nome}! Tudo bem? Consta em aberto o juro referente ao "
            f"vencimento de {dt_txt} ({dias} dia(s)) do contrato #{contrato['id']}{ref_txt}, "
            f"no valor pendente de {juro_txt} (saldo atualizado: {saldo_txt}). "
            f"Quando puder, me avise para alinharmos!"
        )
    if data_venc == hoje_ref:
        quando_txt = f"hoje ({dt_txt}) vence"
    elif data_venc < hoje_ref:
        quando_txt = f"no dia {dt_txt} venceu"
    else:
        quando_txt = f"no dia {dt_txt} vence"
    return (
        f"Olá, {primeiro_nome}! Tudo bem? Passando para lembrar que {quando_txt} "
        f"o juro do contrato #{contrato['id']}{ref_txt}, no valor de {juro_txt} "
        f"(saldo atualizado: {saldo_txt}). Qualquer dúvida, fico à disposição!"
    )


# ------------------------------------------------------------------
# COMPONENTES VISUAIS
# ------------------------------------------------------------------
def render_header(titulo: str, subtitulo: str, pill: str = ""):
    pill_html = f'<span class="page-pill">{html.escape(pill)}</span>' if pill else ""
    st.markdown(
        f'<div class="page-head"><div><h1 class="page-title">{html.escape(titulo)}</h1>'
        f'<p class="page-sub">{html.escape(subtitulo)}</p></div>{pill_html}</div>',
        unsafe_allow_html=True,
    )


def render_kpi(label: str, valor: str, rodape: str = "", badge: str = "", badge_cor: str = "blue", accent: str = "#1D4ED8"):
    badge_html = (
        f'<span class="kpi-badge badge-{badge_cor}">{html.escape(badge)}</span>' if badge else ""
    )
    foot_html = ""
    if badge or rodape:
        foot_html = f'<div class="kpi-foot">{badge_html}<span>{html.escape(rodape)}</span></div>'
    st.markdown(
        f'<div class="kpi-card" style="--accent:{accent};">'
        f'<div class="kpi-label">{html.escape(label)}</div>'
        f'<div class="kpi-value">{html.escape(valor)}</div>'
        f'{foot_html}</div>',
        unsafe_allow_html=True,
    )


def render_vazio(titulo: str, subtitulo: str):
    st.markdown(
        f'<div class="empty-box"><div class="empty-title">{html.escape(titulo)}</div>'
        f'<div>{html.escape(subtitulo)}</div></div>',
        unsafe_allow_html=True,
    )


def estilizar_fig(fig: go.Figure, titulo: str, y_prefix: str = "R$ ") -> go.Figure:
    fig.update_layout(
        title=dict(text=titulo, font=dict(size=14, color="#0F172A"), x=0, xanchor="left"),
        font=dict(family="Segoe UI, -apple-system, BlinkMacSystemFont, Roboto, sans-serif", color="#334155", size=12),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#FFFFFF",
        separators=",.",
        margin=dict(l=12, r=12, t=44, b=16),
        height=320,
        legend=dict(orientation="h", yanchor="bottom", y=-0.24, xanchor="center", x=0.5, font=dict(size=11)),
        hovermode="x unified",
        xaxis=dict(showgrid=False, linecolor="#E2E8F0", tickfont=dict(size=11, color="#64748B")),
        yaxis=dict(
            showgrid=True,
            gridcolor="#F1F5F9",
            zerolinecolor="#E2E8F0",
            tickprefix=y_prefix,
            tickfont=dict(size=11, color="#64748B"),
        ),
    )
    return fig


def gerar_excel_bytes(abas: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome_aba, df in abas.items():
            df.to_excel(writer, sheet_name=nome_aba[:31], index=False)
    return buf.getvalue()


# ------------------------------------------------------------------
# CAMADA DE DADOS EM CACHE (EAGER LOADING — ZERO N+1)
# ------------------------------------------------------------------
@st.cache_data(show_spinner=False, ttl=120)
def carregar_snapshot(db_version: int, data_ref_iso: str, modo_wa: str) -> dict:
    data_ref = date.fromisoformat(data_ref_iso)

    with SessionLocal() as db:
        clientes_orm = db.query(Cliente).order_by(Cliente.nome).all()
        contratos_orm = (
            db.query(Contrato)
            .options(
                joinedload(Contrato.cliente),
                selectinload(Contrato.pagamentos),
                selectinload(Contrato.ajustes),
            )
            .order_by(Contrato.cliente_id, Contrato.id)
            .all()
        )

        clientes_map = {}
        for cli in clientes_orm:
            blob = normalizar(f"#{cli.id} {cli.nome} {cli.cpf_cnpj or ''} {cli.telefone or ''} {cli.email or ''} {cli.observacoes or ''}")
            dig = apenas_digitos(f"{cli.cpf_cnpj or ''} {cli.telefone or ''}")
            clientes_map[cli.id] = {
                "id": cli.id,
                "nome": cli.nome,
                "cpf_cnpj": cli.cpf_cnpj or "",
                "telefone": cli.telefone or "",
                "whatsapp_url": link_whatsapp(cli.telefone, modo_wa),
                "email": cli.email or "",
                "observacoes": cli.observacoes or "",
                "busca_blob": blob,
                "digitos_blob": dig,
                "qtd_contratos": 0,
                "qtd_ativos": 0,
                "inicial_total": 0.0,
                "juros_total": 0.0,
                "pago_total": 0.0,
                "saldo_total": 0.0,
            }

        contratos = []
        totais = {
            "inicial": 0.0,
            "juros": 0.0,
            "pago": 0.0,
            "ajustes": 0.0,
            "saldo": 0.0,
            "juro_prox_ciclo": 0.0,
            "ativos": 0,
            "quitados": 0,
        }

        for c in contratos_orm:
            cli = c.cliente
            pags = [
                {"data": p.data_pagamento, "valor": p.valor}
                for p in sorted(c.pagamentos, key=lambda x: (x.data_pagamento, x.id))
            ]
            ajs = [
                {"data": a.data_ajuste, "tipo": a.tipo, "valor": a.valor, "motivo": a.motivo or ""}
                for a in sorted(c.ajustes, key=lambda x: (x.data_ajuste, x.id))
            ]
            r = calcular_evolucao_saldo(
                valor_inicial=c.valor_inicial,
                taxa_percentual=c.taxa_juros,
                data_inicio=c.data_inicio,
                periodicidade=c.periodicidade,
                pagamentos=pags,
                data_referencia=data_ref,
                ajustes=ajs,
            )

            mensal = {}
            juro_no_dia = 0.0
            ultima_cap_data = None
            ultima_cap_valor = 0.0
            for e in r["extrato"]:
                mes = e["data"].strftime("%Y-%m")
                bucket = mensal.get(mes)
                if bucket is None:
                    bucket = {
                        "novo_capital": 0.0,
                        "juro_gerado": 0.0,
                        "valor_pago": 0.0,
                        "ajustes": 0.0,
                        "delta_saldo": 0.0,
                    }
                    mensal[mes] = bucket
                if e["evento"] == "Início do contrato":
                    bucket["novo_capital"] += float(c.valor_inicial)
                j_per = float(e["juro_periodo"])
                bucket["juro_gerado"] += j_per
                bucket["valor_pago"] += float(e["valor_pago"])
                bucket["ajustes"] += float(e["ajuste_liquido"])
                bucket["delta_saldo"] += float(e["delta_saldo"])

                if str(e["evento"]).startswith("Juro (") and j_per > 0:
                    ultima_cap_data = e["data"]
                    ultima_cap_valor = j_per
                    if e["data"] == data_ref:
                        juro_no_dia += j_per

            pags_ate_ref = [p for p in pags if p["data"] <= data_ref]
            pago_no_dia = sum(float(p["valor"]) for p in pags_ate_ref if p["data"] == data_ref)
            pago_desde_ultima_cap = (
                sum(float(p["valor"]) for p in pags_ate_ref if p["data"] >= ultima_cap_data)
                if ultima_cap_data is not None else 0.0
            )
            ultimo_pag_data = pags_ate_ref[-1]["data"] if pags_ate_ref else None
            ultimo_pag_valor = float(pags_ate_ref[-1]["valor"]) if pags_ate_ref else 0.0

            v_ini = float(c.valor_inicial)
            v_jur = float(r["total_juros"])
            v_pag = float(r["total_pago"])
            v_aj = float(r["total_ajustes"])
            v_sal = float(r["saldo_devedor"])
            v_prox = float(r["juro_proximo_periodo"])
            p_limpa = norm_period(c.periodicidade)
            ativo = v_sal > 0.005

            busca_blob = normalizar(
                f"#{c.id} {c.descricao or ''} {c.observacoes or ''} {p_limpa} {label_period(p_limpa)} "
                f"{c.data_inicio.strftime('%d/%m/%Y')} {float(c.taxa_juros):.2f}% {float(c.taxa_juros):g}% "
                f"{cli.nome} {cli.cpf_cnpj or ''} {cli.telefone or ''} {cli.email or ''} {cli.observacoes or ''}"
            )
            dig_blob = apenas_digitos(f"{cli.cpf_cnpj or ''} {cli.telefone or ''}")

            item = {
                "id": c.id,
                "cliente_id": c.cliente_id,
                "cliente_nome": cli.nome,
                "cliente_cpf": cli.cpf_cnpj or "",
                "cliente_tel": cli.telefone or "",
                "cliente_email": cli.email or "",
                "whatsapp_url": link_whatsapp(cli.telefone, modo_wa),
                "descricao": c.descricao or "",
                "observacoes": c.observacoes or "",
                "data_inicio": c.data_inicio,
                "valor_inicial": v_ini,
                "taxa_juros": float(c.taxa_juros),
                "periodicidade": p_limpa,
                "saldo_devedor": v_sal,
                "total_juros": v_jur,
                "total_pago": v_pag,
                "total_ajustes": v_aj,
                "juro_proximo_periodo": v_prox,
                "proxima_capitalizacao": r["proxima_capitalizacao"],
                "juro_no_dia": juro_no_dia,
                "ultima_cap_data": ultima_cap_data,
                "ultima_cap_valor": ultima_cap_valor,
                "pago_no_dia": pago_no_dia,
                "pago_desde_ultima_cap": pago_desde_ultima_cap,
                "ultimo_pag_data": ultimo_pag_data,
                "ultimo_pag_valor": ultimo_pag_valor,
                "recuperado_pct": pct_recuperado(v_ini, v_jur, v_aj, v_pag),
                "ativo": ativo,
                "qtd_pagamentos": len(c.pagamentos),
                "qtd_ajustes": len(c.ajustes),
                "mensal": mensal,
                "busca_blob": busca_blob,
                "digitos_blob": dig_blob,
            }
            contratos.append(item)

            cm = clientes_map[c.cliente_id]
            cm["qtd_contratos"] += 1
            cm["qtd_ativos"] += 1 if ativo else 0
            cm["inicial_total"] += v_ini
            cm["juros_total"] += v_jur
            cm["pago_total"] += v_pag
            cm["saldo_total"] += v_sal

            totais["inicial"] += v_ini
            totais["juros"] += v_jur
            totais["pago"] += v_pag
            totais["ajustes"] += v_aj
            totais["saldo"] += v_sal
            if ativo:
                totais["ativos"] += 1
                totais["juro_prox_ciclo"] += v_prox
            else:
                totais["quitados"] += 1

    return {
        "data_ref": data_ref,
        "clientes": list(clientes_map.values()),
        "clientes_by_id": clientes_map,
        "contratos": contratos,
        "totais": totais,
    }


@st.cache_data(show_spinner=False, ttl=120)
def carregar_detalhe_contrato(db_version: int, contrato_id: int, data_ref_iso: str) -> dict | None:
    data_ref = date.fromisoformat(data_ref_iso)
    with SessionLocal() as db:
        c = (
            db.query(Contrato)
            .options(
                joinedload(Contrato.cliente),
                selectinload(Contrato.pagamentos),
                selectinload(Contrato.ajustes),
            )
            .filter(Contrato.id == contrato_id)
            .first()
        )
        if not c:
            return None

        pags_calc = [
            {"data": p.data_pagamento, "valor": p.valor}
            for p in sorted(c.pagamentos, key=lambda x: (x.data_pagamento, x.id))
        ]
        ajs_calc = [
            {"data": a.data_ajuste, "tipo": a.tipo, "valor": a.valor, "motivo": a.motivo or ""}
            for a in sorted(c.ajustes, key=lambda x: (x.data_ajuste, x.id))
        ]
        r = calcular_evolucao_saldo(
            valor_inicial=c.valor_inicial,
            taxa_percentual=c.taxa_juros,
            data_inicio=c.data_inicio,
            periodicidade=c.periodicidade,
            pagamentos=pags_calc,
            data_referencia=data_ref,
            ajustes=ajs_calc,
        )

        pag_rows = [
            {"id": p.id, "data": p.data_pagamento, "valor": float(p.valor), "observacao": p.observacao or ""}
            for p in sorted(c.pagamentos, key=lambda x: (x.data_pagamento, x.id), reverse=True)
        ]
        aj_rows = [
            {"id": a.id, "data": a.data_ajuste, "tipo": a.tipo, "valor": float(a.valor), "motivo": a.motivo or ""}
            for a in sorted(c.ajustes, key=lambda x: (x.data_ajuste, x.id), reverse=True)
        ]
        extrato = [
            {
                "data": e["data"],
                "evento": e["evento"],
                "juro_periodo": float(e["juro_periodo"]),
                "valor_pago": float(e["valor_pago"]),
                "ajuste_liquido": float(e["ajuste_liquido"]),
                "saldo": float(e["saldo"]),
            }
            for e in r["extrato"]
        ]
        return {
            "saldo_devedor": float(r["saldo_devedor"]),
            "total_juros": float(r["total_juros"]),
            "total_pago": float(r["total_pago"]),
            "total_ajustes": float(r["total_ajustes"]),
            "juro_proximo_periodo": float(r["juro_proximo_periodo"]),
            "proxima_capitalizacao": r["proxima_capitalizacao"],
            "pagamentos": pag_rows,
            "ajustes": aj_rows,
            "extrato": extrato,
        }


def consolidar_mensal(contratos: list[dict]) -> pd.DataFrame:
    agg: dict[str, dict] = {}
    for c in contratos:
        for mes, b in c["mensal"].items():
            alvo = agg.get(mes)
            if alvo is None:
                alvo = {"novo_capital": 0.0, "juro_gerado": 0.0, "valor_pago": 0.0, "ajustes": 0.0, "delta_saldo": 0.0}
                agg[mes] = alvo
            for k in alvo:
                alvo[k] += b[k]

    if not agg:
        return pd.DataFrame()

    df = pd.DataFrame([{"mes": m, **vals} for m, vals in sorted(agg.items())])
    df["aumento_capital"] = df["juro_gerado"]
    df["aumento_capital_acumulado"] = df["aumento_capital"].cumsum()
    df["saldo_devedor_fim_mes"] = df["delta_saldo"].cumsum()
    return df


def render_extrato_otimizado(extrato: list[dict], key_prefix: str, nome_arquivo: str):
    total_linhas = len(extrato)
    limite = 150
    mostrar_tudo = False
    if total_linhas > limite:
        col_ex1, col_ex2 = st.columns([3, 1])
        col_ex1.caption(f"Exibindo os últimos **{limite}** de **{total_linhas}** movimentos para manter a tela instantânea.")
        mostrar_tudo = col_ex2.toggle("Mostrar tudo", key=f"all_ext_{key_prefix}")

    fatia = extrato if mostrar_tudo or total_linhas <= limite else extrato[-limite:]
    df_ext = pd.DataFrame([
        {
            "Data": e["data"],
            "Evento": e["evento"],
            "Juro (R$)": e["juro_periodo"],
            "Pagamento (R$)": e["valor_pago"],
            "Ajuste (R$)": e["ajuste_liquido"],
            "Saldo Devedor": e["saldo"],
        }
        for e in reversed(fatia)
    ])
    st.dataframe(
        df_ext,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Data": st.column_config.DateColumn("Data", format="DD/MM/YYYY"),
            "Juro (R$)": st.column_config.NumberColumn("Juro do Período", format="R$ %.2f"),
            "Pagamento (R$)": st.column_config.NumberColumn("Pagamento", format="R$ %.2f"),
            "Ajuste (R$)": st.column_config.NumberColumn("Ajuste", format="R$ %.2f"),
            "Saldo Devedor": st.column_config.NumberColumn("Saldo Devedor", format="R$ %.2f"),
        },
    )

    df_full = pd.DataFrame([
        {
            "Data": e["data"].strftime("%d/%m/%Y"),
            "Evento": e["evento"],
            "Juro_Periodo": e["juro_periodo"],
            "Pagamento": e["valor_pago"],
            "Ajuste": e["ajuste_liquido"],
            "Saldo_Devedor": e["saldo"],
        }
        for e in extrato
    ])
    st.download_button(
        "Exportar extrato completo (.xlsx)",
        data=gerar_excel_bytes({"Extrato": df_full}),
        file_name=nome_arquivo,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"dl_ext_{key_prefix}",
    )


def render_tabela_contratos(contratos: list[dict], height: int | None = None):
    df = pd.DataFrame([
        {
            "ID": f"#{c['id']}",
            "Cliente": c["cliente_nome"],
            "Referência": c["descricao"] or f"Contrato #{c['id']}",
            "Início": c["data_inicio"],
            "Taxa": f"{c['taxa_juros']:.2f}% ({label_period(c['periodicidade'])})",
            "Capital Inicial": c["valor_inicial"],
            "Total Pago": c["total_pago"],
            "Recuperado": c["recuperado_pct"],
            "Próx. Juro": c["juro_proximo_periodo"],
            "Saldo Devedor": c["saldo_devedor"],
            "Situação": "Em aberto" if c["ativo"] else "Quitado",
        }
        for c in contratos
    ])
    kwargs = {"use_container_width": True, "hide_index": True}
    if height:
        kwargs["height"] = height
    st.dataframe(
        df,
        column_config={
            "ID": st.column_config.TextColumn("ID", width="small"),
            "Início": st.column_config.DateColumn("Início", format="DD/MM/YYYY"),
            "Capital Inicial": st.column_config.NumberColumn("Inicial", format="R$ %.2f"),
            "Total Pago": st.column_config.NumberColumn("Pago", format="R$ %.2f"),
            "Recuperado": st.column_config.ProgressColumn("Recuperado", min_value=0, max_value=100, format="%.0f%%"),
            "Próx. Juro": st.column_config.NumberColumn("Próx. Juro", format="R$ %.2f"),
            "Saldo Devedor": st.column_config.NumberColumn("Saldo Devedor", format="R$ %.2f"),
            "Situação": st.column_config.TextColumn("Situação", width="small"),
        },
        **kwargs,
    )


def render_item_cobranca(
    c: dict,
    secao: str,
    data_ref: date,
    data_venc: date,
    valor_juro: float,
    valor_pendente: float,
    badge_txt: str,
    badge_cor: str,
    accent: str,
    em_atraso: bool = False,
    modo_wa: str = "Celular (App)",
):
    msg_wa = montar_mensagem_cobranca(
        contrato=c,
        data_venc=data_venc,
        valor_juro=valor_pendente if valor_pendente > 0.005 else valor_juro,
        data_referencia=data_ref,
        em_atraso=em_atraso,
    )
    wa_url = link_whatsapp_mensagem(c["cliente_tel"], msg_wa, modo_wa)
    if wa_url:
        acao_wa = f'<a class="wa-link" href="{html.escape(wa_url)}" target="_blank">Cobrar no WhatsApp</a>'
    else:
        acao_wa = '<span class="kpi-badge badge-slate">Sem WhatsApp</span>'

    if c["ultimo_pag_data"] is not None:
        ult_pag_txt = f"Último pag.: {c['ultimo_pag_data'].strftime('%d/%m/%Y')} ({fmt_brl(c['ultimo_pag_valor'])})"
    else:
        ult_pag_txt = "Sem pagamentos registrados"

    desc_txt = c["descricao"] or "Sem referência"
    lbl_valor = "Pendente do juro" if valor_pendente > 0.005 else "Juro do ciclo (pago)"
    val_exib = valor_pendente if valor_pendente > 0.005 else valor_juro

    st.markdown(
        f'<div class="charge-card" style="--accent:{accent};">'
        f'<div>'
        f'<div class="charge-name">{html.escape(c["cliente_nome"])} '
        f'<span class="kpi-badge badge-{badge_cor}">{html.escape(badge_txt)}</span></div>'
        f'<div class="charge-meta">#{c["id"]} · {html.escape(desc_txt)} · '
        f'Vencimento: <strong>{data_venc.strftime("%d/%m/%Y")}</strong> ({label_period(c["periodicidade"])} · {c["taxa_juros"]:.2f}%)</div>'
        f'<div class="charge-meta">{html.escape(ult_pag_txt)}</div>'
        f'</div>'
        f'<div class="charge-right">'
        f'<div class="charge-amount-wrap">'
        f'<div class="charge-amount-label">{html.escape(lbl_valor)}</div>'
        f'<div class="charge-amount">{html.escape(fmt_brl(val_exib))}</div>'
        f'<div class="charge-sub-val">Saldo atualizado: {html.escape(fmt_brl(c["saldo_devedor"]))}</div>'
        f'</div>'
        f'{acao_wa}'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    with st.expander(f"Baixa rápida / Copiar mensagem — #{c['id']} {c['cliente_nome']}"):
        st.caption("Mensagem pronta para enviar (clique no ícone de copiar no canto direito do quadro):")
        st.code(msg_wa, language=None)
        if valor_pendente > 0.005:
            with st.form(key=f"form_cob_pag_{secao}_{c['id']}_{data_ref.isoformat()}", clear_on_submit=True):
                pc1, pc2, pc3, pc4 = st.columns([1.1, 1.1, 2, 1.2])
                dt_p = pc1.date_input("Data do pagamento", value=data_ref, format="DD/MM/YYYY")
                vl_p = pc2.number_input("Valor pago (R$)", min_value=0.01, value=float(round(valor_pendente, 2)), step=10.0)
                ob_p = pc3.text_input("Observação", value=f"Juro venc. {data_venc.strftime('%d/%m/%Y')}")
                pc4.write("")
                enviado = pc4.form_submit_button("Registrar baixa", type="primary", use_container_width=True)
                if enviado:
                    with SessionLocal() as db:
                        db.add(Pagamento(
                            contrato_id=c["id"],
                            data_pagamento=dt_p,
                            valor=to_decimal_seguro(vl_p),
                            observacao=ob_p.strip() or None,
                        ))
                        db.commit()
                    notificar(f"Pagamento de {fmt_brl(vl_p)} registrado para {c['cliente_nome']} (#{c['id']}).")


# ------------------------------------------------------------------
# BARRA LATERAL (RENDERIZADA ANTES DO SNAPSHOT PARA LER modo_wa)
# ------------------------------------------------------------------
hoje = hoje_brasil()

with st.sidebar:
    st.markdown(
        '<div class="sb-brand">'
        '<div class="sb-logo">M</div>'
        '<div><div class="sb-title">Gestor de Mútuos</div>'
        '<div class="sb-sub">Carteira &amp; Capitalização</div></div>'
        '</div>'
        '<div class="sb-section">Menu principal</div>',
        unsafe_allow_html=True,
    )

    menu = st.radio(
        "Navegação",
        [
            "Visão Geral",
            "Cobranças",
            "Busca e Ajustes",
            "Contratos e Saldos",
            "Resultado Mensal & BI",
            "Clientes",
            "Novo Contrato",
            "Pagamentos e Extrato",
            "Importar Excel",
        ],
        label_visibility="collapsed",
    )

    st.markdown('<div class="sb-section">Abrir WhatsApp via</div>', unsafe_allow_html=True)
    modo_wa = st.radio(
        "Modo WhatsApp",
        ["Celular (App)", "PC (Web)"],
        index=0,
        key="modo_wa",
        label_visibility="collapsed",
    )

    st.markdown(
        f'<div class="sb-ref">Data de referência: {hoje.strftime("%d/%m/%Y")}</div>'
        f'<div class="sb-user">Conectado como: <strong>{html.escape(usuario_logado)}</strong></div>',
        unsafe_allow_html=True,
    )
    st.write("")
    if st.button("Sincronizar dados", use_container_width=True, help="Recarrega o banco caso tenha alterado em outro aparelho."):
        invalidar_cache()
        st.toast("Dados atualizados.")
        st.rerun()
    if st.button("Sair", use_container_width=True, help="Encerra a sessão e limpa o login salvo neste navegador."):
        st.session_state.pop("autenticado", None)
        st.session_state.pop("usuario_logado", None)
        if "s" in st.query_params:
            del st.query_params["s"]
        st.rerun()

snap_hoje = carregar_snapshot(st.session_state["db_version"], hoje.isoformat(), modo_wa)
tot = snap_hoje["totais"]

if "flash_msg" in st.session_state:
    msg_ok = st.session_state.pop("flash_msg")
    st.toast(msg_ok)
    st.success(msg_ok)


# ------------------------------------------------------------------
# 1. VISÃO GERAL
# ------------------------------------------------------------------
if menu == "Visão Geral":
    render_header(
        "Visão Geral da Carteira",
        "Resumo executivo de capital alocado, aumento de capital mensal e próximas capitalizações.",
        pill=f"Referência: {hoje.strftime('%d/%m/%Y')}",
    )

    contratos = snap_hoje["contratos"]
    if not contratos:
        render_vazio(
            "Sua carteira ainda está vazia",
            "Comece cadastrando um cliente na aba 'Clientes' ou importe sua planilha em 'Importar Excel'.",
        )
    else:
        df_m = consolidar_mensal(contratos)
        mes_atual = hoje.strftime("%Y-%m")
        row_mes = df_m[df_m["mes"] == mes_atual] if not df_m.empty else pd.DataFrame()
        juro_mes = float(row_mes["aumento_capital"].iloc[0]) if not row_mes.empty else 0.0
        pago_mes = float(row_mes["valor_pago"].iloc[0]) if not row_mes.empty else 0.0

        badge_mom = f"Mês {mes_atual}"
        cor_mom = "blue"
        if not df_m.empty and len(df_m) >= 2 and mes_atual in df_m["mes"].values:
            idx_m = df_m.index[df_m["mes"] == mes_atual][0]
            if idx_m > 0:
                ant = float(df_m.loc[idx_m - 1, "aumento_capital"])
                if ant > 0:
                    var_pct = ((juro_mes - ant) / ant) * 100.0
                    sinal = "+" if var_pct >= 0 else ""
                    badge_mom = f"{sinal}{fmt_pct(var_pct)} vs mês ant."
                    cor_mom = "green" if var_pct >= 0 else "amber"

        yield_total = (tot["juros"] / tot["inicial"] * 100.0) if tot["inicial"] > 0 else 0.0

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi(
                "Patrimônio em Carteira",
                fmt_brl(tot["saldo"]),
                rodape=f"{tot['ativos']} contratos em aberto · {tot['quitados']} quitados",
                accent="#1D4ED8",
            )
        with k2:
            render_kpi(
                "Aumento de Capital (Mês)",
                fmt_brl(juro_mes),
                rodape="Juros capitalizados",
                badge=badge_mom,
                badge_cor=cor_mom,
                accent="#059669",
            )
        with k3:
            render_kpi(
                "Recebido no Mês (Caixa)",
                fmt_brl(pago_mes),
                rodape=f"Total histórico: {fmt_brl(tot['pago'])}",
                accent="#0EA5E9",
            )
        with k4:
            render_kpi(
                "Retorno Acumulado (Juros)",
                fmt_brl(tot["juros"]),
                rodape="sobre capital inicial",
                badge=f"{fmt_pct(yield_total)}",
                badge_cor="green",
                accent="#D97706",
            )

        st.write("")
        s1, s2, s3 = st.columns(3)
        with s1:
            render_kpi("Capital Inicial Alocado", fmt_brl(tot["inicial"]), rodape="Soma histórica dos contratos", accent="#64748B")
        with s2:
            render_kpi("Ajustes Líquidos", fmt_brl(tot["ajustes"]), rodape="Acréscimos, descontos e redefinições", accent="#475569")
        with s3:
            render_kpi("Juro Projetado (Próx. Ciclo)", fmt_brl(tot["juro_prox_ciclo"]), rodape="Considerando contratos ativos hoje", accent="#10B981")

        st.write("")
        cg1, cg2 = st.columns([1.45, 1])

        with cg1:
            with st.container(border=True):
                df_6m = df_m.tail(6) if not df_m.empty else pd.DataFrame()
                if not df_6m.empty:
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=df_6m["mes"],
                        y=df_6m["aumento_capital"],
                        name="Aumento de Capital (Juros)",
                        marker_color="#1D4ED8",
                    ))
                    fig.add_trace(go.Bar(
                        x=df_6m["mes"],
                        y=df_6m["valor_pago"],
                        name="Recebido (Caixa)",
                        marker_color="#10B981",
                    ))
                    fig.update_layout(barmode="group")
                    st.plotly_chart(
                        estilizar_fig(fig, "Resultado Mensal — Últimos 6 meses"),
                        use_container_width=True,
                        config={"displayModeBar": False},
                    )
                else:
                    render_vazio("Sem dados mensais", "Cadastre movimentações para exibir o gráfico.")

        with cg2:
            with st.container(border=True):
                cli_ativos = sorted(
                    [cli for cli in snap_hoje["clientes"] if cli["saldo_total"] > 0.005],
                    key=lambda x: x["saldo_total"],
                    reverse=True,
                )[:6]
                if cli_ativos:
                    fig_top = go.Figure(go.Bar(
                        x=[c["saldo_total"] for c in reversed(cli_ativos)],
                        y=[c["nome"][:22] for c in reversed(cli_ativos)],
                        orientation="h",
                        marker_color="#1E40AF",
                        hovertemplate="<b>%{y}</b><br>Saldo: R$ %{x:,.2f}<extra></extra>",
                    ))
                    estilizar_fig(fig_top, "Maiores Exposições por Cliente", y_prefix="")
                    fig_top.update_layout(
                        hovermode="closest",
                        xaxis=dict(showgrid=True, gridcolor="#F1F5F9", tickprefix="R$ "),
                        yaxis=dict(showgrid=False, tickprefix=""),
                    )
                    st.plotly_chart(fig_top, use_container_width=True, config={"displayModeBar": False})
                else:
                    render_vazio("Sem saldo em aberto", "Todos os contratos estão quitados.")

        st.write("")
        ca1, ca2 = st.columns([1, 1.55])

        with ca1:
            with st.container(border=True):
                st.markdown('<div class="card-title">Agenda de Cobranças</div><div class="card-sub">Juros vencendo hoje e próximos ciclos</div>', unsafe_allow_html=True)
                agenda_itens = []
                ids_hoje = set()
                for c in contratos:
                    if c["juro_no_dia"] > 0.005 and (c["ativo"] or c["pago_no_dia"] > 0.005):
                        pago_ok = c["pago_no_dia"] >= c["juro_no_dia"] - 0.005
                        agenda_itens.append({
                            "data": hoje,
                            "nome": c["cliente_nome"],
                            "id": c["id"],
                            "per": label_period(c["periodicidade"]),
                            "val": c["juro_no_dia"],
                            "tag": '<span class="kpi-badge badge-green">Pago hoje</span>' if pago_ok else '<span class="kpi-badge badge-red">Hoje</span>',
                        })
                        ids_hoje.add(c["id"])
                for c in sorted([x for x in contratos if x["ativo"] and x["id"] not in ids_hoje], key=lambda x: x["proxima_capitalizacao"]):
                    dias = (c["proxima_capitalizacao"] - hoje).days
                    tag = '<span class="kpi-badge badge-blue">Amanhã</span>' if dias == 1 else f'<span class="kpi-badge badge-slate">em {dias}d</span>'
                    agenda_itens.append({
                        "data": c["proxima_capitalizacao"],
                        "nome": c["cliente_nome"],
                        "id": c["id"],
                        "per": label_period(c["periodicidade"]),
                        "val": c["juro_proximo_periodo"],
                        "tag": tag,
                    })
                agenda_itens = agenda_itens[:7]
                if not agenda_itens:
                    st.caption("Nenhuma capitalização pendente.")
                else:
                    linhas_html = [
                        f'<div class="agenda-row">'
                        f'<div><div class="agenda-name">{html.escape(it["nome"])}</div>'
                        f'<div class="agenda-meta">#{it["id"]} · {it["data"].strftime("%d/%m/%Y")} · {it["per"]}</div></div>'
                        f'<div class="agenda-val">+ {html.escape(fmt_brl(it["val"]))}<br>{it["tag"]}</div>'
                        f'</div>'
                        for it in agenda_itens
                    ]
                    st.markdown("".join(linhas_html), unsafe_allow_html=True)
                    st.caption("Para mensagens de WhatsApp e baixa rápida, acesse o menu **Cobranças**.")

        with ca2:
            with st.container(border=True):
                st.markdown('<div class="card-title">Maiores Saldos em Aberto</div><div class="card-sub">Top contratos ordenados por saldo devedor atual</div>', unsafe_allow_html=True)
                maiores = sorted(
                    [c for c in contratos if c["ativo"]],
                    key=lambda x: x["saldo_devedor"],
                    reverse=True,
                )[:7]
                if not maiores:
                    st.caption("Nenhum contrato em aberto.")
                else:
                    render_tabela_contratos(maiores)


# ------------------------------------------------------------------
# 2. COBRANÇAS (DO DIA, EM ATRASO E PRÓXIMOS VENCIMENTOS)
# ------------------------------------------------------------------
elif menu == "Cobranças":
    render_header(
        "Cobranças",
        "Veja quem deve ser cobrado em cada dia pelo vencimento dos juros, acompanhe atrasos e dê baixa rápida.",
    )

    with st.container(border=True):
        cf1, cf2, cf3 = st.columns([1.2, 2.2, 1.1])
        data_cob = cf1.date_input("Data das cobranças", value=hoje, format="DD/MM/YYYY", key="cob_data")
        termo_cob = cf2.text_input("Filtrar pessoa ou contrato", placeholder="Nome, CPF, telefone, #ID ou referência...", key="cob_busca")
        per_cob = cf3.selectbox("Capitalização", ["Todas", "MENSAL", "SEMANAL", "DIARIO"], key="cob_per")

    snap_cob = snap_hoje if data_cob == hoje else carregar_snapshot(st.session_state["db_version"], data_cob.isoformat(), modo_wa)

    contratos_cob = [
        c for c in snap_cob["contratos"]
        if corresponde_item(termo_cob, c["id"], c["busca_blob"], c["digitos_blob"])
        and (per_cob == "Todas" or c["periodicidade"] == per_cob)
    ]

    cobrar_no_dia = [
        c for c in contratos_cob
        if c["juro_no_dia"] > 0.005 and (c["ativo"] or c["pago_no_dia"] > 0.005)
    ]
    cobrar_no_dia.sort(
        key=lambda x: (
            0 if (x["juro_no_dia"] - x["pago_no_dia"]) > 0.005 else 1,
            -max(0.0, x["juro_no_dia"] - x["pago_no_dia"]),
            normalizar(x["cliente_nome"]),
        )
    )

    em_atraso = [
        c for c in contratos_cob
        if c["ativo"]
        and c["juro_no_dia"] <= 0.005
        and c["ultima_cap_data"] is not None
        and c["ultima_cap_data"] < data_cob
        and (c["ultima_cap_valor"] - c["pago_desde_ultima_cap"]) > 0.005
    ]
    em_atraso.sort(
        key=lambda x: (
            x["ultima_cap_data"],
            -(x["ultima_cap_valor"] - x["pago_desde_ultima_cap"]),
        )
    )

    total_juros_dia = sum(c["juro_no_dia"] for c in cobrar_no_dia)
    total_falta_dia = sum(max(0.0, c["juro_no_dia"] - c["pago_no_dia"]) for c in cobrar_no_dia)
    total_pago_dia = sum(min(c["juro_no_dia"], c["pago_no_dia"]) for c in cobrar_no_dia)
    qtd_pendentes_dia = sum(1 for c in cobrar_no_dia if (c["juro_no_dia"] - c["pago_no_dia"]) > 0.005)
    qtd_pagos_dia = len(cobrar_no_dia) - qtd_pendentes_dia
    total_atraso = sum(max(0.0, c["ultima_cap_valor"] - c["pago_desde_ultima_cap"]) for c in em_atraso)

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi(
            f"Juros vencendo ({data_cob.strftime('%d/%m')})",
            fmt_brl(total_juros_dia),
            rodape=f"{len(cobrar_no_dia)} contrato(s) na data",
            accent="#1D4ED8",
        )
    with k2:
        render_kpi(
            "Falta cobrar na data",
            fmt_brl(total_falta_dia),
            badge=f"{qtd_pendentes_dia} pendente(s)",
            badge_cor="red" if qtd_pendentes_dia > 0 else "green",
            accent="#DC2626" if qtd_pendentes_dia > 0 else "#059669",
        )
    with k3:
        render_kpi(
            "Recebido dos juros do dia",
            fmt_brl(total_pago_dia),
            badge=f"{qtd_pagos_dia} pago(s)",
            badge_cor="green",
            accent="#059669",
        )
    with k4:
        render_kpi(
            "Último juro em atraso",
            fmt_brl(total_atraso),
            badge=f"{len(em_atraso)} contrato(s)",
            badge_cor="amber" if em_atraso else "slate",
            accent="#D97706" if em_atraso else "#64748B",
        )

    st.write("")
    tab_dia, tab_atraso, tab_prox = st.tabs([
        f"Cobrar em {data_cob.strftime('%d/%m/%Y')} ({len(cobrar_no_dia)})",
        f"Em atraso ({len(em_atraso)})",
        "Agenda / Próximos vencimentos",
    ])

    with tab_dia:
        if not cobrar_no_dia:
            render_vazio(
                f"Nenhum juro vencendo em {data_cob.strftime('%d/%m/%Y')}",
                "Altere a data acima para consultar outro dia ou veja a aba 'Agenda / Próximos vencimentos'.",
            )
        else:
            pendentes_lista = [c for c in cobrar_no_dia if (c["juro_no_dia"] - c["pago_no_dia"]) > 0.005]
            if pendentes_lista:
                linhas_resumo = [f"Cobranças de {data_cob.strftime('%d/%m/%Y')} ({len(pendentes_lista)} pendente(s) — {fmt_brl(total_falta_dia)}):"]
                for c in pendentes_lista:
                    pend = max(0.0, c["juro_no_dia"] - c["pago_no_dia"])
                    desc_s = f" - {c['descricao']}" if c["descricao"] else ""
                    linhas_resumo.append(
                        f"- {c['cliente_nome']} (#{c['id']}{desc_s}): juro {fmt_brl(pend)} | saldo {fmt_brl(c['saldo_devedor'])}"
                    )
                with st.expander(f"Copiar lista de cobranças do dia ({len(pendentes_lista)} pessoa(s))"):
                    st.code("\n".join(linhas_resumo), language=None)

            for c in cobrar_no_dia:
                pend = max(0.0, c["juro_no_dia"] - c["pago_no_dia"])
                if pend <= 0.005:
                    b_txt, b_cor, acc = "Pago no dia", "green", "#059669"
                elif c["pago_no_dia"] > 0.005:
                    b_txt, b_cor, acc = f"Parcial (pago {fmt_brl(c['pago_no_dia'])})", "amber", "#D97706"
                elif data_cob <= hoje:
                    b_txt, b_cor, acc = "Cobrar agora", "red", "#DC2626"
                else:
                    b_txt, b_cor, acc = "Previsto na data", "blue", "#1D4ED8"

                render_item_cobranca(
                    c=c,
                    secao="hoje",
                    data_ref=data_cob,
                    data_venc=data_cob,
                    valor_juro=c["juro_no_dia"],
                    valor_pendente=pend,
                    badge_txt=b_txt,
                    badge_cor=b_cor,
                    accent=acc,
                    em_atraso=False,
                    modo_wa=modo_wa,
                )

    with tab_atraso:
        if not em_atraso:
            render_vazio(
                "Nenhum vencimento anterior em atraso",
                "Todos os últimos ciclos de juros já tiveram pagamento ou ainda não venceram.",
            )
        else:
            st.caption(
                f"Contratos ativos cujo último ciclo venceu antes de **{data_cob.strftime('%d/%m/%Y')}** "
                "sem pagamento cobrindo o juro desde a data do vencimento."
            )
            for c in em_atraso:
                dias_at = (data_cob - c["ultima_cap_data"]).days
                pend = max(0.0, c["ultima_cap_valor"] - c["pago_desde_ultima_cap"])
                if c["pago_desde_ultima_cap"] > 0.005:
                    b_txt = f"{dias_at}d em atraso · pago parcial"
                    b_cor, acc = "amber", "#D97706"
                else:
                    b_txt = f"{dias_at}d em atraso"
                    b_cor, acc = "red", "#DC2626"

                render_item_cobranca(
                    c=c,
                    secao="atraso",
                    data_ref=data_cob,
                    data_venc=c["ultima_cap_data"],
                    valor_juro=c["ultima_cap_valor"],
                    valor_pendente=pend,
                    badge_txt=b_txt,
                    badge_cor=b_cor,
                    accent=acc,
                    em_atraso=True,
                    modo_wa=modo_wa,
                )

    with tab_prox:
        janela = st.selectbox(
            "Mostrar vencimentos de:",
            ["Todos os próximos", "Próximos 7 dias", "Próximos 15 dias", "Próximos 30 dias", "Mês atual", "Próximo mês"],
            key="cob_janela",
        )
        ativos_prox = [c for c in contratos_cob if c["ativo"]]
        if janela == "Próximos 7 dias":
            limite = data_cob + timedelta(days=7)
            ativos_prox = [c for c in ativos_prox if c["proxima_capitalizacao"] <= limite]
        elif janela == "Próximos 15 dias":
            limite = data_cob + timedelta(days=15)
            ativos_prox = [c for c in ativos_prox if c["proxima_capitalizacao"] <= limite]
        elif janela == "Próximos 30 dias":
            limite = data_cob + timedelta(days=30)
            ativos_prox = [c for c in ativos_prox if c["proxima_capitalizacao"] <= limite]
        elif janela == "Mês atual":
            ativos_prox = [
                c for c in ativos_prox
                if c["proxima_capitalizacao"].year == data_cob.year and c["proxima_capitalizacao"].month == data_cob.month
            ]
        elif janela == "Próximo mês":
            p_ano = data_cob.year + (1 if data_cob.month == 12 else 0)
            p_mes = 1 if data_cob.month == 12 else data_cob.month + 1
            ativos_prox = [
                c for c in ativos_prox
                if c["proxima_capitalizacao"].year == p_ano and c["proxima_capitalizacao"].month == p_mes
            ]

        ativos_prox.sort(key=lambda x: (x["proxima_capitalizacao"], -x["juro_proximo_periodo"]))

        if not ativos_prox:
            render_vazio("Nenhum vencimento nesta janela", "Selecione 'Todos os próximos' para ver a agenda completa.")
        else:
            agrup_dia: dict[date, dict] = {}
            for c in ativos_prox:
                dt_v = c["proxima_capitalizacao"]
                bl = agrup_dia.setdefault(dt_v, {"qtd": 0, "total_juros": 0.0, "pessoas": []})
                bl["qtd"] += 1
                bl["total_juros"] += c["juro_proximo_periodo"]
                bl["pessoas"].append(f"{c['cliente_nome']} (#{c['id']})")

            df_dia = pd.DataFrame([
                {
                    "Data": dt_v,
                    "Dia": DIAS_SEMANA[dt_v.weekday()],
                    "Em": f"{(dt_v - data_cob).days}d",
                    "Contratos": info["qtd"],
                    "Juros do Dia": info["total_juros"],
                    "Pessoas a cobrar": ", ".join(info["pessoas"]),
                }
                for dt_v, info in sorted(agrup_dia.items())
            ])

            df_det = pd.DataFrame([
                {
                    "Vencimento": c["proxima_capitalizacao"],
                    "Em": f"{(c['proxima_capitalizacao'] - data_cob).days}d",
                    "ID": f"#{c['id']}",
                    "Cliente": c["cliente_nome"],
                    "Referência": c["descricao"] or f"Contrato #{c['id']}",
                    "Capitalização": label_period(c["periodicidade"]),
                    "Juro Previsto": c["juro_proximo_periodo"],
                    "Saldo Atual": c["saldo_devedor"],
                    "WhatsApp": link_whatsapp_mensagem(
                        c["cliente_tel"],
                        montar_mensagem_cobranca(c, c["proxima_capitalizacao"], c["juro_proximo_periodo"], data_cob, False),
                        modo_wa,
                    ),
                }
                for c in ativos_prox
            ])

            with st.container(border=True):
                st.markdown('<div class="card-title">Resumo por dia</div><div class="card-sub">Agrupamento de quem deve ser cobrado em cada data</div>', unsafe_allow_html=True)
                st.dataframe(
                    df_dia,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Data": st.column_config.DateColumn("Data", format="DD/MM/YYYY"),
                        "Juros do Dia": st.column_config.NumberColumn("Total de Juros", format="R$ %.2f"),
                    },
                )

            st.write("")
            with st.container(border=True):
                st.markdown('<div class="card-title">Detalhamento por contrato</div>', unsafe_allow_html=True)
                st.dataframe(
                    df_det,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Vencimento": st.column_config.DateColumn("Vencimento", format="DD/MM/YYYY"),
                        "Juro Previsto": st.column_config.NumberColumn("Juro Previsto", format="R$ %.2f"),
                        "Saldo Atual": st.column_config.NumberColumn("Saldo Atual", format="R$ %.2f"),
                        "WhatsApp": st.column_config.LinkColumn("WhatsApp", display_text="Enviar mensagem"),
                    },
                )
                df_dia_exp = df_dia.copy()
                df_dia_exp["Data"] = df_dia_exp["Data"].apply(lambda d: d.strftime("%d/%m/%Y"))
                df_det_exp = df_det.drop(columns=["WhatsApp"]).copy()
                df_det_exp["Vencimento"] = df_det_exp["Vencimento"].apply(lambda d: d.strftime("%d/%m/%Y"))
                st.download_button(
                    "Exportar agenda de cobranças (.xlsx)",
                    data=gerar_excel_bytes({"Resumo_Por_Dia": df_dia_exp, "Por_Contrato": df_det_exp}),
                    file_name=f"agenda_cobrancas_{data_cob.strftime('%Y%m%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )


# ------------------------------------------------------------------
# 3. BUSCA GLOBAL & AJUSTE DE SALDO DEVEDOR
# ------------------------------------------------------------------
elif menu == "Busca e Ajustes":
    render_header(
        "Busca e Ajuste de Saldo",
        "Pesquise clientes ou contratos instantaneamente e modifique saldos, edite termos ou lance pagamentos.",
    )

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([3, 1.15, 1.15, 1.2])
        termo = c1.text_input(
            "Pesquisar",
            placeholder="Nome sem acento, CPF/CNPJ, telefone, #ID, referência ou data...",
            key="busca_global",
        )
        filtro_status = c2.selectbox("Situação", ["Todos", "Em aberto", "Quitados"], key="bg_status")
        filtro_per = c3.selectbox("Capitalização", ["Todas", "MENSAL", "SEMANAL", "DIARIO"], key="bg_per")
        data_ref = c4.date_input("Saldo na data", value=hoje, format="DD/MM/YYYY", key="bg_data_ref")

    snap = snap_hoje if data_ref == hoje else carregar_snapshot(st.session_state["db_version"], data_ref.isoformat(), modo_wa)

    clientes_filtrados = [
        cli for cli in snap["clientes"]
        if corresponde_item(termo, cli["id"], cli["busca_blob"], cli["digitos_blob"])
    ]

    contratos_filtrados = []
    for c in snap["contratos"]:
        if not corresponde_item(termo, c["id"], c["busca_blob"], c["digitos_blob"]):
            continue
        if filtro_per != "Todas" and c["periodicidade"] != filtro_per:
            continue
        if filtro_status == "Em aberto" and not c["ativo"]:
            continue
        if filtro_status == "Quitados" and c["ativo"]:
            continue
        contratos_filtrados.append(c)

    tab_con, tab_cli = st.tabs([
        f"Contratos ({len(contratos_filtrados)})",
        f"Clientes ({len(clientes_filtrados)})",
    ])

    with tab_cli:
        if not clientes_filtrados:
            render_vazio("Nenhum cliente encontrado", "Tente pesquisar por parte do nome, dígitos do CPF ou #ID.")
        else:
            df_cli = pd.DataFrame([
                {
                    "ID": f"#{cli['id']}",
                    "Nome": cli["nome"],
                    "CPF/CNPJ": cli["cpf_cnpj"] or "-",
                    "WhatsApp": cli["whatsapp_url"],
                    "Contratos": cli["qtd_contratos"],
                    "Ativos": cli["qtd_ativos"],
                    "Saldo Total": cli["saldo_total"],
                }
                for cli in clientes_filtrados
            ])
            st.dataframe(
                df_cli,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "WhatsApp": st.column_config.LinkColumn("WhatsApp", display_text="Abrir chat"),
                    "Saldo Total": st.column_config.NumberColumn("Saldo Devedor Total", format="R$ %.2f"),
                },
            )

    with tab_con:
        if not contratos_filtrados:
            render_vazio("Nenhum contrato encontrado", "Ajuste os filtros ou digite outro termo de busca.")
        else:
            with st.container(border=True):
                render_tabela_contratos(contratos_filtrados, height=260 if len(contratos_filtrados) > 6 else None)

            st.write("")
            opcoes = {
                f"#{c['id']} · {c['cliente_nome']} — {c['descricao'] or 'Sem referência'}  |  Saldo: {fmt_brl(c['saldo_devedor'])}": c["id"]
                for c in contratos_filtrados
            }
            sel_label = st.selectbox("Selecione o contrato para gerenciar:", list(opcoes.keys()), key="sel_contrato_busca")
            cid = opcoes[sel_label]
            c_res = next(x for x in contratos_filtrados if x["id"] == cid)
            detalhe = carregar_detalhe_contrato(st.session_state["db_version"], cid, data_ref.isoformat())

            wa_btn = (
                f'<a class="wa-link" href="{html.escape(c_res["whatsapp_url"])}" target="_blank">Abrir WhatsApp</a>'
                if c_res["whatsapp_url"] else ""
            )
            badge_sit = (
                '<span class="kpi-badge badge-blue">Em aberto</span>'
                if c_res["ativo"] else '<span class="kpi-badge badge-green">Quitado</span>'
            )
            st.markdown(
                f'<div class="info-strip">'
                f'<div><div class="info-main">#{c_res["id"]} · {html.escape(c_res["cliente_nome"])} {badge_sit}</div>'
                f'<div class="info-meta">{html.escape(c_res["descricao"] or "Sem referência")} · '
                f'Início: {c_res["data_inicio"].strftime("%d/%m/%Y")} · '
                f'Taxa: {c_res["taxa_juros"]:.2f}% ({label_period(c_res["periodicidade"])}) · '
                f'Próx. cap.: {detalhe["proxima_capitalizacao"].strftime("%d/%m/%Y")} '
                f'(+{html.escape(fmt_brl(detalhe["juro_proximo_periodo"]))})</div></div>'
                f'{wa_btn}</div>',
                unsafe_allow_html=True,
            )

            m1, m2, m3, m4, m5 = st.columns(5)
            with m1:
                render_kpi("Valor Inicial", fmt_brl(c_res["valor_inicial"]), accent="#64748B")
            with m2:
                render_kpi("Juros Acumulados", fmt_brl(detalhe["total_juros"]), accent="#059669")
            with m3:
                render_kpi("Total Pago", fmt_brl(detalhe["total_pago"]), badge=f"{fmt_pct(c_res['recuperado_pct'], 0)}", badge_cor="green", accent="#0EA5E9")
            with m4:
                render_kpi("Ajustes Líquidos", fmt_brl(detalhe["total_ajustes"]), accent="#475569")
            with m5:
                render_kpi(f"Saldo ({data_ref.strftime('%d/%m/%Y')})", fmt_brl(detalhe["saldo_devedor"]), accent="#1D4ED8")

            st.write("")
            sub_saldo, sub_editar, sub_extrato, sub_hist = st.tabs([
                "Modificar Saldo Devedor",
                "Editar / Excluir Contrato",
                "Extrato Completo",
                f"Lançamentos ({len(detalhe['pagamentos']) + len(detalhe['ajustes'])})",
            ])

            with sub_saldo:
                with st.container(border=True):
                    modo = st.radio(
                        "Operação:",
                        [
                            "Redefinir saldo exato (Renegociação / Correção)",
                            "Acréscimo / Novo aporte (+)",
                            "Desconto / Abatimento sem caixa (-)",
                            "Pagamento recebido / Abate com caixa (-)",
                        ],
                        horizontal=True,
                        key=f"modo_ajuste_{cid}",
                    )
                    st.divider()

                    if modo.startswith("Redefinir"):
                        cd1, cd2 = st.columns(2)
                        data_mov = cd1.date_input("Data de referência da redefinição", value=data_ref, format="DD/MM/YYYY", key=f"dt_red_{cid}")
                        det_na_data = carregar_detalhe_contrato(st.session_state["db_version"], cid, data_mov.isoformat())
                        saldo_antes = det_na_data["saldo_devedor"]
                        novo_saldo_val = cd2.number_input(
                            "Novo saldo devedor desejado (R$)",
                            min_value=0.0,
                            value=float(saldo_antes),
                            step=50.0,
                            key=f"val_red_{cid}",
                        )
                        diferenca = to_decimal_seguro(novo_saldo_val) - to_decimal_seguro(saldo_antes)
                        st.info(
                            f"Saldo em **{data_mov.strftime('%d/%m/%Y')}**: `{fmt_brl(saldo_antes)}` → "
                            f"Novo saldo: `{fmt_brl(novo_saldo_val)}` | Ajuste automático: **`{fmt_brl_sinal(diferenca)}`** "
                            f"(não distorce o caixa recebido no BI)."
                        )
                        motivo = st.text_input("Motivo do ajuste", placeholder="Ex.: Renegociação, saldo conferido, erro de planilha...", key=f"mot_red_{cid}")
                        if st.button("Confirmar Novo Saldo", type="primary", key=f"btn_red_{cid}"):
                            with SessionLocal() as db:
                                db.add(AjusteSaldo(
                                    contrato_id=cid,
                                    data_ajuste=data_mov,
                                    tipo="REDEFINIR",
                                    valor=to_decimal_seguro(novo_saldo_val),
                                    motivo=motivo.strip() or "Saldo redefinido manualmente",
                                ))
                                db.commit()
                            notificar(f"Saldo do contrato #{cid} redefinido para {fmt_brl(novo_saldo_val)}.")

                    elif modo.startswith("Acréscimo"):
                        with st.form(key=f"form_acr_{cid}", clear_on_submit=True):
                            a1, a2, a3 = st.columns([1, 1, 2])
                            data_mov = a1.date_input("Data", value=data_ref, format="DD/MM/YYYY")
                            valor_mov = a2.number_input("Valor a somar (R$)", min_value=0.01, value=100.0, step=50.0)
                            motivo = a3.text_input("Motivo", placeholder="Ex.: Novo empréstimo somado ao saldo")
                            if st.form_submit_button("Aplicar Acréscimo", type="primary"):
                                with SessionLocal() as db:
                                    db.add(AjusteSaldo(
                                        contrato_id=cid,
                                        data_ajuste=data_mov,
                                        tipo="ACRESCIMO",
                                        valor=to_decimal_seguro(valor_mov),
                                        motivo=motivo.strip() or "Acréscimo manual",
                                    ))
                                    db.commit()
                                notificar(f"Acréscimo de {fmt_brl(valor_mov)} aplicado ao contrato #{cid}.")

                    elif modo.startswith("Desconto"):
                        with st.form(key=f"form_desc_{cid}", clear_on_submit=True):
                            d1, d2, d3 = st.columns([1, 1, 2])
                            data_mov = d1.date_input("Data", value=data_ref, format="DD/MM/YYYY")
                            valor_mov = d2.number_input("Valor do desconto (R$)", min_value=0.01, value=100.0, step=50.0)
                            motivo = d3.text_input("Motivo", placeholder="Ex.: Desconto concedido / perdão parcial")
                            if st.form_submit_button("Aplicar Desconto", type="primary"):
                                with SessionLocal() as db:
                                    db.add(AjusteSaldo(
                                        contrato_id=cid,
                                        data_ajuste=data_mov,
                                        tipo="DESCONTO",
                                        valor=to_decimal_seguro(valor_mov),
                                        motivo=motivo.strip() or "Desconto manual",
                                    ))
                                    db.commit()
                                notificar(f"Desconto de {fmt_brl(valor_mov)} aplicado ao contrato #{cid}.")

                    else:
                        with st.form(key=f"form_pag_b_{cid}", clear_on_submit=True):
                            p1, p2, p3 = st.columns([1, 1, 2])
                            data_mov = p1.date_input("Data do pagamento", value=data_ref, format="DD/MM/YYYY")
                            valor_mov = p2.number_input("Valor recebido (R$)", min_value=0.01, value=100.0, step=50.0)
                            obs_pag = p3.text_input("Observação", placeholder="Ex.: Pix, dinheiro...")
                            if st.form_submit_button("Registrar Pagamento", type="primary"):
                                with SessionLocal() as db:
                                    db.add(Pagamento(
                                        contrato_id=cid,
                                        data_pagamento=data_mov,
                                        valor=to_decimal_seguro(valor_mov),
                                        observacao=obs_pag.strip() or None,
                                    ))
                                    db.commit()
                                notificar(f"Pagamento de {fmt_brl(valor_mov)} registrado no contrato #{cid}.")

            with sub_editar:
                with st.container(border=True):
                    opcoes_cli = {f"{cli['nome']} (ID {cli['id']})": cli["id"] for cli in snap["clientes"]}
                    ids_cli = list(opcoes_cli.values())
                    idx_cli = ids_cli.index(c_res["cliente_id"]) if c_res["cliente_id"] in ids_cli else 0
                    lista_period = ["MENSAL", "SEMANAL", "DIARIO"]
                    idx_p = lista_period.index(c_res["periodicidade"]) if c_res["periodicidade"] in lista_period else 0

                    with st.form(key=f"form_edit_con_{cid}"):
                        ec1, ec2 = st.columns(2)
                        novo_cli = ec1.selectbox("Cliente", list(opcoes_cli.keys()), index=idx_cli)
                        nova_desc = ec2.text_input("Descrição / Referência", value=c_res["descricao"])

                        ec3, ec4, ec5, ec6 = st.columns(4)
                        nova_data = ec3.date_input("Data de início", value=c_res["data_inicio"], format="DD/MM/YYYY")
                        novo_ini = ec4.number_input("Valor inicial (R$)", min_value=0.01, value=max(0.01, c_res["valor_inicial"]), step=100.0)
                        nova_taxa = ec5.number_input("Taxa de juros (%)", min_value=0.0, value=max(0.0, c_res["taxa_juros"]), step=0.5, format="%.2f")
                        nova_per = ec6.selectbox("Capitalização", lista_period, index=idx_p)
                        nova_obs = st.text_input("Observações", value=c_res["observacoes"])

                        if st.form_submit_button("Salvar Alterações do Contrato", type="primary"):
                            with SessionLocal() as db:
                                con_db = db.get(Contrato, cid)
                                con_db.cliente_id = opcoes_cli[novo_cli]
                                con_db.descricao = nova_desc.strip() or None
                                con_db.data_inicio = nova_data
                                con_db.valor_inicial = to_decimal_seguro(novo_ini)
                                con_db.taxa_juros = Decimal(f"{float(nova_taxa):.4f}")
                                con_db.periodicidade = nova_per
                                con_db.observacoes = nova_obs.strip() or None
                                db.commit()
                            notificar(f"Contrato #{cid} atualizado.")

                    st.divider()
                    chk_del = st.checkbox(
                        f"Confirmo a exclusão permanente do contrato #{cid} "
                        f"({len(detalhe['pagamentos'])} pagamento(s) e {len(detalhe['ajustes'])} ajuste(s)).",
                        key=f"chk_del_con_{cid}",
                    )
                    if st.button("Excluir Contrato", disabled=not chk_del, key=f"btn_del_con_{cid}"):
                        with SessionLocal() as db:
                            con_db = db.get(Contrato, cid)
                            if con_db:
                                db.delete(con_db)
                                db.commit()
                        notificar(f"Contrato #{cid} excluído.")

            with sub_extrato:
                with st.container(border=True):
                    render_extrato_otimizado(detalhe["extrato"], f"ba_{cid}", f"extrato_contrato_{cid}.xlsx")

            with sub_hist:
                with st.container(border=True):
                    st.markdown('<div class="card-title">Pagamentos registrados</div>', unsafe_allow_html=True)
                    if not detalhe["pagamentos"]:
                        st.caption("Nenhum pagamento registrado neste contrato.")
                    else:
                        for p in detalhe["pagamentos"]:
                            hp1, hp2, hp3, hp4 = st.columns([1.2, 1.3, 3.2, 1])
                            hp1.write(p["data"].strftime("%d/%m/%Y"))
                            hp2.write(f"**{fmt_brl(p['valor'])}**")
                            hp3.write(p["observacao"] or "-")
                            if hp4.button("Excluir", key=f"del_pag_b_{p['id']}"):
                                with SessionLocal() as db:
                                    obj = db.get(Pagamento, p["id"])
                                    if obj:
                                        db.delete(obj)
                                        db.commit()
                                notificar("Pagamento removido e saldo recalculado.")

                    st.divider()
                    st.markdown('<div class="card-title">Ajustes manuais de saldo</div>', unsafe_allow_html=True)
                    if not detalhe["ajustes"]:
                        st.caption("Nenhum ajuste manual registrado neste contrato.")
                    else:
                        for a in detalhe["ajustes"]:
                            ha1, ha2, ha3, ha4, ha5 = st.columns([1.2, 1.3, 1.3, 2.5, 1])
                            ha1.write(a["data"].strftime("%d/%m/%Y"))
                            ha2.write(a["tipo"])
                            ha3.write(f"**{fmt_brl(a['valor'])}**")
                            ha4.write(a["motivo"] or "-")
                            if ha5.button("Excluir", key=f"del_aj_b_{a['id']}"):
                                with SessionLocal() as db:
                                    obj = db.get(AjusteSaldo, a["id"])
                                    if obj:
                                        db.delete(obj)
                                        db.commit()
                                notificar("Ajuste removido e saldo recalculado.")


# ------------------------------------------------------------------
# 4. CONTRATOS E SALDOS
# ------------------------------------------------------------------
elif menu == "Contratos e Saldos":
    render_header(
        "Contratos e Saldos",
        "Consulta consolidada com filtros, ordenação numérica real e exportação para Excel.",
    )

    with st.container(border=True):
        f1, f2, f3, f4, f5 = st.columns([2.5, 1.15, 1.15, 1.3, 1.2])
        termo = f1.text_input("Pesquisar", placeholder="Cliente, CPF, telefone, #ID, referência...", key="cs_busca")
        filtro_status = f2.selectbox("Situação", ["Todos", "Em aberto", "Quitados"], key="cs_status")
        filtro_per = f3.selectbox("Capitalização", ["Todas", "MENSAL", "SEMANAL", "DIARIO"], key="cs_per")
        ordem = f4.selectbox("Ordenar por", ["Maior saldo", "Cliente (A-Z)", "Mais recente", "Mais antigo"], key="cs_ordem")
        data_ref = f5.date_input("Atualizar até", value=hoje, format="DD/MM/YYYY", key="cs_data")

    snap = snap_hoje if data_ref == hoje else carregar_snapshot(st.session_state["db_version"], data_ref.isoformat(), modo_wa)

    itens = []
    for c in snap["contratos"]:
        if not corresponde_item(termo, c["id"], c["busca_blob"], c["digitos_blob"]):
            continue
        if filtro_per != "Todas" and c["periodicidade"] != filtro_per:
            continue
        if filtro_status == "Em aberto" and not c["ativo"]:
            continue
        if filtro_status == "Quitados" and c["ativo"]:
            continue
        itens.append(c)

    if ordem == "Maior saldo":
        itens.sort(key=lambda x: x["saldo_devedor"], reverse=True)
    elif ordem == "Cliente (A-Z)":
        itens.sort(key=lambda x: normalizar(x["cliente_nome"]))
    elif ordem == "Mais recente":
        itens.sort(key=lambda x: x["data_inicio"], reverse=True)
    else:
        itens.sort(key=lambda x: x["data_inicio"])

    soma_ini = sum(x["valor_inicial"] for x in itens)
    soma_jur = sum(x["total_juros"] for x in itens)
    soma_pag = sum(x["total_pago"] for x in itens)
    soma_aj = sum(x["total_ajustes"] for x in itens)
    soma_sal = sum(x["saldo_devedor"] for x in itens)

    m1, m2, m3, m4, m5 = st.columns(5)
    with m1:
        render_kpi("Capital Inicial", fmt_brl(soma_ini), accent="#64748B")
    with m2:
        render_kpi("Aumento (Juros)", fmt_brl(soma_jur), accent="#059669")
    with m3:
        render_kpi("Total Pago", fmt_brl(soma_pag), accent="#0EA5E9")
    with m4:
        render_kpi("Ajustes Líquidos", fmt_brl(soma_aj), accent="#475569")
    with m5:
        render_kpi("Saldo Devedor", fmt_brl(soma_sal), badge=f"{len(itens)} itens", badge_cor="blue", accent="#1D4ED8")

    st.write("")
    if not itens:
        render_vazio("Nenhum contrato encontrado", "Ajuste os filtros acima ou cadastre um novo contrato.")
    else:
        with st.container(border=True):
            render_tabela_contratos(itens)
            df_exp = pd.DataFrame([
                {
                    "ID": c["id"],
                    "Cliente": c["cliente_nome"],
                    "Referencia": c["descricao"] or f"Contrato #{c['id']}",
                    "Data_Inicio": c["data_inicio"].strftime("%d/%m/%Y"),
                    "Periodicidade": c["periodicidade"],
                    "Taxa_%": c["taxa_juros"],
                    "Valor_Inicial": c["valor_inicial"],
                    "Juros_Acumulados": c["total_juros"],
                    "Total_Pago": c["total_pago"],
                    "Ajustes_Liquidos": c["total_ajustes"],
                    "Juro_Proximo_Ciclo": c["juro_proximo_periodo"],
                    "Saldo_Devedor": c["saldo_devedor"],
                    "Situacao": "Em aberto" if c["ativo"] else "Quitado",
                }
                for c in itens
            ])
            col_cap, col_dl = st.columns([3, 1])
            col_cap.caption(f"Exibindo **{len(itens)}** de **{len(snap['contratos'])}** contratos.")
            col_dl.download_button(
                "Exportar seleção (.xlsx)",
                data=gerar_excel_bytes({"Contratos": df_exp}),
                file_name=f"contratos_mutuos_{data_ref.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )


# ------------------------------------------------------------------
# 5. RESULTADO MENSAL & RELATÓRIOS BI
# ------------------------------------------------------------------
elif menu == "Resultado Mensal & BI":
    render_header(
        "Resultado Mensal & BI",
        "Acompanhe o aumento de capital (juros gerados), recebimentos e evolução patrimonial mês a mês.",
    )

    with st.container(border=True):
        bf1, bf2, bf3, bf4 = st.columns([2, 1.25, 1.2, 1.25])
        op_cli = ["Todos"] + [f"{cli['nome']} (ID {cli['id']})" for cli in snap_hoje["clientes"]]
        mapa_cli = {f"{cli['nome']} (ID {cli['id']})": cli["id"] for cli in snap_hoje["clientes"]}
        sel_cli = bf1.selectbox("Cliente", op_cli, key="bi_cli")
        sel_per = bf2.selectbox("Capitalização", ["Todas", "MENSAL", "SEMANAL", "DIARIO"], key="bi_per")
        data_ref = bf3.date_input("Calcular até", value=hoje, format="DD/MM/YYYY", key="bi_data_ref")
        meses_filtro = bf4.selectbox("Janela", ["Todo o histórico", "Últimos 12 meses", "Últimos 6 meses", "Ano atual"], key="bi_janela")

    snap = snap_hoje if data_ref == hoje else carregar_snapshot(st.session_state["db_version"], data_ref.isoformat(), modo_wa)
    contratos = [
        c for c in snap["contratos"]
        if (sel_cli == "Todos" or c["cliente_id"] == mapa_cli[sel_cli])
        and (sel_per == "Todas" or c["periodicidade"] == sel_per)
    ]

    if not contratos:
        render_vazio("Sem contratos para este filtro", "Altere o filtro de cliente ou capitalização.")
    else:
        df_mensal = consolidar_mensal(contratos)
        if meses_filtro == "Últimos 12 meses":
            df_exib = df_mensal.tail(12).copy()
        elif meses_filtro == "Últimos 6 meses":
            df_exib = df_mensal.tail(6).copy()
        elif meses_filtro == "Ano atual":
            df_exib = df_mensal[df_mensal["mes"].str.startswith(str(data_ref.year))].copy()
        else:
            df_exib = df_mensal.copy()

        mes_atual = data_ref.strftime("%Y-%m")
        row_mes = df_mensal[df_mensal["mes"] == mes_atual]
        juro_mes = float(row_mes["aumento_capital"].iloc[0]) if not row_mes.empty else 0.0
        pago_mes = float(row_mes["valor_pago"].iloc[0]) if not row_mes.empty else 0.0
        juro_total = float(df_mensal["aumento_capital"].sum())
        saldo_total = float(df_mensal["saldo_devedor_fim_mes"].iloc[-1])
        media_juro = float(df_exib["aumento_capital"].mean()) if not df_exib.empty else 0.0

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi(f"Aumento de Capital ({mes_atual})", fmt_brl(juro_mes), rodape=f"Média da janela: {fmt_brl(media_juro)}/mês", accent="#1D4ED8")
        with k2:
            render_kpi(f"Recebido ({mes_atual})", fmt_brl(pago_mes), rodape="Pagamentos em caixa", accent="#059669")
        with k3:
            render_kpi("Aumento Acumulado", fmt_brl(juro_total), rodape="Juros totais gerados", accent="#D97706")
        with k4:
            render_kpi("Patrimônio na Data", fmt_brl(saldo_total), badge=f"{len(contratos)} contratos", badge_cor="blue", accent="#0F172A")

        st.write("")
        if df_exib.empty:
            render_vazio("Sem movimentações na janela", "Selecione 'Todo o histórico' para visualizar os períodos anteriores.")
        else:
            cg1, cg2 = st.columns(2)
            with cg1:
                with st.container(border=True):
                    fig_bar = go.Figure()
                    fig_bar.add_trace(go.Bar(
                        x=df_exib["mes"], y=df_exib["aumento_capital"],
                        name="Aumento de Capital (Juros)", marker_color="#1D4ED8",
                    ))
                    fig_bar.add_trace(go.Bar(
                        x=df_exib["mes"], y=df_exib["valor_pago"],
                        name="Pagamentos Recebidos", marker_color="#10B981",
                    ))
                    fig_bar.update_layout(barmode="group")
                    st.plotly_chart(estilizar_fig(fig_bar, "Resultado Mensal: Juros vs. Pagamentos"), use_container_width=True, config={"displayModeBar": False})

            with cg2:
                with st.container(border=True):
                    fig_line = go.Figure()
                    fig_line.add_trace(go.Scatter(
                        x=df_exib["mes"], y=df_exib["saldo_devedor_fim_mes"],
                        mode="lines+markers", name="Saldo Devedor Total",
                        line=dict(color="#0F172A", width=3),
                        fill="tozeroy", fillcolor="rgba(15, 23, 42, 0.06)",
                    ))
                    fig_line.add_trace(go.Scatter(
                        x=df_exib["mes"], y=df_exib["aumento_capital_acumulado"],
                        mode="lines+markers", name="Juros Acumulados",
                        line=dict(color="#1D4ED8", width=2, dash="dash"),
                    ))
                    st.plotly_chart(estilizar_fig(fig_line, "Evolução da Carteira (Fim do Mês)"), use_container_width=True, config={"displayModeBar": False})

        agg_cli: dict[str, dict] = {}
        agg_per: dict[str, float] = {}
        for c in contratos:
            nc = agg_cli.setdefault(c["cliente_nome"], {"Saldo Devedor": 0.0, "Juros Gerados": 0.0, "Total Pago": 0.0})
            nc["Saldo Devedor"] += c["saldo_devedor"]
            nc["Juros Gerados"] += c["total_juros"]
            nc["Total Pago"] += c["total_pago"]
            lbl_p = label_period(c["periodicidade"])
            agg_per[lbl_p] = agg_per.get(lbl_p, 0.0) + c["saldo_devedor"]

        df_cli = pd.DataFrame([{"Cliente": k, **v} for k, v in agg_cli.items()]).sort_values("Saldo Devedor", ascending=False)
        df_per = pd.DataFrame([{"Periodicidade": k, "Saldo Devedor": v} for k, v in agg_per.items()])

        st.write("")
        cg3, cg4 = st.columns([1.45, 1])
        with cg3:
            with st.container(border=True):
                fig_cli = go.Figure(go.Bar(
                    x=df_cli["Cliente"],
                    y=df_cli["Saldo Devedor"],
                    marker_color="#2563EB",
                    hovertemplate="<b>%{x}</b><br>Saldo: R$ %{y:,.2f}<extra></extra>",
                ))
                st.plotly_chart(estilizar_fig(fig_cli, "Exposição (Saldo Devedor) por Cliente"), use_container_width=True, config={"displayModeBar": False})

        with cg4:
            with st.container(border=True):
                fig_pie = go.Figure(go.Pie(
                    labels=df_per["Periodicidade"],
                    values=df_per["Saldo Devedor"],
                    hole=0.6,
                    marker=dict(colors=["#1D4ED8", "#0EA5E9", "#10B981"]),
                    hovertemplate="<b>%{label}</b><br>R$ %{value:,.2f} (%{percent})<extra></extra>",
                ))
                fig_pie.update_layout(
                    title=dict(text="Distribuição por Capitalização", font=dict(size=14, color="#0F172A"), x=0, xanchor="left"),
                    paper_bgcolor="rgba(0,0,0,0)",
                    separators=",.",
                    height=320,
                    margin=dict(l=12, r=12, t=44, b=16),
                    legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5),
                )
                st.plotly_chart(fig_pie, use_container_width=True, config={"displayModeBar": False})

        st.write("")
        with st.container(border=True):
            st.markdown('<div class="card-title">Tabela de Resultado Mensal</div><div class="card-sub">Conciliada ao centavo com os saldos individuais dos contratos</div>', unsafe_allow_html=True)
            if not df_exib.empty:
                df_tab = df_exib[[
                    "mes", "novo_capital", "aumento_capital", "valor_pago",
                    "ajustes", "aumento_capital_acumulado", "saldo_devedor_fim_mes",
                ]].copy()
                df_tab.columns = [
                    "Mês", "Novos Empréstimos", "Aumento de Capital (Juros)",
                    "Pagamentos Recebidos", "Ajustes Manuais", "Aumento Acumulado", "Saldo Devedor (Fim)",
                ]
                st.dataframe(
                    df_tab,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Novos Empréstimos": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Aumento de Capital (Juros)": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Pagamentos Recebidos": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Ajustes Manuais": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Aumento Acumulado": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Saldo Devedor (Fim)": st.column_config.NumberColumn(format="R$ %.2f"),
                    },
                )
            st.download_button(
                "Baixar Relatório BI Completo (.xlsx)",
                data=gerar_excel_bytes({"Resultado_Mensal": df_mensal, "Por_Cliente": df_cli}),
                file_name=f"relatorio_bi_mutuos_{data_ref.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )


# ------------------------------------------------------------------
# 6. CLIENTES
# ------------------------------------------------------------------
elif menu == "Clientes":
    render_header(
        "Clientes",
        "Cadastre, pesquise, edite e acompanhe a exposição total de cada mutuário.",
        pill=f"{len(snap_hoje['clientes'])} cadastrados",
    )

    tab_lista, tab_novo = st.tabs(["Base de Clientes", "Novo Cliente"])

    with tab_novo:
        with st.container(border=True):
            st.markdown('<div class="card-title">Cadastrar Novo Cliente</div><div class="card-sub">Os dados ficam vinculados a todos os contratos futuros</div>', unsafe_allow_html=True)
            with st.form("form_cliente", clear_on_submit=True):
                c1, c2 = st.columns(2)
                nome = c1.text_input("Nome completo *")
                cpf_cnpj = c2.text_input("CPF / CNPJ (opcional)")
                telefone = c1.text_input("WhatsApp (DDD + número ou 55 + DDD + número)")
                email = c2.text_input("E-mail (opcional)")
                obs = st.text_input("Observações (opcional)")
                if st.form_submit_button("Salvar Cliente", type="primary"):
                    if not nome.strip():
                        st.error("O nome do cliente é obrigatório.")
                    else:
                        with SessionLocal() as db:
                            cpf_limpo = cpf_cnpj.strip() or None
                            if cpf_limpo and db.query(Cliente).filter_by(cpf_cnpj=cpf_limpo).first():
                                st.error("Já existe um cliente cadastrado com este CPF/CNPJ.")
                            else:
                                db.add(Cliente(
                                    nome=nome.strip(),
                                    cpf_cnpj=cpf_limpo,
                                    telefone=telefone.strip() or None,
                                    email=email.strip() or None,
                                    observacoes=obs.strip() or None,
                                ))
                                db.commit()
                                notificar(f"Cliente '{nome.strip()}' cadastrado com sucesso.")

    with tab_lista:
        termo_cli = st.text_input("Buscar cliente", placeholder="Nome, CPF/CNPJ, WhatsApp, e-mail ou #ID...", key="busca_cli")
        filtrados = [
            cli for cli in snap_hoje["clientes"]
            if corresponde_item(termo_cli, cli["id"], cli["busca_blob"], cli["digitos_blob"])
        ]

        if not filtrados:
            render_vazio("Nenhum cliente encontrado", "Cadastre um cliente na aba 'Novo Cliente' ou ajuste o termo de busca.")
        else:
            with st.container(border=True):
                df_c = pd.DataFrame([
                    {
                        "ID": f"#{cli['id']}",
                        "Nome": cli["nome"],
                        "CPF/CNPJ": cli["cpf_cnpj"] or "-",
                        "WhatsApp": cli["whatsapp_url"],
                        "E-mail": cli["email"] or "-",
                        "Contratos": cli["qtd_contratos"],
                        "Ativos": cli["qtd_ativos"],
                        "Saldo Total": cli["saldo_total"],
                    }
                    for cli in filtrados
                ])
                st.dataframe(
                    df_c,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "ID": st.column_config.TextColumn("ID", width="small"),
                        "WhatsApp": st.column_config.LinkColumn("WhatsApp", display_text="Abrir chat"),
                        "Saldo Total": st.column_config.NumberColumn("Saldo Devedor Total", format="R$ %.2f"),
                    },
                )

            with st.expander("Editar ou excluir cliente selecionado"):
                op_ed = {f"#{cli['id']} · {cli['nome']}": cli["id"] for cli in filtrados}
                sel_ed = st.selectbox("Cliente", list(op_ed.keys()), key="sel_ed_cli")
                cli_ed = snap_hoje["clientes_by_id"][op_ed[sel_ed]]

                with st.form(key=f"form_edit_cli_{cli_ed['id']}"):
                    ec1, ec2 = st.columns(2)
                    e_nome = ec1.text_input("Nome completo *", value=cli_ed["nome"])
                    e_cpf = ec2.text_input("CPF / CNPJ", value=cli_ed["cpf_cnpj"])
                    e_tel = ec1.text_input("WhatsApp (DDD + número ou 55 + DDD + número)", value=cli_ed["telefone"])
                    e_email = ec2.text_input("E-mail", value=cli_ed["email"])
                    e_obs = st.text_input("Observações", value=cli_ed["observacoes"])

                    if st.form_submit_button("Salvar Alterações", type="primary"):
                        if not e_nome.strip():
                            st.error("O nome é obrigatório.")
                        else:
                            with SessionLocal() as db:
                                cpf_limpo = e_cpf.strip() or None
                                dup = None
                                if cpf_limpo:
                                    dup = db.query(Cliente).filter(
                                        Cliente.cpf_cnpj == cpf_limpo,
                                        Cliente.id != cli_ed["id"],
                                    ).first()
                                if dup:
                                    st.error("Outro cliente já usa este CPF/CNPJ.")
                                else:
                                    obj = db.get(Cliente, cli_ed["id"])
                                    obj.nome = e_nome.strip()
                                    obj.cpf_cnpj = cpf_limpo
                                    obj.telefone = e_tel.strip() or None
                                    obj.email = e_email.strip() or None
                                    obj.observacoes = e_obs.strip() or None
                                    db.commit()
                                    notificar(f"Cliente '{obj.nome}' atualizado.")

                st.divider()
                chk_cli = st.checkbox(
                    f"Confirmo que desejo excluir '{cli_ed['nome']}' e seus {cli_ed['qtd_contratos']} contrato(s).",
                    key=f"chk_del_cli_{cli_ed['id']}",
                )
                if st.button("Excluir Cliente", disabled=not chk_cli, key=f"btn_del_cli_{cli_ed['id']}"):
                    with SessionLocal() as db:
                        obj = db.get(Cliente, cli_ed["id"])
                        if obj:
                            nome_ap = obj.nome
                            db.delete(obj)
                            db.commit()
                            notificar(f"Cliente '{nome_ap}' excluído.")


# ------------------------------------------------------------------
# 7. NOVO CONTRATO
# ------------------------------------------------------------------
elif menu == "Novo Contrato":
    render_header(
        "Novo Contrato de Mútuo",
        "Preencha os parâmetros e confira em tempo real a projeção dos primeiros 3 ciclos antes de salvar.",
    )

    if not snap_hoje["clientes"]:
        render_vazio("Cadastre um cliente primeiro", "Vá em 'Clientes → Novo Cliente' antes de criar um contrato.")
    else:
        col_form, col_prev = st.columns([1.45, 1])
        opcoes = {f"{cli['nome']} (ID {cli['id']})": cli["id"] for cli in snap_hoje["clientes"]}

        with col_form:
            with st.container(border=True):
                st.markdown('<div class="card-title">Condições do Contrato</div><div class="card-sub">Capitalização composta por período sobre o saldo devedor restante</div>', unsafe_allow_html=True)
                c1, c2 = st.columns(2)
                cliente_sel = c1.selectbox("Cliente *", list(opcoes.keys()))
                descricao = c2.text_input("Referência (ex.: Empréstimo #01)", placeholder="Opcional")

                c3, c4 = st.columns(2)
                data_inicio = c3.date_input("Data de início *", value=hoje, format="DD/MM/YYYY")
                valor_inicial = c4.number_input("Valor inicial (R$) *", min_value=0.01, value=1000.0, step=100.0)

                c5, c6 = st.columns(2)
                taxa_juros = c5.number_input("Taxa de juros (%) *", min_value=0.0, value=10.0, step=0.5, format="%.2f")
                periodicidade = c6.selectbox("Capitalização *", ["MENSAL", "SEMANAL", "DIARIO"])

                observacoes = st.text_input("Observações (opcional)")
                salvar = st.button("Confirmar e Salvar Contrato", type="primary", use_container_width=True)

        with col_prev:
            with st.container(border=True):
                st.markdown('<div class="card-title">Prévia de Evolução</div><div class="card-sub">Sem pagamentos no período (simulação instantânea)</div>', unsafe_allow_html=True)
                saldo_sim = to_decimal_seguro(valor_inicial)
                taxa_dec = Decimal(f"{float(taxa_juros):.4f}") / Decimal("100")
                dt_sim = data_inicio
                linhas_sim = []
                for ciclo in range(1, 4):
                    dt_sim = avancar_periodo(dt_sim, periodicidade)
                    juro_sim = arredondar(saldo_sim * taxa_dec)
                    saldo_sim = arredondar(saldo_sim + juro_sim)
                    linhas_sim.append(
                        f'<div class="agenda-row">'
                        f'<div><div class="agenda-name">{ciclo}º ciclo ({label_period(periodicidade)})</div>'
                        f'<div class="agenda-meta">{dt_sim.strftime("%d/%m/%Y")} · +{html.escape(fmt_brl(juro_sim))}</div></div>'
                        f'<div class="agenda-val">{html.escape(fmt_brl(saldo_sim))}</div>'
                        f'</div>'
                    )
                render_kpi(
                    f"Juro do 1º ciclo ({label_period(periodicidade)})",
                    fmt_brl(arredondar(to_decimal_seguro(valor_inicial) * taxa_dec)),
                    rodape=f"Taxa de {taxa_juros:.2f}% sobre {fmt_brl(valor_inicial)}",
                    accent="#059669",
                )
                st.write("")
                st.markdown("".join(linhas_sim), unsafe_allow_html=True)

        if salvar:
            with SessionLocal() as db:
                novo = Contrato(
                    cliente_id=opcoes[cliente_sel],
                    descricao=descricao.strip() or None,
                    data_inicio=data_inicio,
                    valor_inicial=to_decimal_seguro(valor_inicial),
                    taxa_juros=Decimal(f"{float(taxa_juros):.4f}"),
                    periodicidade=periodicidade,
                    observacoes=observacoes.strip() or None,
                )
                db.add(novo)
                db.commit()
                cid = novo.id
            notificar(f"Contrato #{cid} cadastrado com sucesso.")


# ------------------------------------------------------------------
# 8. PAGAMENTOS & EXTRATO
# ------------------------------------------------------------------
elif menu == "Pagamentos e Extrato":
    render_header(
        "Pagamentos e Extrato",
        "Lance abates recebidos em caixa e consulte o extrato detalhado período a período.",
    )

    if not snap_hoje["contratos"]:
        render_vazio("Nenhum contrato cadastrado", "Crie um contrato ou importe uma planilha Excel para lançar pagamentos.")
    else:
        termo_pag = st.text_input("Buscar contrato", placeholder="Cliente, CPF, telefone, #ID ou referência...", key="pag_busca")
        filtrados = [
            c for c in snap_hoje["contratos"]
            if corresponde_item(termo_pag, c["id"], c["busca_blob"], c["digitos_blob"])
        ]

        if not filtrados:
            render_vazio("Nenhum contrato encontrado", "Tente outro nome, #ID ou CPF.")
        else:
            opcoes = {
                f"#{c['id']} · {c['cliente_nome']} — {c['descricao'] or 'Sem referência'}  |  Saldo: {fmt_brl(c['saldo_devedor'])}": c["id"]
                for c in filtrados
            }
            sel = st.selectbox("Contrato", list(opcoes.keys()))
            cid = opcoes[sel]
            c_res = next(x for x in filtrados if x["id"] == cid)
            detalhe = carregar_detalhe_contrato(st.session_state["db_version"], cid, hoje.isoformat())

            m1, m2, m3, m4, m5 = st.columns(5)
            with m1:
                render_kpi("Valor Inicial", fmt_brl(c_res["valor_inicial"]), accent="#64748B")
            with m2:
                render_kpi("Aumento (Juros)", fmt_brl(detalhe["total_juros"]), accent="#059669")
            with m3:
                render_kpi("Total Pago", fmt_brl(detalhe["total_pago"]), accent="#0EA5E9")
            with m4:
                render_kpi("Ajustes Líquidos", fmt_brl(detalhe["total_ajustes"]), accent="#475569")
            with m5:
                render_kpi("Saldo Devedor Hoje", fmt_brl(detalhe["saldo_devedor"]), accent="#1D4ED8")

            st.caption(
                f"Próxima capitalização: **{detalhe['proxima_capitalizacao'].strftime('%d/%m/%Y')}** · "
                f"Juro estimado do próximo período: **{fmt_brl(detalhe['juro_proximo_periodo'])}**"
            )

            with st.container(border=True):
                st.markdown('<div class="card-title">Registrar Pagamento (Abate no Saldo)</div><div class="card-sub">O valor pago entra no fluxo de caixa do BI na data informada</div>', unsafe_allow_html=True)
                with st.form("form_pagamento", clear_on_submit=True):
                    p1, p2, p3 = st.columns([1, 1, 2])
                    data_pag = p1.date_input("Data do pagamento", value=hoje, format="DD/MM/YYYY")
                    valor_pag = p2.number_input("Valor pago (R$)", min_value=0.01, value=100.0, step=50.0)
                    obs_pag = p3.text_input("Observação (ex.: Pix, transferência)")
                    if st.form_submit_button("Registrar Pagamento", type="primary"):
                        with SessionLocal() as db:
                            db.add(Pagamento(
                                contrato_id=cid,
                                data_pagamento=data_pag,
                                valor=to_decimal_seguro(valor_pag),
                                observacao=obs_pag.strip() or None,
                            ))
                            db.commit()
                        notificar(f"Pagamento de {fmt_brl(valor_pag)} registrado e saldo atualizado.")

            st.write("")
            with st.container(border=True):
                st.markdown('<div class="card-title">Extrato de Evolução do Saldo</div>', unsafe_allow_html=True)
                render_extrato_otimizado(detalhe["extrato"], f"pe_{cid}", f"extrato_contrato_{cid}.xlsx")


# ------------------------------------------------------------------
# 9. IMPORTAR EXCEL
# ------------------------------------------------------------------
elif menu == "Importar Excel":
    render_header(
        "Importar via Excel (.xlsx)",
        "Baixe o modelo, envie sua planilha e revise a validação antes de gravar no banco.",
    )

    with st.container(border=True):
        st.markdown('<div class="card-title">1. Modelo de Planilha</div><div class="card-sub">Colunas obrigatórias: nome, data_inicio, valor_inicial, taxa_juros, periodicidade · Opcionais: cpf_cnpj, telefone, descricao</div>', unsafe_allow_html=True)
        modelo = pd.DataFrame([{
            "nome": "João Silva",
            "cpf_cnpj": "123.456.789-00",
            "telefone": "5588999999999",
            "descricao": "Empréstimo #01",
            "data_inicio": "2026-10-01",
            "valor_inicial": 1000.00,
            "taxa_juros": 10.0,
            "periodicidade": "MENSAL",
        }])
        st.download_button(
            "Baixar modelo (.xlsx)",
            data=gerar_excel_bytes({"Modelo": modelo}),
            file_name="modelo_mutuos.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    st.write("")
    with st.container(border=True):
        st.markdown('<div class="card-title">2. Enviar e Validar Planilha</div>', unsafe_allow_html=True)
        arquivo = st.file_uploader("Selecione o arquivo Excel (.xlsx)", type=["xlsx"])

        if arquivo is not None:
            df = pd.read_excel(arquivo, engine="openpyxl")
            df.columns = [normalizar(c).replace(" ", "_") for c in df.columns]

            obrigatorias = {"nome", "data_inicio", "valor_inicial", "taxa_juros", "periodicidade"}
            faltando = sorted(obrigatorias - set(df.columns))
            if faltando:
                st.error(f"Colunas obrigatórias ausentes na planilha: {', '.join(faltando)}")
            else:
                validos = []
                erros = []
                for idx, row in df.iterrows():
                    try:
                        nome_cli = "" if pd.isna(row["nome"]) else str(row["nome"]).strip()
                        if not nome_cli:
                            raise ValueError("Nome vazio.")
                        period_limpa = norm_period(row["periodicidade"])
                        if period_limpa not in {"DIARIO", "SEMANAL", "MENSAL"}:
                            raise ValueError(f"Periodicidade inválida: '{row['periodicidade']}'")
                        dt_ini = parse_data_excel(row["data_inicio"])
                        v_ini = parse_decimal_excel(row["valor_inicial"])
                        tx = parse_decimal_excel(row["taxa_juros"])
                        if v_ini <= 0:
                            raise ValueError("Valor inicial deve ser maior que zero.")
                        if tx < 0:
                            raise ValueError("Taxa não pode ser negativa.")
                        cpf_val = str(row["cpf_cnpj"]).strip() if "cpf_cnpj" in df.columns and pd.notna(row.get("cpf_cnpj")) else None
                        tel_val = str(row["telefone"]).strip() if "telefone" in df.columns and pd.notna(row.get("telefone")) else None
                        desc_val = str(row["descricao"]).strip() if "descricao" in df.columns and pd.notna(row.get("descricao")) else None
                        validos.append({
                            "nome": nome_cli,
                            "cpf_cnpj": cpf_val,
                            "telefone": tel_val,
                            "descricao": desc_val,
                            "data_inicio": dt_ini,
                            "valor_inicial": v_ini,
                            "taxa_juros": tx,
                            "periodicidade": period_limpa,
                        })
                    except Exception as exc:
                        erros.append(f"Linha {idx + 2}: {exc}")

                vc1, vc2 = st.columns(2)
                with vc1:
                    render_kpi("Linhas válidas", str(len(validos)), rodape="Prontas para importação", accent="#059669")
                with vc2:
                    render_kpi("Linhas com erro", str(len(erros)), rodape="Corrija antes ou importe apenas as válidas", accent="#DC2626" if erros else "#64748B")

                st.write("")
                st.dataframe(df, use_container_width=True, hide_index=True)

                if erros:
                    with st.expander(f"Ver detalhes dos erros ({len(erros)})"):
                        for e in erros:
                            st.write(f"- {e}")

                if validos and st.button(f"Confirmar e Importar {len(validos)} contrato(s)", type="primary"):
                    with SessionLocal() as db:
                        cache_cpf = {c.cpf_cnpj: c for c in db.query(Cliente).filter(Cliente.cpf_cnpj.isnot(None)).all()}
                        cache_nome = {normalizar(c.nome): c for c in db.query(Cliente).all()}

                        for item in validos:
                            cliente = None
                            if item["cpf_cnpj"]:
                                cliente = cache_cpf.get(item["cpf_cnpj"])
                            if not cliente:
                                cliente = cache_nome.get(normalizar(item["nome"]))
                            if not cliente:
                                cliente = Cliente(
                                    nome=item["nome"],
                                    cpf_cnpj=item["cpf_cnpj"],
                                    telefone=item["telefone"],
                                )
                                db.add(cliente)
                                db.flush()
                                if cliente.cpf_cnpj:
                                    cache_cpf[cliente.cpf_cnpj] = cliente
                                cache_nome[normalizar(cliente.nome)] = cliente

                            db.add(Contrato(
                                cliente_id=cliente.id,
                                descricao=item["descricao"],
                                data_inicio=item["data_inicio"],
                                valor_inicial=arredondar(item["valor_inicial"]),
                                taxa_juros=item["taxa_juros"],
                                periodicidade=item["periodicidade"],
                            ))
                        db.commit()
                    notificar(f"{len(validos)} contrato(s) importado(s) com sucesso.")