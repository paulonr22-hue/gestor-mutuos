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
