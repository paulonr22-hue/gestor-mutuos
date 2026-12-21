from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import calendar

DOIS_DECIMAIS = Decimal("0.01")


def arredondar(valor: Decimal) -> Decimal:
    return valor.quantize(DOIS_DECIMAIS, rounding=ROUND_HALF_UP)


def avancar_periodo(data_base: date, periodicidade: str) -> date:
    """Avança 1 dia, 1 semana ou 1 mês a partir de uma data."""
    p = periodicidade.strip().upper().replace("Á", "A")
    if p == "DIARIO":
        return data_base + timedelta(days=1)
    elif p == "SEMANAL":
        return data_base + timedelta(days=7)
    elif p == "MENSAL":
        mes = data_base.month
        ano = data_base.year + (1 if mes == 12 else 0)
        mes = 1 if mes == 12 else mes + 1
        ultimo_dia = calendar.monthrange(ano, mes)[1]
        dia = min(data_base.day, ultimo_dia)
        return date(ano, mes, dia)
    raise ValueError(f"Periodicidade inválida: {periodicidade}")


def calcular_evolucao_saldo(
    valor_inicial: Decimal,
    taxa_percentual: Decimal,
    data_inicio: date,
    periodicidade: str,
    pagamentos: list[dict],
    data_referencia: date | None = None,
    ajustes: list[dict] | None = None,
) -> dict:
    """
    Calcula o saldo devedor atualizado até data_referencia,
    capitalizando os juros por período (DIARIO, SEMANAL, MENSAL),
    abatendo pagamentos e aplicando ajustes manuais (ACRESCIMO, DESCONTO, REDEFINIR).
    """
    if data_referencia is None:
        data_referencia = date.today()

    taxa = Decimal(str(taxa_percentual)) / Decimal("100")
    saldo = arredondar(Decimal(str(valor_inicial)))
    total_juros = Decimal("0.00")
    total_pago = Decimal("0.00")
    total_ajustes = Decimal("0.00")

    pagamentos_ord = sorted(
        [{"data": p["data"], "valor": arredondar(Decimal(str(p["valor"])))} for p in pagamentos],
        key=lambda x: x["data"],
    )
    ajustes_ord = sorted(
        [
            {
                "data": a["data"],
                "tipo": str(a["tipo"]).strip().upper(),
                "valor": arredondar(Decimal(str(a["valor"]))),
                "motivo": (a.get("motivo") or "").strip(),
            }
            for a in (ajustes or [])
        ],
        key=lambda x: x["data"],
    )

    idx_pag = 0
    idx_aj = 0

    extrato = [{
        "data": data_inicio,
        "evento": "Início do contrato",
        "juro_periodo": Decimal("0.00"),
        "valor_pago": Decimal("0.00"),
        "ajuste_liquido": Decimal("0.00"),
        "delta_saldo": saldo,
        "saldo": saldo,
    }]

    proxima_cap = avancar_periodo(data_inicio, periodicidade)

    while True:
        candidatos = []
        if proxima_cap <= data_referencia:
            candidatos.append((proxima_cap, 1, "CAP"))
        if idx_pag < len(pagamentos_ord) and pagamentos_ord[idx_pag]["data"] <= data_referencia:
            candidatos.append((pagamentos_ord[idx_pag]["data"], 2, "PAG"))
        if idx_aj < len(ajustes_ord) and ajustes_ord[idx_aj]["data"] <= data_referencia:
            candidatos.append((ajustes_ord[idx_aj]["data"], 3, "AJ"))

        if not candidatos:
            break

        _, _, tipo_evento = min(candidatos, key=lambda x: (x[0], x[1]))

        if tipo_evento == "CAP":
            saldo_antes = saldo
            juro = arredondar(saldo * taxa) if saldo > Decimal("0.00") else Decimal("0.00")
            saldo = arredondar(saldo + juro)
            delta = saldo - saldo_antes
            total_juros += juro
            extrato.append({
                "data": proxima_cap,
                "evento": f"Juro ({periodicidade.lower()})",
                "juro_periodo": juro,
                "valor_pago": Decimal("0.00"),
                "ajuste_liquido": Decimal("0.00"),
                "delta_saldo": delta,
                "saldo": saldo,
            })
            proxima_cap = avancar_periodo(proxima_cap, periodicidade)

        elif tipo_evento == "PAG":
            pag = pagamentos_ord[idx_pag]
            idx_pag += 1
            saldo_antes = saldo
            saldo = arredondar(saldo - pag["valor"])
            if saldo < Decimal("0.00"):
                saldo = Decimal("0.00")
            delta = saldo - saldo_antes
            total_pago += pag["valor"]
            extrato.append({
                "data": pag["data"],
                "evento": "Pagamento / Abate",
                "juro_periodo": Decimal("0.00"),
                "valor_pago": pag["valor"],
                "ajuste_liquido": Decimal("0.00"),
                "delta_saldo": delta,
                "saldo": saldo,
            })

        else:  # AJ
            aj = ajustes_ord[idx_aj]
            idx_aj += 1
            saldo_antes = saldo

            if aj["tipo"] == "ACRESCIMO":
                saldo = arredondar(saldo + aj["valor"])
                rotulo = "Ajuste (+ Acréscimo)"
            elif aj["tipo"] == "DESCONTO":
                saldo = arredondar(saldo - aj["valor"])
                if saldo < Decimal("0.00"):
                    saldo = Decimal("0.00")
                rotulo = "Ajuste (- Desconto)"
            elif aj["tipo"] == "REDEFINIR":
                saldo = arredondar(aj["valor"])
                if saldo < Decimal("0.00"):
                    saldo = Decimal("0.00")
                rotulo = "Saldo redefinido"
            else:
                raise ValueError(f"Tipo de ajuste inválido: {aj['tipo']}")

            delta = saldo - saldo_antes
            total_ajustes += delta
            evento = f"{rotulo}: {aj['motivo']}" if aj["motivo"] else rotulo
            extrato.append({
                "data": aj["data"],
                "evento": evento,
                "juro_periodo": Decimal("0.00"),
                "valor_pago": Decimal("0.00"),
                "ajuste_liquido": delta,
                "delta_saldo": delta,
                "saldo": saldo,
            })

    juro_proximo_periodo = arredondar(saldo * taxa) if saldo > Decimal("0.00") else Decimal("0.00")

    return {
        "saldo_devedor": saldo,
        "total_juros": total_juros,
        "total_pago": total_pago,
        "total_ajustes": total_ajustes,
        "juro_proximo_periodo": juro_proximo_periodo,
        "proxima_capitalizacao": proxima_cap,
        "extrato": extrato,
    }