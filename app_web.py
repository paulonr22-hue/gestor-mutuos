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
from decimal import Decimal, InvalidOperation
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

st.set_page_config(
    page_title="Gestor de Contratos",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="auto",
)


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
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return agora_fortaleza().date()


def _para_date(val, padrao: date | None = None) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except Exception:
            pass
    return padrao or hoje_brasil()


def to_decimal(val, padrao: str = "0.00") -> Decimal:
    if isinstance(val, Decimal):
        return val
    if val is None or val == "":
        return Decimal(padrao)
    try:
        return Decimal(str(val).replace(",", "."))
    except (InvalidOperation, ValueError):
        return Decimal(padrao)


def _sem_acento(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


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


def _bi_to_excel_bytes(df: pd.DataFrame, nome_aba: str = "Dados") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=nome_aba[:31])
    return buf.getvalue()


def _bi_render_downloads(df: pd.DataFrame, prefixo: str, key_suffix: str, hoje_ref: date) -> None:
    c_x, c_c, _ = st.columns([1.2, 1.0, 4.0])
    with c_x:
        if not df.empty:
            st.download_button(
                "📥 Exportar Excel (.xlsx)",
                data=_bi_to_excel_bytes(df, prefixo),
                file_name=f"{prefixo}_{hoje_ref.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"bi_xlsx_{key_suffix}",
                width="stretch",
            )
    with c_c:
        if not df.empty:
            st.download_button(
                "📄 Exportar CSV",
                data=df.to_csv(index=False, sep=";").encode("utf-8-sig"),
                file_name=f"{prefixo}_{hoje_ref.strftime('%Y%m%d')}.csv",
                mime="text/csv",
                key=f"bi_csv_{key_suffix}",
                width="stretch",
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


def _bi_construir_base(hoje_ref: date):
    def _query_bi():
        with SessionLocal() as db:
            contratos_db = (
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
            snapshot = []
            for ct in contratos_db:
                if not ct.cliente or not ct.cliente.ativo:
                    continue
                pags = [
                    {
                        "id": p.id,
                        "data": p.data_pagamento,
                        "valor": arredondar(to_decimal(p.valor)),
                        "obs": p.observacao or "",
                    }
                    for p in ct.pagamentos
                    if p.ativo
                ]
                ajs = [
                    {
                        "id": a.id,
                        "data": a.data_ajuste,
                        "tipo": a.tipo,
                        "valor": arredondar(to_decimal(a.valor)),
                        "motivo": a.motivo or "",
                    }
                    for a in ct.ajustes
                    if a.ativo
                ]
                snapshot.append(
                    {
                        "id": ct.id,
                        "cliente_nome": ct.cliente.nome,
                        "cidade": ct.cliente.cidade or "Não informada",
                        "periodicidade": (ct.periodicidade or "mensal").lower(),
                        "data_inicio": _para_date(ct.data_inicio, hoje_ref),
                        "valor_inicial": arredondar(to_decimal(ct.valor_inicial)),
                        "taxa_percentual": to_decimal(ct.taxa_juros),
                        "observacao": ct.descricao or "",
                        "pagamentos": pags,
                        "ajustes": ajs,
                    }
                )
            return snapshot

    contratos_snap = executar_com_retry(_query_bi, tentativas=3, espera_base=1.5)
    movs_saidas, movs_entradas, pos_contratos, previsao_atrasos = [], [], [], []
    for ct in contratos_snap:
        calc = calcular_evolucao_saldo(
            valor_inicial=ct["valor_inicial"],
            taxa_percentual=ct["taxa_percentual"],
            data_inicio=ct["data_inicio"],
            periodicidade=ct["periodicidade"],
            pagamentos=ct["pagamentos"],
            data_referencia=hoje_ref,
            ajustes=ct["ajustes"],
        )
        alocados = calc.get("pagamentos_alocados", [])
        consec_juros = 0
        ultimo_pg_data = None
        for p in sorted(alocados, key=lambda x: _para_date(x["data"], hoje_ref)):
            dt_p = _para_date(p["data"], hoje_ref)
            v_p = arredondar(to_decimal(p["valor"]))
            j_p = arredondar(to_decimal(p["juros_pago"]))
            c_p = arredondar(to_decimal(p["capital_pago"]))
            tipo_p = _bi_classificar_tipo_pg(j_p, c_p)
            consec_juros = (consec_juros + 1) if tipo_p == "Juros" else (0 if c_p > Decimal("0.00") else consec_juros)
            ultimo_pg_data = dt_p
            movs_entradas.append({
                "contrato_id": ct["id"],
                "cliente": ct["cliente_nome"],
                "cidade": ct["cidade"],
                "periodicidade": ct["periodicidade"].title(),
                "status_contrato": "Quitado" if calc["situacao"] == "quitado" else "Ativo",
                "data": dt_p,
                "valor": v_p,
                "juros_pago": j_p,
                "capital_pago": c_p,
                "tipo": tipo_p,
                "obs": p.get("obs") or "",
            })
        principal_ab = arredondar(to_decimal(calc.get("principal_aberto", 0)))
        juros_ab = arredondar(to_decimal(calc.get("juros_aberto", 0)))
        saldo_ab = arredondar(to_decimal(calc.get("saldo_devedor", 0)))
        esta_quitado = calc["situacao"] == "quitado" or saldo_ab <= Decimal("0.01")
        pos_contratos.append({
            "contrato_id": ct["id"],
            "cliente": ct["cliente_nome"],
            "cidade": ct["cidade"],
            "periodicidade": ct["periodicidade"].title(),
            "status": "Quitado" if esta_quitado else "Ativo",
            "data_inicio": ct["data_inicio"],
            "taxa": ct["taxa_percentual"],
            "capital_emprestado": ct["valor_inicial"],
            "capital_pago": arredondar(to_decimal(calc.get("capital_recebido_total", 0))),
            "saldo_principal": principal_ab,
            "juros_gerados": arredondar(to_decimal(calc.get("juros_gerados_total", juros_ab))),
            "juros_pagos": arredondar(to_decimal(calc.get("juros_recebidos_total", 0))),
            "juros_aberto": juros_ab,
            "total_praca": saldo_ab,
            "total_pago": arredondar(to_decimal(calc.get("total_pago", 0))),
            "saldo_liquido": arredondar(to_decimal(calc.get("total_pago", 0)) - ct["valor_inicial"]),
            "dias_atraso": int(calc.get("dias_atraso", 0)) if not esta_quitado else 0,
            "prox_vencimento": _para_date(calc.get("data_cobranca"), hoje_ref) if calc.get("data_cobranca") else None,
            "ultimo_pagamento": ultimo_pg_data,
            "alerta_rolagem": consec_juros >= 3,
            "seq_so_juros": consec_juros,
        })
    return pos_contratos, movs_entradas, movs_saidas, previsao_atrasos


@st.cache_data(ttl=60, show_spinner=False)
def _bi_carregar_cache(hoje_iso: str):
    return _bi_construir_base(date.fromisoformat(hoje_iso))


def render_aba_bi(hoje_ref: date) -> None:
    st.subheader("BI — Inteligência Financeira da Carteira")
    pos_all, ent_all, sai_all, prev_all = _bi_carregar_cache(hoje_ref.isoformat())
    pos_ativos = [r for r in pos_all if r["status"] == "Ativo" and r["total_praca"] > Decimal("0.01")]
    dinheiro_praca = arredondar(sum((r["total_praca"] for r in pos_ativos), Decimal("0.00")))

    _, _, _, _, sb5 = st.tabs(["Posição", "Entradas", "Saídas", "Previsão", "Ranking"])
    with sb5:
        rk_map = {}
        for r in pos_all:
            g = rk_map.setdefault(
                r["cliente"],
                {
                    "t_praca": Decimal("0"),
                    "j_pg": Decimal("0"),
                    "s_liq": Decimal("0"),
                    "atrasos": 0,
                    "rolagem": False,
                    "seq_j": 0,
                },
            )
            g["t_praca"] += r["total_praca"]
            g["j_pg"] += r["juros_pagos"]
            g["s_liq"] += r["saldo_liquido"]
            if r["dias_atraso"] > 0:
                g["atrasos"] += 1
            if r["alerta_rolagem"]:
                g["rolagem"] = True
            g["seq_j"] = max(g["seq_j"], r["seq_so_juros"])

        df_rk = pd.DataFrame([
            {
                "Cliente": cli,
                "Total na Praça": fmt_brl(g["t_praca"]),
                "% da Praça": (
                    f"{str(arredondar(g['t_praca'] / dinheiro_praca * Decimal('100'))).replace('.', ',')}%"
                    if dinheiro_praca > Decimal("0")
                    else "0,00%"
                ),
                "Lucro Gerado (Juros Pagos)": fmt_brl(g["j_pg"]),
                "Saldo Líquido (Payback)": fmt_brl(g["s_liq"]),
                "Nº Atrasos": g["atrasos"],
                "Alerta de Rolagem (>=3x só juros)": (
                    f'⚠️ Sim ({g["seq_j"]}x)' if g["rolagem"] else "Não"
                ),
            }
            for cli, g in sorted(rk_map.items(), key=lambda x: x[1]["t_praca"], reverse=True)
        ])
        st.dataframe(df_rk, width="stretch", hide_index=True)
        _bi_render_downloads(df_rk, "ranking_clientes", "rk", hoje_ref)


ENABLE_PLANILHA_15D = _feature_flag("ENABLE_PLANILHA_15D", default=True)
hoje = hoje_brasil()
aba = st.radio("Navegação", options=["BI", "Sistema"], horizontal=True, label_visibility="collapsed")

if aba == "BI":
    render_aba_bi(hoje)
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
