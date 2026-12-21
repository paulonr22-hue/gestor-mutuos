import calendar
import unicodedata
from datetime import date, datetime, timedelta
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


def calcular_evolucao_saldo(
    valor_inicial,
    taxa_percentual,
    data_inicio,
    periodicidade: str,
    pagamentos: list[dict] | None = None,
    data_referencia=None,
    ajustes: list[dict] | None = None,
) -> dict:
    dt_ini = _para_date(data_inicio)
    dt_ref = _para_date(data_referencia) if data_referencia is not None else date.today()
    v_ini = arredondar(valor_inicial)
    taxa = to_decimal(taxa_percentual)

    prox_primeira = avancar_data(dt_ini, periodicidade, 1)
    if dt_ref < dt_ini:
        juro_primeiro = arredondar(v_ini * taxa / Decimal("100"))
        return {
            "saldo_devedor": Decimal("0.00"),
            "total_pago": Decimal("0.00"),
            "total_juros_capitalizados": Decimal("0.00"),
            "total_acrescimos": Decimal("0.00"),
            "total_descontos": Decimal("0.00"),
            "proxima_capitalizacao": prox_primeira,
            "juro_proximo_periodo": juro_primeiro,
            "ultimo_juro_data": None,
            "ultimo_juro_valor": Decimal("0.00"),
            "juro_pendente": Decimal("0.00"),
            "data_cobranca": prox_primeira,
            "valor_cobranca": juro_primeiro,
            "situacao": "futuro",
            "dias_atraso": 0,
            "periodos_vencidos": 0,
            "capitalizacoes": [],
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

    saldo = Decimal("0.00")
    total_pago = Decimal("0.00")
    total_juros = Decimal("0.00")
    total_acrescimos = Decimal("0.00")
    total_descontos = Decimal("0.00")
    periodos_vencidos = 0
    ultimo_juro_data = None
    ultimo_juro_valor = Decimal("0.00")
    pago_desde_ultimo_juro = Decimal("0.00")

    capitalizacoes = []
    extrato = []

    for dt in todas_datas:
        if dt == dt_ini:
            saldo = arredondar(saldo + v_ini)
            extrato.append(
                {
                    "data": dt,
                    "evento": "Início",
                    "descricao": "Valor inicial liberado",
                    "valor": v_ini,
                    "saldo_apos": saldo,
                    "tipo_evento": "inicio",
                }
            )

        if dt in caps_datas and dt > dt_ini and saldo > _TOLERANCIA:
            base = saldo
            juro = arredondar(base * taxa / Decimal("100"))
            if juro > 0:
                saldo = arredondar(saldo + juro)
                total_juros = arredondar(total_juros + juro)
                periodos_vencidos += 1
                ultimo_juro_data = dt
                ultimo_juro_valor = juro
                pago_desde_ultimo_juro = Decimal("0.00")
                capitalizacoes.append(
                    {
                        "data": dt,
                        "base": base,
                        "juro": juro,
                        "saldo_apos": saldo,
                    }
                )
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Juro do período",
                        "descricao": f"Taxa de {float(taxa):.2f}% sobre R$ {base:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                        "valor": juro,
                        "saldo_apos": saldo,
                        "tipo_evento": "juros",
                    }
                )

        for a in ajs_por_data.get(dt, []):
            if a["tipo"] == "acrescimo":
                saldo = arredondar(saldo + a["valor"])
                total_acrescimos = arredondar(total_acrescimos + a["valor"])
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Acréscimo",
                        "descricao": a["motivo"] or "Ajuste de acréscimo",
                        "valor": a["valor"],
                        "saldo_apos": saldo,
                        "tipo_evento": "acrescimo",
                    }
                )
            else:
                saldo = arredondar(saldo - a["valor"])
                total_descontos = arredondar(total_descontos + a["valor"])
                extrato.append(
                    {
                        "data": dt,
                        "evento": "Desconto",
                        "descricao": a["motivo"] or "Ajuste de desconto",
                        "valor": -a["valor"],
                        "saldo_apos": saldo,
                        "tipo_evento": "desconto",
                    }
                )

        for p in pags_por_data.get(dt, []):
            saldo = arredondar(saldo - p["valor"])
            total_pago = arredondar(total_pago + p["valor"])
            if ultimo_juro_data is not None and dt >= ultimo_juro_data:
                pago_desde_ultimo_juro = arredondar(pago_desde_ultimo_juro + p["valor"])
            extrato.append(
                {
                    "data": dt,
                    "evento": "Pagamento",
                    "descricao": p["obs"] or "Pagamento recebido",
                    "valor": -p["valor"],
                    "saldo_apos": saldo,
                    "tipo_evento": "pagamento",
                }
            )

    if saldo <= _TOLERANCIA:
        juro_proximo = Decimal("0.00")
        juro_pendente = Decimal("0.00")
        situacao = "quitado"
        dias_atraso = 0
        data_cobranca = proxima_capitalizacao
        valor_cobranca = Decimal("0.00")
    else:
        juro_proximo = arredondar(saldo * taxa / Decimal("100"))
        if ultimo_juro_data is not None and pago_desde_ultimo_juro + _TOLERANCIA < ultimo_juro_valor:
            juro_pendente = arredondar(ultimo_juro_valor - pago_desde_ultimo_juro)
            data_cobranca = ultimo_juro_data
            valor_cobranca = juro_pendente
            if ultimo_juro_data == dt_ref:
                situacao = "hoje"
                dias_atraso = 0
            else:
                situacao = "vencido"
                dias_atraso = (dt_ref - ultimo_juro_data).days
        else:
            juro_pendente = Decimal("0.00")
            data_cobranca = proxima_capitalizacao
            valor_cobranca = juro_proximo
            situacao = "em_dia"
            dias_atraso = 0

    return {
        "saldo_devedor": saldo,
        "total_pago": total_pago,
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
        "capitalizacoes": capitalizacoes,
        "extrato": extrato,
    }
