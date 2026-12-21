import hashlib
import hmac
import io
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy.orm import joinedload, selectinload

from database import (
    AjusteSaldo,
    Cliente,
    Contrato,
    Pagamento,
    SessionLocal,
    init_db,
    is_postgres,
)
from financeiro import (
    PERIODICIDADES,
    arredondar,
    calcular_evolucao_saldo,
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

st.markdown(
    """
<style>
/* Fundo e tipografia principal */
.stApp {
    background-color: #F8FAFC !important;
    color: #0F172A !important;
}
h1, h2, h3, h4, h5, p, li, label, span,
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

/* Barra lateral */
section[data-testid="stSidebar"] {
    background-color: #F1F5F9 !important;
    border-right: 1px solid #CBD5E1 !important;
}
section[data-testid="stSidebar"] * {
    color: #0F172A !important;
}

/* Menu de abas (radio horizontal estilizado) */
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

/* Cartões KPI */
div[data-testid="stMetric"] {
    background-color: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    padding: 12px 14px !important;
}
div[data-testid="stMetricLabel"] p {
    color: #475569 !important;
    font-weight: 600 !important;
    font-size: 0.85rem !important;
}
div[data-testid="stMetricValue"] div {
    color: #0F172A !important;
    font-weight: 700 !important;
}

/* Expanders — corrige fundo escuro / letra ilegível */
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

/* Formulários e inputs — força fundo branco e letra escura em qualquer navegador */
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

/* Dropdowns e calendários (popover fora do container principal) */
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

/* Caixa de mensagem pronta (quebra de linha + fundo claro + botão copiar visível) */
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
    font-size: 0.95rem !important;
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

/* Botões principais, download, WhatsApp e secundários */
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

/* Alertas e avisos */
div[data-testid="stAlert"] p,
div[data-testid="stAlert"] div {
    color: #0F172A !important;
}

/* Checkbox label */
div[data-testid="stCheckbox"] label p {
    color: #0F172A !important;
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


def hoje_brasil() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Fortaleza")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def fmt_taxa(valor) -> str:
    return f"{float(valor or 0):.2f}".replace(".", ",") + "%"


def primeiro_nome(nome: str) -> str:
    partes = (nome or "cliente").strip().split()
    return partes[0] if partes else "cliente"


def limpar_telefone_br(telefone: str) -> str:
    digitos = re.sub(r"\D", "", telefone or "")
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


def gerar_mensagem_cobranca(nome_cliente: str, situacao: str, data_cobranca: date, valor_cobranca, saldo_devedor) -> str:
    p_nome = primeiro_nome(nome_cliente)
    dt_txt = data_cobranca.strftime("%d/%m/%Y")
    juro_txt = fmt_brl(valor_cobranca)
    saldo_txt = fmt_brl(saldo_devedor)
    if situacao == "vencido":
        return (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o juro com vencimento "
            f"em {dt_txt} está em aberto, no valor de {juro_txt} (saldo atualizado: {saldo_txt}). "
            f"Qualquer dúvida, estou à disposição!"
        )
    if situacao == "hoje":
        return (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que hoje ({dt_txt}) "
            f"vence o juro no valor de {juro_txt} (saldo atualizado: {saldo_txt}). "
            f"Qualquer dúvida, estou à disposição!"
        )
    return (
        f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o próximo juro vence "
        f"em {dt_txt}, no valor de {juro_txt} (saldo atualizado: {saldo_txt}). "
        f"Qualquer dúvida, estou à disposição!"
    )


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


def gerar_mensagem_extrato(nome_cliente: str, data_ref: date, contrato: dict, calc: dict) -> str:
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
    return linhas + "\nQualquer dúvida, estou à disposição!"


# ------------------------------------------------------------------------------
# Autenticação com token HMAC (30 dias)
# ------------------------------------------------------------------------------
_APP_USER = _get_config("APP_USER")
_APP_PASSWORD = _get_config("APP_PASSWORD")
_HMAC_SECRET = (_get_config("APP_SECRET") or f"{_APP_USER}:{_APP_PASSWORD}:gestor-hmac").encode("utf-8")
_TOKEN_TTL_SEG = 30 * 24 * 3600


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
            "Configure `APP_USER` e `APP_PASSWORD` nos **Secrets** do Streamlit Cloud "
            "(ou nas variáveis de ambiente) para liberar o acesso."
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
        st.caption("Acesso restrito — informe suas credenciais.")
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
# Banco de dados e carregamento em lote
# ------------------------------------------------------------------------------
@st.cache_resource
def _garantir_tabelas() -> bool:
    init_db()
    return True


def _carregar_carteira(data_ref: date) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    with SessionLocal() as db:
        clientes_orm = db.query(Cliente).order_by(Cliente.nome.asc()).all()
        contratos_orm = (
            db.query(Contrato)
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
            }
            for cli in clientes_orm
        ]

        contratos = []
        todos_pagamentos = []
        todos_ajustes = []

        for c in contratos_orm:
            pags = sorted(
                [
                    {
                        "id": p.id,
                        "contrato_id": c.id,
                        "data": p.data_pagamento,
                        "valor": arredondar(p.valor),
                        "observacao": p.observacao or "",
                    }
                    for p in c.pagamentos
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
            contratos.append(
                {
                    "id": c.id,
                    "cliente_id": c.cliente_id,
                    "cliente_nome": c.cliente.nome,
                    "cliente_telefone": c.cliente.telefone or "",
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

    return clientes, contratos, todos_pagamentos, todos_ajustes


def _gerar_excel_backup(clientes: list[dict], contratos: list[dict], pagamentos: list[dict], ajustes: list[dict]) -> bytes:
    buf = io.BytesIO()
    resumo_rows = [
        {
            "ID": c["id"],
            "Cliente": c["cliente_nome"],
            "Referência": c["descricao"],
            "Data Início": str(c["data_inicio"]),
            "Valor Inicial": float(c["valor_inicial"]),
            "Taxa (%)": float(c["taxa_juros"]),
            "Periodicidade": c["periodicidade"],
            "Total Pago": float(c["calc"]["total_pago"]),
            "Juros Capitalizados": float(c["calc"]["total_juros_capitalizados"]),
            "Saldo Atual": float(c["calc"]["saldo_devedor"]),
            "Situação": c["calc"]["situacao"],
            "Data Cobrança": str(c["calc"]["data_cobranca"]),
            "Valor Cobrança": float(c["calc"]["valor_cobranca"]),
        }
        for c in contratos
    ]
    df_resumo = pd.DataFrame(resumo_rows) if resumo_rows else pd.DataFrame(columns=["ID", "Cliente", "Saldo Atual"])
    df_cli = pd.DataFrame(clientes) if clientes else pd.DataFrame(columns=["id", "nome", "cpf_cnpj", "telefone", "email"])
    df_con = (
        pd.DataFrame(
            [
                {
                    "id": c["id"],
                    "cliente_id": c["cliente_id"],
                    "descricao": c["descricao"],
                    "data_inicio": str(c["data_inicio"]),
                    "valor_inicial": float(c["valor_inicial"]),
                    "taxa_juros": float(c["taxa_juros"]),
                    "periodicidade": c["periodicidade"],
                }
                for c in contratos
            ]
        )
        if contratos
        else pd.DataFrame(columns=["id", "cliente_id", "descricao", "data_inicio", "valor_inicial", "taxa_juros", "periodicidade"])
    )
    df_pag = (
        pd.DataFrame(
            [
                {
                    "id": p["id"],
                    "contrato_id": p["contrato_id"],
                    "data_pagamento": str(p["data"]),
                    "valor": float(p["valor"]),
                    "observacao": p["observacao"],
                }
                for p in pagamentos
            ]
        )
        if pagamentos
        else pd.DataFrame(columns=["id", "contrato_id", "data_pagamento", "valor", "observacao"])
    )
    df_aj = (
        pd.DataFrame(
            [
                {
                    "id": a["id"],
                    "contrato_id": a["contrato_id"],
                    "data_ajuste": str(a["data"]),
                    "tipo": a["tipo"],
                    "valor": float(a["valor"]),
                    "motivo": a["motivo"],
                }
                for a in ajustes
            ]
        )
        if ajustes
        else pd.DataFrame(columns=["id", "contrato_id", "data_ajuste", "tipo", "valor", "motivo"])
    )

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_resumo.to_excel(writer, sheet_name="Resumo_Saldos", index=False)
        df_cli.to_excel(writer, sheet_name="Clientes", index=False)
        df_con.to_excel(writer, sheet_name="Contratos", index=False)
        df_pag.to_excel(writer, sheet_name="Pagamentos", index=False)
        df_aj.to_excel(writer, sheet_name="Ajustes", index=False)

    buf.seek(0)
    return buf.getvalue()


def _gerar_json_backup(clientes: list[dict], contratos: list[dict], pagamentos: list[dict], ajustes: list[dict]) -> bytes:
    payload = {
        "gerado_em": datetime.now(timezone(timedelta(hours=-3))).isoformat(),
        "clientes": clientes,
        "contratos": [
            {
                "id": c["id"],
                "cliente_id": c["cliente_id"],
                "descricao": c["descricao"],
                "data_inicio": str(c["data_inicio"]),
                "valor_inicial": float(c["valor_inicial"]),
                "taxa_juros": float(c["taxa_juros"]),
                "periodicidade": c["periodicidade"],
            }
            for c in contratos
        ],
        "pagamentos": [
            {
                "id": p["id"],
                "contrato_id": p["contrato_id"],
                "data_pagamento": str(p["data"]),
                "valor": float(p["valor"]),
                "observacao": p["observacao"],
            }
            for p in pagamentos
        ],
        "ajustes": [
            {
                "id": a["id"],
                "contrato_id": a["contrato_id"],
                "data_ajuste": str(a["data"]),
                "tipo": a["tipo"],
                "valor": float(a["valor"]),
                "motivo": a["motivo"],
            }
            for a in ajustes
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------------------
# Callbacks de navegação e preenchimento rápido
# ------------------------------------------------------------------------------
def _set_prefill_baixa(cid: int, valor: float, obs: str) -> None:
    st.session_state[f"val_baixa_{cid}"] = round(float(valor), 2)
    st.session_state[f"obs_baixa_{cid}"] = obs


def _ir_para_contratos_cliente(cliente_id: int) -> None:
    st.session_state["filtro_cliente_contrato"] = cliente_id
    st.session_state["ir_para_aba"] = "Contratos & Extratos"


def _ir_para_novo_contrato(cliente_id: int) -> None:
    st.session_state["preselecao_cliente_novo"] = cliente_id
    st.session_state["ir_para_aba"] = "Novo Contrato"


def _badge_situacao(calc: dict) -> str:
    sit = calc["situacao"]
    if sit == "quitado":
        return "⚪ Quitado"
    if sit == "vencido":
        return f"🔴 Vencido ({calc['dias_atraso']}d)"
    if sit == "hoje":
        return "🟠 Vence hoje"
    if sit == "futuro":
        return "🔵 Futuro"
    return "🟢 Em dia"


# ------------------------------------------------------------------------------
# Execução principal
# ------------------------------------------------------------------------------
if not _verificar_login():
    st.stop()

_garantir_tabelas()
hoje = hoje_brasil()

ABAS = [
    "Cobranças",
    "Contratos & Extratos",
    "Clientes",
    "Novo Contrato",
    "BI & Backup",
]

if "ir_para_aba" in st.session_state:
    destino = st.session_state.pop("ir_para_aba")
    if destino in ABAS:
        st.session_state["aba_ativa"] = destino

if "aba_ativa" not in st.session_state:
    st.session_state["aba_ativa"] = ABAS[0]

# Barra lateral
with st.sidebar:
    st.markdown("### 💼 Gestor de Contratos")
    data_ref = st.date_input("Data de referência", value=hoje, format="DD/MM/YYYY")
    modo_whatsapp = st.radio(
        "Abrir WhatsApp em:",
        options=["Celular (App)", "Desktop (Web)"],
        index=0,
    )
    st.caption(
        "Banco ativo: **Nuvem (PostgreSQL)**"
        if is_postgres()
        else "Banco ativo: **Local (SQLite)**"
    )
    if st.button("🔄 Sincronizar dados", use_container_width=True):
        st.rerun()
    st.divider()
    if st.button("Sair", use_container_width=True):
        st.query_params.pop("s", None)
        st.session_state["autenticado"] = False
        st.rerun()

clientes, contratos, todos_pagamentos, todos_ajustes = _carregar_carteira(data_ref)
ativos = [c for c in contratos if c["calc"]["situacao"] not in ("quitado",)]

st.title("Gestor de Contratos")
aba = st.radio(
    "Navegação",
    options=ABAS,
    horizontal=True,
    label_visibility="collapsed",
    key="aba_ativa",
)

# ------------------------------------------------------------------------------
# ABA 1: COBRANÇAS & BAIXAS
# ------------------------------------------------------------------------------
if aba == "Cobranças":
    # Comprovante pronto logo após uma baixa
    comp = st.session_state.get("ultimo_comprovante_zap")
    if comp:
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
            if st.button("Fechar comprovante", use_container_width=True):
                st.session_state.pop("ultimo_comprovante_zap", None)
                st.rerun()
        st.divider()

    vencidos = [c for c in ativos if c["calc"]["situacao"] == "vencido"]
    vence_hoje = [c for c in ativos if c["calc"]["situacao"] == "hoje"]
    prox_7 = [
        c
        for c in ativos
        if c["calc"]["situacao"] == "em_dia"
        and 0 < (c["calc"]["data_cobranca"] - data_ref).days <= 7
    ]
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in ativos), Decimal("0.00"))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Vencidos", f"{len(vencidos)} · {fmt_brl(sum(c['calc']['valor_cobranca'] for c in vencidos))}")
    k2.metric("Vence hoje", f"{len(vence_hoje)} · {fmt_brl(sum(c['calc']['valor_cobranca'] for c in vence_hoje))}")
    k3.metric("Próx. 7 dias", f"{len(prox_7)} · {fmt_brl(sum(c['calc']['valor_cobranca'] for c in prox_7))}")
    k4.metric("Saldo total em aberto", fmt_brl(saldo_total))

    fc1, fc2 = st.columns([2, 1.5])
    with fc1:
        busca_cob = st.text_input(
            "Buscar por cliente ou referência",
            placeholder="Digite o nome do cliente...",
            key="busca_cob",
        ).strip().lower()
    with fc2:
        filtro_cob = st.selectbox(
            "Filtrar vencimentos",
            ["Prioridade (vencidos, hoje e próximos)", "Vencidos", "Vence hoje", "Próx. 7 dias", "Todos em aberto"],
            key="filtro_cob",
        )

    lista_cob = ativos
    if filtro_cob == "Vencidos":
        lista_cob = vencidos
    elif filtro_cob == "Vence hoje":
        lista_cob = vence_hoje
    elif filtro_cob == "Próx. 7 dias":
        lista_cob = prox_7

    if busca_cob:
        lista_cob = [
            c
            for c in lista_cob
            if busca_cob in c["cliente_nome"].lower()
            or busca_cob in c["descricao"].lower()
            or busca_cob == str(c["id"])
        ]

    ordem_sit = {"vencido": 0, "hoje": 1, "em_dia": 2, "futuro": 3}
    lista_cob = sorted(
        lista_cob,
        key=lambda c: (ordem_sit.get(c["calc"]["situacao"], 9), c["calc"]["data_cobranca"], c["id"]),
    )

    if not lista_cob:
        st.info("Nenhum contrato em aberto para esse filtro.")
    else:
        for c in lista_cob:
            calc = c["calc"]
            badge = _badge_situacao(calc)
            ref_txt = f" — {c['descricao']}" if c["descricao"] else ""
            titulo = (
                f"{badge} | #{c['id']} {c['cliente_nome']}{ref_txt} "
                f"| Juro: {fmt_brl(calc['valor_cobranca'])} ({calc['data_cobranca'].strftime('%d/%m')}) "
                f"| Saldo: {fmt_brl(calc['saldo_devedor'])}"
            )
            abrir_padrao = calc["situacao"] in ("vencido", "hoje") and len(lista_cob) <= 6

            with st.expander(titulo, expanded=abrir_padrao):
                msg_cob = gerar_mensagem_cobranca(
                    nome_cliente=c["cliente_nome"],
                    situacao=calc["situacao"],
                    data_cobranca=calc["data_cobranca"],
                    valor_cobranca=calc["valor_cobranca"],
                    saldo_devedor=calc["saldo_devedor"],
                )
                st.caption("Mensagem pronta para enviar (clique no ícone de copiar no canto direito):")
                st.code(msg_cob, language=None)

                link_zap = gerar_link_whatsapp(c["cliente_telefone"], msg_cob, modo_whatsapp)
                col_z1, col_z2, col_z3 = st.columns([2, 1, 1])
                with col_z1:
                    if link_zap:
                        st.link_button("📲 Enviar cobrança no WhatsApp", link_zap, use_container_width=True)
                    else:
                        st.caption("Sem telefone válido — use o botão de copiar acima.")
                with col_z2:
                    st.button(
                        f"Preencher juro",
                        key=f"btn_juro_{c['id']}",
                        on_click=_set_prefill_baixa,
                        args=(
                            c["id"],
                            float(calc["valor_cobranca"]),
                            f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}",
                        ),
                        use_container_width=True,
                    )
                with col_z3:
                    st.button(
                        f"Quitar total",
                        key=f"btn_quit_{c['id']}",
                        on_click=_set_prefill_baixa,
                        args=(
                            c["id"],
                            float(calc["saldo_devedor"]),
                            "Quitação integral",
                        ),
                        use_container_width=True,
                    )

                chave_val = f"val_baixa_{c['id']}"
                chave_obs = f"obs_baixa_{c['id']}"
                if chave_val not in st.session_state:
                    default_v = float(calc["valor_cobranca"]) if float(calc["valor_cobranca"]) > 0 else float(calc["saldo_devedor"])
                    st.session_state[chave_val] = round(default_v, 2)
                if chave_obs not in st.session_state:
                    st.session_state[chave_obs] = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"

                with st.form(f"form_baixa_{c['id']}"):
                    b1, b2, b3, b4 = st.columns([1.2, 1.2, 2.2, 1.2])
                    with b1:
                        dt_pag = st.date_input("Data do pagamento", value=data_ref, format="DD/MM/YYYY", key=f"dt_baixa_{c['id']}")
                    with b2:
                        val_pag = st.number_input("Valor pago (R$)", min_value=0.01, step=10.0, format="%.2f", key=chave_val)
                    with b3:
                        obs_pag = st.text_input("Observação", key=chave_obs)
                    with b4:
                        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                        ok_baixa = st.form_submit_button("Registrar baixa", use_container_width=True)

                if ok_baixa:
                    valor_dec = arredondar(val_pag)
                    with SessionLocal() as db:
                        db.add(
                            Pagamento(
                                contrato_id=c["id"],
                                data_pagamento=dt_pag,
                                valor=valor_dec,
                                observacao=obs_pag.strip() or "Pagamento recebido",
                            )
                        )
                        db.commit()

                    novos_pags = c["pagamentos"] + [{"data": dt_pag, "valor": valor_dec, "obs": obs_pag.strip()}]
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
                    st.session_state.pop(chave_val, None)
                    st.session_state.pop(chave_obs, None)
                    st.rerun()


# ------------------------------------------------------------------------------
# ABA 2: CONTRATOS & EXTRATOS
# ------------------------------------------------------------------------------
elif aba == "Contratos & Extratos":
    opcoes_cli = {0: "Todos os clientes"}
    for cli in clientes:
        opcoes_cli[cli["id"]] = cli["nome"]

    cli_pre = st.session_state.pop("filtro_cliente_contrato", None)
    if cli_pre in opcoes_cli:
        st.session_state["sel_cli_contrato"] = cli_pre

    f1, f2, f3 = st.columns([2, 1.2, 1.5])
    with f1:
        cli_filtro_id = st.selectbox(
            "Cliente",
            options=list(opcoes_cli.keys()),
            format_func=lambda cid: opcoes_cli[cid],
            key="sel_cli_contrato",
        )
    with f2:
        status_filtro = st.selectbox("Situação", ["Todos", "Em aberto", "Quitados"], key="sel_status_con")
    with f3:
        busca_con = st.text_input("Buscar referência ou #ID", placeholder="Ex.: 12 ou Dezembro", key="busca_con").strip().lower()

    filtrados = contratos
    if cli_filtro_id != 0:
        filtrados = [c for c in filtrados if c["cliente_id"] == cli_filtro_id]
    if status_filtro == "Em aberto":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] != "quitado"]
    elif status_filtro == "Quitados":
        filtrados = [c for c in filtrados if c["calc"]["situacao"] == "quitado"]
    if busca_con:
        filtrados = [
            c
            for c in filtrados
            if busca_con in c["cliente_nome"].lower()
            or busca_con in c["descricao"].lower()
            or busca_con == str(c["id"])
        ]

    if not filtrados:
        st.info("Nenhum contrato encontrado para os filtros atuais.")
    else:
        for c in filtrados:
            calc = c["calc"]
            badge = _badge_situacao(calc)
            ref_txt = f" — {c['descricao']}" if c["descricao"] else ""
            titulo = (
                f"{badge} | #{c['id']} {c['cliente_nome']}{ref_txt} "
                f"| Inicial: {fmt_brl(c['valor_inicial'])} | Saldo: {fmt_brl(calc['saldo_devedor'])}"
            )

            with st.expander(titulo, expanded=(len(filtrados) == 1)):
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Valor inicial", fmt_brl(c["valor_inicial"]))
                m2.metric("Taxa", f"{fmt_taxa(c['taxa_juros'])} ({c['periodicidade']})")
                m3.metric("Total pago", fmt_brl(calc["total_pago"]))
                m4.metric("Saldo atual", fmt_brl(calc["saldo_devedor"]))

                st.caption(
                    f"Início: {c['data_inicio'].strftime('%d/%m/%Y')} · "
                    f"Juros acumulados: {fmt_brl(calc['total_juros_capitalizados'])} · "
                    f"Acréscimos: {fmt_brl(calc['total_acrescimos'])} · "
                    f"Descontos: {fmt_brl(calc['total_descontos'])}"
                )

                # Extrato completo
                st.markdown("**Extrato completo**")
                if calc["extrato"]:
                    df_ext = pd.DataFrame(
                        [
                            {
                                "Data": e["data"].strftime("%d/%m/%Y"),
                                "Evento": e["evento"],
                                "Descrição": e["descricao"],
                                "Valor": fmt_brl(e["valor"]),
                                "Saldo após": fmt_brl(e["saldo_apos"]),
                            }
                            for e in calc["extrato"]
                        ]
                    )
                    st.dataframe(df_ext, hide_index=True, use_container_width=True)
                else:
                    st.caption("Sem movimentações até a data de referência.")

                msg_ext = gerar_mensagem_extrato(c["cliente_nome"], data_ref, c, calc)
                st.caption("Resumo do extrato para enviar no WhatsApp:")
                st.code(msg_ext, language=None)
                link_ext = gerar_link_whatsapp(c["cliente_telefone"], msg_ext, modo_whatsapp)
                if link_ext:
                    st.link_button("📲 Enviar resumo no WhatsApp", link_ext)

                # Ações de gestão: editar, ajustar, estornar e excluir
                st.divider()
                st.markdown("**Editar contrato**")
                with st.form(f"form_edit_con_{c['id']}"):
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
                            obj.descricao = ed_desc.strip() or None
                            obj.data_inicio = ed_ini
                            obj.valor_inicial = arredondar(ed_val)
                            obj.taxa_juros = Decimal(str(round(ed_taxa, 4)))
                            obj.periodicidade = ed_per
                            db.commit()
                    st.success("Contrato atualizado.")
                    st.rerun()

                st.markdown("**Lançar ajuste de saldo (desconto ou acréscimo)**")
                with st.form(f"form_aj_{c['id']}"):
                    aj1, aj2, aj3, aj4, aj5 = st.columns([1.2, 1.2, 1.1, 2.0, 1.1])
                    with aj1:
                        aj_data = st.date_input("Data", value=data_ref, format="DD/MM/YYYY", key=f"aj_dt_{c['id']}")
                    with aj2:
                        aj_tipo = st.selectbox("Tipo", ["desconto", "acrescimo"], format_func=lambda x: "Desconto (-)" if x == "desconto" else "Acréscimo (+)", key=f"aj_tp_{c['id']}")
                    with aj3:
                        aj_val = st.number_input("Valor (R$)", min_value=0.01, value=10.0, step=10.0, format="%.2f", key=f"aj_vl_{c['id']}")
                    with aj4:
                        aj_mot = st.text_input("Motivo", placeholder="Ex.: abatimento negociado", key=f"aj_mt_{c['id']}")
                    with aj5:
                        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                        salvar_aj = st.form_submit_button("Aplicar", use_container_width=True)

                if salvar_aj:
                    with SessionLocal() as db:
                        db.add(
                            AjusteSaldo(
                                contrato_id=c["id"],
                                data_ajuste=aj_data,
                                tipo=aj_tipo,
                                valor=arredondar(aj_val),
                                motivo=aj_mot.strip() or None,
                            )
                        )
                        db.commit()
                    st.success("Ajuste registrado.")
                    st.rerun()

                # Estorno de pagamentos
                if c["pagamentos"]:
                    st.markdown("**Pagamentos lançados (estorno rápido)**")
                    for p in reversed(c["pagamentos"]):
                        pc1, pc2, pc3 = st.columns([3.5, 1.4, 1.0])
                        pc1.write(f"• {p['data'].strftime('%d/%m/%Y')} — **{fmt_brl(p['valor'])}** ({p['observacao'] or 'sem obs.'})")
                        conf_p = pc2.checkbox("Confirmar", key=f"cf_pag_{p['id']}")
                        if pc3.button("Estornar", key=f"del_pag_{p['id']}", disabled=not conf_p, use_container_width=True):
                            with SessionLocal() as db:
                                obj_p = db.query(Pagamento).filter(Pagamento.id == p["id"]).first()
                                if obj_p:
                                    db.delete(obj_p)
                                    db.commit()
                            st.rerun()

                # Exclusão de ajustes
                if c["ajustes"]:
                    st.markdown("**Ajustes lançados**")
                    for a in reversed(c["ajustes"]):
                        ac1, ac2, ac3 = st.columns([3.5, 1.4, 1.0])
                        sinal = "+" if a["tipo"] == "acrescimo" else "-"
                        ac1.write(f"• {a['data'].strftime('%d/%m/%Y')} — **{sinal}{fmt_brl(a['valor'])}** ({a['motivo'] or a['tipo']})")
                        conf_a = ac2.checkbox("Confirmar", key=f"cf_aj_{a['id']}")
                        if ac3.button("Excluir", key=f"del_aj_{a['id']}", disabled=not conf_a, use_container_width=True):
                            with SessionLocal() as db:
                                obj_a = db.query(AjusteSaldo).filter(AjusteSaldo.id == a["id"]).first()
                                if obj_a:
                                    db.delete(obj_a)
                                    db.commit()
                            st.rerun()

                # Exclusão de contrato inteiro
                st.divider()
                dc1, dc2 = st.columns([3, 1.2])
                conf_con = dc1.checkbox(f"Confirmar exclusão do contrato #{c['id']} e todo o histórico", key=f"cf_con_{c['id']}")
                if dc2.button("Excluir contrato", key=f"del_con_{c['id']}", disabled=not conf_con, use_container_width=True):
                    with SessionLocal() as db:
                        obj_c = db.query(Contrato).filter(Contrato.id == c["id"]).first()
                        if obj_c:
                            db.delete(obj_c)
                            db.commit()
                    st.rerun()


# ------------------------------------------------------------------------------
# ABA 3: CLIENTES (TUDO EM UMA ÚNICA ABA)
# ------------------------------------------------------------------------------
elif aba == "Clientes":
    topo1, topo2 = st.columns([3, 1])
    with topo1:
        busca_cli = st.text_input(
            "Pesquisar cliente",
            placeholder="Nome, CPF/CNPJ, telefone ou e-mail...",
            key="busca_cli",
        ).strip().lower()
    with topo2:
        st.metric("Total de clientes", len(clientes))

    with st.expander("➕ Cadastrar novo cliente", expanded=(len(clientes) == 0)):
        with st.form("form_novo_cli", clear_on_submit=True):
            nc1, nc2 = st.columns(2)
            with nc1:
                n_nome = st.text_input("Nome completo *")
                n_tel = st.text_input("Telefone / WhatsApp", placeholder="Ex.: 88999990000")
            with nc2:
                n_doc = st.text_input("CPF / CNPJ (opcional)")
                n_email = st.text_input("E-mail (opcional)")
            salvar_cli = st.form_submit_button("Cadastrar cliente", use_container_width=True)

        if salvar_cli:
            if not n_nome.strip():
                st.warning("Informe o nome do cliente.")
            else:
                with SessionLocal() as db:
                    db.add(
                        Cliente(
                            nome=n_nome.strip(),
                            cpf_cnpj=n_doc.strip() or None,
                            telefone=n_tel.strip() or None,
                            email=n_email.strip() or None,
                        )
                    )
                    db.commit()
                st.success(f"Cliente **{n_nome.strip()}** cadastrado!")
                st.rerun()

    # Métricas por cliente
    stats_cli: dict[int, dict] = {}
    for cli in clientes:
        stats_cli[cli["id"]] = {"qtd_total": 0, "qtd_ativos": 0, "saldo": Decimal("0.00")}
    for c in contratos:
        st_c = stats_cli.setdefault(c["cliente_id"], {"qtd_total": 0, "qtd_ativos": 0, "saldo": Decimal("0.00")})
        st_c["qtd_total"] += 1
        if c["calc"]["situacao"] != "quitado":
            st_c["qtd_ativos"] += 1
            st_c["saldo"] += c["calc"]["saldo_devedor"]

    cli_filtrados = [
        cli
        for cli in clientes
        if not busca_cli
        or busca_cli in cli["nome"].lower()
        or busca_cli in cli["cpf_cnpj"].lower()
        or busca_cli in cli["telefone"].lower()
        or busca_cli in cli["email"].lower()
    ]

    if not cli_filtrados:
        st.info("Nenhum cliente encontrado.")
    else:
        for cli in cli_filtrados:
            s = stats_cli[cli["id"]]
            tel_label = cli["telefone"] or "sem telefone"
            titulo = f"👤 {cli['nome']} | {tel_label} | Ativos: {s['qtd_ativos']} | Saldo: {fmt_brl(s['saldo'])}"
            with st.expander(titulo, expanded=False):
                bc1, bc2 = st.columns(2)
                bc1.button(
                    "➕ Novo contrato para este cliente",
                    key=f"go_new_{cli['id']}",
                    on_click=_ir_para_novo_contrato,
                    args=(cli["id"],),
                    use_container_width=True,
                )
                bc2.button(
                    "📄 Ver contratos e extratos",
                    key=f"go_ext_{cli['id']}",
                    on_click=_ir_para_contratos_cliente,
                    args=(cli["id"],),
                    use_container_width=True,
                )

                with st.form(f"form_ed_cli_{cli['id']}"):
                    ec1, ec2 = st.columns(2)
                    with ec1:
                        e_nome = st.text_input("Nome *", value=cli["nome"], key=f"cl_nm_{cli['id']}")
                        e_tel = st.text_input("Telefone / WhatsApp", value=cli["telefone"], key=f"cl_tl_{cli['id']}")
                    with ec2:
                        e_doc = st.text_input("CPF / CNPJ", value=cli["cpf_cnpj"], key=f"cl_dc_{cli['id']}")
                        e_email = st.text_input("E-mail", value=cli["email"], key=f"cl_em_{cli['id']}")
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
                                db.commit()
                        st.success("Dados atualizados.")
                        st.rerun()

                if s["qtd_total"] > 0:
                    st.caption(f"Este cliente possui {s['qtd_total']} contrato(s) vinculado(s). Exclua os contratos antes de remover o cadastro.")
                else:
                    ex1, ex2 = st.columns([3, 1])
                    conf_cli = ex1.checkbox("Confirmar exclusão deste cliente", key=f"cf_cli_{cli['id']}")
                    if ex2.button("Excluir", key=f"del_cli_{cli['id']}", disabled=not conf_cli, use_container_width=True):
                        with SessionLocal() as db:
                            obj_cli = db.query(Cliente).filter(Cliente.id == cli["id"]).first()
                            if obj_cli:
                                db.delete(obj_cli)
                                db.commit()
                        st.rerun()


# ------------------------------------------------------------------------------
# ABA 4: NOVO CONTRATO
# ------------------------------------------------------------------------------
elif aba == "Novo Contrato":
    info_zap = st.session_state.get("ultimo_contrato_zap")
    if info_zap:
        st.success("Contrato registrado! Mensagem pronta para enviar pelo WhatsApp:")
        st.code(info_zap["mensagem"], language=None)
        link_novo = gerar_link_whatsapp(info_zap["telefone"], info_zap["mensagem"], modo_whatsapp)
        z1, z2 = st.columns([2, 1])
        with z1:
            if link_novo:
                st.link_button("📲 Enviar confirmação no WhatsApp", link_novo, use_container_width=True)
            else:
                st.info("Cliente sem telefone cadastrado — copie o texto acima.")
        with z2:
            if st.button("Fechar aviso", use_container_width=True):
                st.session_state.pop("ultimo_contrato_zap", None)
                st.rerun()
        st.divider()

    if not clientes:
        st.info("Cadastre um cliente primeiro na aba **Clientes**.")
        st.button("Ir para Clientes", on_click=lambda: st.session_state.update({"ir_para_aba": "Clientes"}))
    else:
        mapa_cli = {c["id"]: c for c in clientes}
        ids_cli = list(mapa_cli.keys())
        pre_cli = st.session_state.pop("preselecao_cliente_novo", None)
        idx_cli = ids_cli.index(pre_cli) if pre_cli in ids_cli else 0

        with st.form("form_novo_contrato"):
            f1, f2 = st.columns([2, 1.5])
            with f1:
                cid_sel = st.selectbox(
                    "Cliente *",
                    options=ids_cli,
                    index=idx_cli,
                    format_func=lambda cid: mapa_cli[cid]["nome"],
                )
            with f2:
                desc_novo = st.text_input("Referência (opcional)", placeholder="Ex.: Acordo dezembro")

            f3, f4, f5, f6 = st.columns(4)
            with f3:
                dt_ini_novo = st.date_input("Data de início", value=hoje, format="DD/MM/YYYY")
            with f4:
                val_ini_novo = st.number_input("Valor liberado (R$)", min_value=0.01, value=1000.0, step=100.0, format="%.2f")
            with f5:
                taxa_nova = st.number_input("Taxa de juros (%)", min_value=0.0, value=5.0, step=0.25, format="%.2f")
            with f6:
                per_nova = st.selectbox("Periodicidade", PERIODICIDADES, index=0)

            criar_btn = st.form_submit_button("Registrar contrato", use_container_width=True)

        if criar_btn:
            val_dec = arredondar(val_ini_novo)
            taxa_dec = Decimal(str(round(taxa_nova, 4)))
            with SessionLocal() as db:
                novo = Contrato(
                    cliente_id=cid_sel,
                    descricao=desc_novo.strip() or None,
                    data_inicio=dt_ini_novo,
                    valor_inicial=val_dec,
                    taxa_juros=taxa_dec,
                    periodicidade=per_nova,
                )
                db.add(novo)
                db.commit()
                db.refresh(novo)

            calc_prev = calcular_evolucao_saldo(
                valor_inicial=val_dec,
                taxa_percentual=taxa_dec,
                data_inicio=dt_ini_novo,
                periodicidade=per_nova,
                pagamentos=[],
                data_referencia=dt_ini_novo,
                ajustes=[],
            )
            cli_obj = mapa_cli[cid_sel]
            msg_ok = gerar_mensagem_novo_contrato(
                nome_cliente=cli_obj["nome"],
                valor_inicial=val_dec,
                taxa_percentual=taxa_dec,
                periodicidade=per_nova,
                data_inicio=dt_ini_novo,
                primeiro_vencimento=calc_prev["proxima_capitalizacao"],
                juro_primeiro_periodo=calc_prev["juro_proximo_periodo"],
                descricao=desc_novo.strip(),
            )
            st.session_state["ultimo_contrato_zap"] = {
                "telefone": cli_obj["telefone"],
                "mensagem": msg_ok,
            }
            st.rerun()


# ------------------------------------------------------------------------------
# ABA 5: BI & BACKUP
# ------------------------------------------------------------------------------
elif aba == "BI & Backup":
    total_liberado = sum((c["valor_inicial"] for c in contratos), Decimal("0.00"))
    total_recebido = sum((p["valor"] for p in todos_pagamentos), Decimal("0.00"))
    saldo_aberto = sum((c["calc"]["saldo_devedor"] for c in ativos), Decimal("0.00"))
    juros_mes_atual = sum(
        (
            cap["juro"]
            for c in contratos
            for cap in c["calc"]["capitalizacoes"]
            if cap["data"].year == data_ref.year and cap["data"].month == data_ref.month
        ),
        Decimal("0.00"),
    )
    recebido_mes_atual = sum(
        (
            p["valor"]
            for p in todos_pagamentos
            if p["data"].year == data_ref.year and p["data"].month == data_ref.month
        ),
        Decimal("0.00"),
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Capital liberado (histórico)", fmt_brl(total_liberado))
    k2.metric("Recebido (histórico)", fmt_brl(total_recebido))
    k3.metric("Saldo em aberto", fmt_brl(saldo_aberto))
    k4.metric(
        f"Mês {data_ref.strftime('%m/%Y')} (rec. / juros)",
        f"{fmt_brl(recebido_mes_atual)}",
        help=f"Juros apurados no mês de referência: {fmt_brl(juros_mes_atual)}",
    )

    g1, g2 = st.columns(2)
    with g1:
        st.markdown("**Recebimentos por mês**")
        if todos_pagamentos:
            df_pags = pd.DataFrame(
                [
                    {"Mês": p["data"].strftime("%Y-%m"), "Valor": float(p["valor"])}
                    for p in todos_pagamentos
                ]
            )
            df_mes = df_pags.groupby("Mês", as_index=False)["Valor"].sum().sort_values("Mês").tail(12)
            fig_mes = px.bar(df_mes, x="Mês", y="Valor", text_auto=".2f", color_discrete_sequence=["#0F766E"])
            fig_mes.update_layout(
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                font=dict(color="#0F172A"),
                xaxis=dict(title="", tickfont=dict(color="#0F172A")),
                yaxis=dict(title="R$", gridcolor="#E2E8F0", tickfont=dict(color="#0F172A")),
                margin=dict(l=10, r=10, t=20, b=10),
            )
            st.plotly_chart(fig_mes, use_container_width=True)
        else:
            st.info("Ainda não há pagamentos registrados para gerar o gráfico.")

    with g2:
        st.markdown("**Maiores saldos em aberto por cliente**")
        if ativos:
            por_cli: dict[str, float] = {}
            for c in ativos:
                por_cli[c["cliente_nome"]] = por_cli.get(c["cliente_nome"], 0.0) + float(c["calc"]["saldo_devedor"])
            df_rank = (
                pd.DataFrame([{"Cliente": k, "Saldo": v} for k, v in por_cli.items()])
                .sort_values("Saldo", ascending=True)
                .tail(10)
            )
            fig_rk = px.bar(df_rank, x="Saldo", y="Cliente", orientation="h", text_auto=".2f", color_discrete_sequence=["#0284C7"])
            fig_rk.update_layout(
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                font=dict(color="#0F172A"),
                xaxis=dict(title="R$", gridcolor="#E2E8F0", tickfont=dict(color="#0F172A")),
                yaxis=dict(title="", tickfont=dict(color="#0F172A")),
                margin=dict(l=10, r=10, t=20, b=10),
            )
            st.plotly_chart(fig_rk, use_container_width=True)
        else:
            st.info("Nenhum saldo em aberto no momento.")

    st.divider()
    st.markdown("### 📦 Cópias de segurança (Backup)")
    st.caption("Baixe os arquivos e guarde no seu PC, WhatsApp privado ou e-mail.")
    stamp = hoje.strftime("%Y%m%d")
    dl1, dl2 = st.columns(2)
    with dl1:
        st.download_button(
            "⬇️ Baixar Backup Excel (.xlsx)",
            data=_gerar_excel_backup(clientes, contratos, todos_pagamentos, todos_ajustes),
            file_name=f"backup_contratos_{stamp}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with dl2:
        st.download_button(
            "⬇️ Baixar Backup Completo (.json)",
            data=_gerar_json_backup(clientes, contratos, todos_pagamentos, todos_ajustes),
            file_name=f"backup_contratos_{stamp}.json",
            mime="application/json",
            use_container_width=True,
        )