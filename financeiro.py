import calendar
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

PERIODICIDADES = [
    "Mensal",
    "Quinzenal",
    "Semanal",
    "Diário",
    "Bimestral",
    "Trimestral",
    "Semestral",
    "Anual",
]

_TOLERANCIA = Decimal("0.005")
_ZERO = Decimal("0.00")


def hoje_fortaleza() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Fortaleza")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


def _sem_acento(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).strip().lower()


def _para_date(valor) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    return date.fromisoformat(str(valor)[:10])


def to_decimal(valor) -> Decimal:
    if isinstance(valor, Decimal):
        return valor
    if valor is None or valor == "":
        return Decimal("0")
    try:
        return Decimal(str(valor))
    except InvalidOperation:
        return Decimal("0")


def arredondar(valor) -> Decimal:
    return to_decimal(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_brl_simples(valor: Decimal) -> str:
    v = arredondar(valor)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def parse_valor_brl(texto: str) -> Decimal:
    limpo = str(texto or "").strip().replace("R$", "").replace(" ", "")
    if not limpo:
        raise ValueError("Valor vazio")

    if "," in limpo and "." in limpo:
        if limpo.rfind(",") > limpo.rfind("."):
            limpo = limpo.replace(".", "").replace(",", ".")
        else:
            limpo = limpo.replace(",", "")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")
    elif "." in limpo:
        partes = limpo.split(".")
        if len(partes) > 2 or (len(partes) == 2 and len(partes[1]) == 3 and partes[1].isdigit()):
            limpo = limpo.replace(".", "")

    return arredondar(Decimal(limpo))


def _somar_meses(data_base: date, meses: int, dia_ancora: int) -> date:
    total_meses = (data_base.year * 12 + (data_base.month - 1)) + meses
    ano = total_meses // 12
    mes = (total_meses % 12) + 1
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    dia = min(dia_ancora, ultimo_dia)
    return date(ano, mes, dia)


def avancar_data(data_inicio: date, periodicidade: str, passos: int) -> date:
    dt_ini = _para_date(data_inicio)
    per = _sem_acento(periodicidade)
    if per in ("diario", "diaria", "dia"):
        return dt_ini + timedelta(days=passos)
    if per == "semanal":
        return dt_ini + timedelta(days=7 * passos)
    if per == "quinzenal":
        return dt_ini + timedelta(days=15 * passos)
    if per == "bimestral":
        return _somar_meses(dt_ini, 2 * passos, dt_ini.day)
    if per == "trimestral":
        return _somar_meses(dt_ini, 3 * passos, dt_ini.day)
    if per == "semestral":
        return _somar_meses(dt_ini, 6 * passos, dt_ini.day)
    if per == "anual":
        return _somar_meses(dt_ini, 12 * passos, dt_ini.day)
    return _somar_meses(dt_ini, passos, dt_ini.day)


def _normalizar_tipo_ajuste(tipo: str) -> str:
    t = _sem_acento(tipo)
    if t in ("desconto", "abatimento", "deducao", "subtrair", "reducao", "-", "credito_cliente"):
        return "desconto"
    return "acrescimo"


def _total_fila_juros(fila_juros: list[dict]) -> Decimal:
    return arredondar(sum((item["valor"] for item in fila_juros), _ZERO))


def _abater_juros_primeiro_fifo(
    valor: Decimal,
    principal: Decimal,
    fila_juros: list[dict],
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Abate juros em aberto primeiro (FIFO do vencimento mais antigo), depois capital.

    Retorna: (novo_principal, juros_abatido, capital_abatido, excedente)
    """
    restante = arredondar(valor)
    juros_abatido = _ZERO

    while restante > _ZERO and fila_juros:
        item = fila_juros[0]
        if item["valor"] <= restante:
            juros_abatido = arredondar(juros_abatido + item["valor"])
            restante = arredondar(restante - item["valor"])
            fila_juros.pop(0)
        else:
            item["valor"] = arredondar(item["valor"] - restante)
            juros_abatido = arredondar(juros_abatido + restante)
            restante = _ZERO

    principal_disp = principal if principal > _ZERO else _ZERO
    capital_abatido = min(restante, principal_disp)
    capital_abatido = arredondar(capital_abatido)
    excedente = arredondar(restante - capital_abatido)
    novo_principal = arredondar(principal - capital_abatido - excedente)
    return novo_principal, juros_abatido, capital_abatido, excedente


def simular_alocacao_pagamento(
    valor_pago,
    principal_aberto,
    juros_aberto,
) -> dict:
    """Prévia instantânea da regra Juros primeiro (art. 354 CC)."""
    val = arredondar(valor_pago)
    if val <= _ZERO:
        p_ab = max(_ZERO, arredondar(principal_aberto))
        j_ab = max(_ZERO, arredondar(juros_aberto))
        return {
            "juros_pago": _ZERO,
            "capital_pago": _ZERO,
            "excedente_pago": _ZERO,
            "principal_restante": p_ab,
            "juros_restante": j_ab,
            "saldo_restante": arredondar(p_ab + j_ab),
        }

    j_ab = max(_ZERO, arredondar(juros_aberto))
    p_ab = max(_ZERO, arredondar(principal_aberto))
    juros_pago = min(val, j_ab)
    restante = arredondar(val - juros_pago)
    capital_pago = min(restante, p_ab)
    excedente = arredondar(restante - capital_pago)
    juros_rest = arredondar(j_ab - juros_pago)
    principal_rest = arredondar(p_ab - capital_pago - excedente)
    return {
        "juros_pago": arredondar(juros_pago),
        "capital_pago": arredondar(capital_pago),
        "excedente_pago": arredondar(excedente),
        "principal_restante": principal_rest,
        "juros_restante": juros_rest,
        "saldo_restante": arredondar(principal_rest + juros_rest),
    }


def calcular_evolucao_saldo(
    valor_inicial,
    taxa_percentual,
    data_inicio,
    periodicidade: str,
    pagamentos: list[dict] | None = None,
    data_referencia=None,
    ajustes: list[dict] | None = None,
) -> dict:
    """Calcula saldo e apropriação de pagamentos pela regra 'Juros primeiro' (FIFO).

    Mantém capitalização composta sobre o saldo devedor total (principal + juros em aberto)
    para preservar integralmente os saldos dos contratos existentes, mas separa claramente:
    - quanto do pagamento quitou juros (resultado/lucro) e quanto amortizou capital;
    - todos os juros em aberto acumulados (multi-período) e o vencimento mais antigo em aberto.
    """
    dt_ini = _para_date(data_inicio)
    dt_ref = _para_date(data_referencia) if data_referencia is not None else hoje_fortaleza()
    v_ini = arredondar(valor_inicial)
    taxa = to_decimal(taxa_percentual)

    prox_primeira = avancar_data(dt_ini, periodicidade, 1)
    if dt_ref < dt_ini:
        juro_primeiro = arredondar(v_ini * taxa / Decimal("100"))
        return {
            "saldo_devedor": _ZERO,
            "principal_aberto": _ZERO,
            "juros_aberto": _ZERO,
            "total_pago": _ZERO,
            "juros_recebidos_total": _ZERO,
            "capital_recebido_total": _ZERO,
            "excedente_recebido_total": _ZERO,
            "total_juros_capitalizados": _ZERO,
            "total_acrescimos": _ZERO,
            "total_descontos": _ZERO,
            "proxima_capitalizacao": prox_primeira,
            "juro_proximo_periodo": juro_primeiro,
            "ultimo_juro_data": None,
            "ultimo_juro_valor": _ZERO,
            "juro_pendente": _ZERO,
            "data_cobranca": prox_primeira,
            "valor_cobranca": juro_primeiro,
            "situacao": "futuro",
            "dias_atraso": 0,
            "periodos_vencidos": 0,
            "periodos_em_atraso": 0,
            "capitalizacoes": [],
            "pagamentos_alocados": [],
            "extrato": [],
        }

    pags_norm = []
    for p in pagamentos or []:
        dt = _para_date(p["data"])
        val = arredondar(p["valor"])
        if dt <= dt_ref and val != 0:
            pags_norm.append(
                {
                    "data": dt,
                    "valor": val,
                    "obs": str(p.get("observacao") or p.get("obs") or "").strip(),
                    "id": p.get("id"),
                }
            )

    ajs_norm = []
    for a in ajustes or []:
        dt = _para_date(a["data"])
        val = arredondar(a["valor"])
        if dt <= dt_ref and val != 0:
            ajs_norm.append(
                {
                    "data": dt,
                    "tipo": _normalizar_tipo_ajuste(a.get("tipo", "acrescimo")),
                    "valor": abs(val),
                    "motivo": str(a.get("motivo") or "").strip(),
                    "id": a.get("id"),
                }
            )

    caps_datas = set()
    passo = 1
    while True:
        dt_cap = avancar_data(dt_ini, periodicidade, passo)
        if dt_cap > dt_ref:
            proxima_capitalizacao = dt_cap
            break
        caps_datas.add(dt_cap)
        passo += 1
        if passo > 5000:
            proxima_capitalizacao = dt_cap
            break

    pags_por_data: dict[date, list[dict]] = {}
    for p in pags_norm:
        pags_por_data.setdefault(p["data"], []).append(p)

    ajs_por_data: dict[date, list[dict]] = {}
    for a in ajs_norm:
        ajs_por_data.setdefault(a["data"], []).append(a)

    todas_datas = sorted({dt_ini} | caps_datas | set(pags_por_data.keys()) | set(ajs_por_data.keys()))

    principal = _ZERO
    fila_juros: list[dict] = []
    total_pago = _ZERO
    juros_recebidos_total = _ZERO
    capital_recebido_total = _ZERO
    excedente_recebido_total = _ZERO
    total_juros = _ZERO
    total_acrescimos = _ZERO
    total_descontos = _ZERO
    periodos_vencidos = 0
    ultimo_juro_data = None
    ultimo_juro_valor = _ZERO

    capitalizacoes = []
    pagamentos_alocados = []
    extrato = []

    for dt in todas_datas:
        if dt == dt_ini:
            principal = arredondar(principal + v_ini)
            saldo_atual = arredondar(principal + _total_fila_juros(fila_juros))
            extrato.append(
                {
                    "data": dt,
                    "evento": "Início",
                    "descricao": "Valor inicial liberado",
                    "valor": v_ini,
                    "juros_pago": _ZERO,
                    "capital_pago": _ZERO,
                    "saldo_apos": saldo_atual,
                    "tipo_evento": "inicio",
                }
            )

        saldo_antes_cap = arredondar(principal + _total_fila_juros(fila_juros))
        if dt in caps_datas and dt > dt_ini and saldo_antes_cap > _TOLERANCIA:
            base = saldo_antes_cap
            juro = arredondar(base * taxa / Decimal("100"))
            if juro > _ZERO:
                fila_juros.append({"data": dt, "valor": juro})
                total_juros = arredondar(total_juros + juro)
                periodos_vencidos += 1
                ultimo_juro_data = dt
                ultimo_juro_valor = juro
                saldo_atual = arredondar(principal + _total_fila_juros(fila_juros))
                capitalizacoes.append(
                    {
                        "data": dt,
                        "base": base,
                        "juro": juro,
                        "saldo_apos": saldo_atual,
                    }
                )
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Juro do período",
                        "descricao": f"Taxa de {str(taxa.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)).replace('.', ',')}% sobre {_fmt_brl_simples(base)}",
                        "valor": juro,
                        "juros_pago": _ZERO,
                        "capital_pago": _ZERO,
                        "saldo_apos": saldo_atual,
                        "tipo_evento": "juros",
                    }
                )

        for a in ajs_por_data.get(dt, []):
            if a["tipo"] == "acrescimo":
                principal = arredondar(principal + a["valor"])
                total_acrescimos = arredondar(total_acrescimos + a["valor"])
                saldo_atual = arredondar(principal + _total_fila_juros(fila_juros))
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Acréscimo",
                        "descricao": a["motivo"] or "Ajuste de acréscimo",
                        "valor": a["valor"],
                        "juros_pago": _ZERO,
                        "capital_pago": _ZERO,
                        "saldo_apos": saldo_atual,
                        "tipo_evento": "acrescimo",
                    }
                )
            else:
                principal, desc_j, desc_c, desc_ex = _abater_juros_primeiro_fifo(
                    a["valor"], principal, fila_juros
                )
                total_descontos = arredondar(total_descontos + a["valor"])
                saldo_atual = arredondar(principal + _total_fila_juros(fila_juros))
                det_desc = a["motivo"] or "Ajuste de desconto"
                if desc_j > _ZERO or desc_c > _ZERO:
                    det_desc = f"{det_desc} (Juros: {_fmt_brl_simples(desc_j)} | Capital: {_fmt_brl_simples(desc_c + desc_ex)})"
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Desconto",
                        "descricao": det_desc,
                        "valor": -a["valor"],
                        "juros_pago": _ZERO,
                        "capital_pago": _ZERO,
                        "saldo_apos": saldo_atual,
                        "tipo_evento": "desconto",
                    }
                )

        for p in pags_por_data.get(dt, []):
            if p["valor"] > _ZERO:
                principal, j_pg, c_pg, ex_pg = _abater_juros_primeiro_fifo(
                    p["valor"], principal, fila_juros
                )
            else:
                # Estorno/ajuste negativo raro: devolve ao principal
                principal = arredondar(principal - p["valor"])
                j_pg, c_pg, ex_pg = _ZERO, p["valor"], _ZERO

            total_pago = arredondar(total_pago + p["valor"])
            juros_recebidos_total = arredondar(juros_recebidos_total + j_pg)
            capital_recebido_total = arredondar(capital_recebido_total + c_pg)
            excedente_recebido_total = arredondar(excedente_recebido_total + ex_pg)
            saldo_atual = arredondar(principal + _total_fila_juros(fila_juros))

            pagamentos_alocados.append(
                {
                    "id": p["id"],
                    "data": dt,
                    "valor": p["valor"],
                    "obs": p["obs"],
                    "juros_pago": j_pg,
                    "capital_pago": c_pg,
                    "excedente_pago": ex_pg,
                }
            )
            obs_base = p["obs"] or "Pagamento recebido"
            partes_aloc = [
                f"Juros: {_fmt_brl_simples(j_pg)}",
                f"Capital: {_fmt_brl_simples(c_pg)}",
            ]
            if ex_pg > _ZERO:
                partes_aloc.append(f"Exced.: {_fmt_brl_simples(ex_pg)}")
            extrato.append(
                {
                    "data": dt,
                    "evento": "Pagamento",
                    "descricao": f"{obs_base} ({' | '.join(partes_aloc)})",
                    "valor": -p["valor"],
                    "juros_pago": j_pg,
                    "capital_pago": c_pg,
                    "excedente_pago": ex_pg,
                    "saldo_apos": saldo_atual,
                    "tipo_evento": "pagamento",
                }
            )

    juros_aberto = _total_fila_juros(fila_juros)
    saldo = arredondar(principal + juros_aberto)

    if saldo <= _TOLERANCIA:
        principal_aberto = _ZERO
        juros_aberto = _ZERO
        juro_proximo = _ZERO
        juro_pendente = _ZERO
        situacao = "quitado"
        dias_atraso = 0
        periodos_em_atraso = 0
        data_cobranca = proxima_capitalizacao
        valor_cobranca = _ZERO
    else:
        principal_aberto = max(_ZERO, arredondar(principal))
        juro_proximo = arredondar(saldo * taxa / Decimal("100"))
        if juros_aberto > _TOLERANCIA and fila_juros:
            juro_pendente = juros_aberto
            data_cobranca = fila_juros[0]["data"]
            valor_cobranca = juro_pendente
            periodos_em_atraso = len(fila_juros)
            if data_cobranca == dt_ref:
                situacao = "hoje"
                dias_atraso = 0
            else:
                situacao = "vencido"
                dias_atraso = (dt_ref - data_cobranca).days
        else:
            juro_pendente = _ZERO
            data_cobranca = proxima_capitalizacao
            valor_cobranca = juro_proximo
            situacao = "em_dia"
            dias_atraso = 0
            periodos_em_atraso = 0

    return {
        "saldo_devedor": saldo,
        "principal_aberto": principal_aberto,
        "juros_aberto": juros_aberto,
        "total_pago": total_pago,
        "juros_recebidos_total": juros_recebidos_total,
        "capital_recebido_total": capital_recebido_total,
        "excedente_recebido_total": excedente_recebido_total,
        "total_juros_capitalizados": total_juros,
        "total_acrescimos": total_acrescimos,
        "total_descontos": total_descontos,
        "proxima_capitalizacao": proxima_capitalizacao,
        "juro_proximo_periodo": juro_proximo,
        "ultimo_juro_data": ultimo_juro_data,
        "ultimo_juro_valor": ultimo_juro_valor,
        "juro_pendente": juro_pendente,
        "data_cobranca": data_cobranca,
        "valor_cobranca": valor_cobranca,
        "situacao": situacao,
        "dias_atraso": dias_atraso,
        "periodos_vencidos": periodos_vencidos,
        "periodos_em_atraso": periodos_em_atraso,
        "capitalizacoes": capitalizacoes,
        "pagamentos_alocados": pagamentos_alocados,
        "extrato": extrato,
    }
