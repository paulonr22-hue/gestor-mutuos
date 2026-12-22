"""Testes rápidos de cálculo financeiro (Decimal + regra Juros primeiro).

Execute com: python test_financeiro.py
"""

from datetime import date
from decimal import Decimal

from financeiro import (
    avancar_data,
    calcular_evolucao_saldo,
    parse_valor_brl,
    simular_alocacao_pagamento,
)


def _run_all() -> None:
    # 1. Pagamento exatamente igual ao juro
    c1 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 11, 5), "valor": Decimal("100.00"), "obs": "Pix"}],
        data_referencia=date(2026, 11, 10),
    )
    assert c1["saldo_devedor"] == Decimal("1000.00"), c1
    assert c1["principal_aberto"] == Decimal("1000.00"), c1
    assert c1["juros_aberto"] == Decimal("0.00"), c1
    assert c1["juros_recebidos_total"] == Decimal("100.00"), c1
    assert c1["capital_recebido_total"] == Decimal("0.00"), c1
    assert c1["situacao"] == "em_dia", c1
    assert c1["data_cobranca"] == date(2026, 12, 1), c1

    # 2. Pagamento parcial menor que o juro
    c2 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 11, 5), "valor": Decimal("40.00")}],
        data_referencia=date(2026, 11, 10),
    )
    assert c2["saldo_devedor"] == Decimal("1060.00"), c2
    assert c2["principal_aberto"] == Decimal("1000.00"), c2
    assert c2["juros_aberto"] == Decimal("60.00"), c2
    assert c2["valor_cobranca"] == Decimal("60.00"), c2
    assert c2["juros_recebidos_total"] == Decimal("40.00"), c2
    assert c2["capital_recebido_total"] == Decimal("0.00"), c2
    assert c2["situacao"] == "vencido", c2
    assert c2["dias_atraso"] == 9, c2

    # 3. Pagamento maior que o juro (Juros primeiro -> resto abate capital!)
    c3 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 11, 5), "valor": Decimal("300.00")}],
        data_referencia=date(2026, 11, 10),
    )
    assert c3["saldo_devedor"] == Decimal("800.00"), c3
    assert c3["principal_aberto"] == Decimal("800.00"), c3
    assert c3["juros_aberto"] == Decimal("0.00"), c3
    assert c3["juros_recebidos_total"] == Decimal("100.00"), c3
    assert c3["capital_recebido_total"] == Decimal("200.00"), c3
    assert c3["valor_cobranca"] == Decimal("80.00"), c3
    assert c3["situacao"] == "em_dia", c3

    # 4. Dois meses em atraso (FIFO): total juros = 100 + 110 = 210, atraso real desde 01/11!
    c4 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[],
        data_referencia=date(2026, 12, 22),
    )
    assert c4["saldo_devedor"] == Decimal("1210.00"), c4
    assert c4["principal_aberto"] == Decimal("1000.00"), c4
    assert c4["juros_aberto"] == Decimal("210.00"), c4
    assert c4["valor_cobranca"] == Decimal("210.00"), c4
    assert c4["data_cobranca"] == date(2026, 11, 1), c4
    assert c4["dias_atraso"] == 51, c4
    assert c4["periodos_em_atraso"] == 2, c4

    # 5. Quitação parcial de 2 meses em atraso: pagar R$ 100 quita 01/11 e mantém 01/12 (R$ 110, 21d)
    c5 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 12, 5), "valor": Decimal("100.00")}],
        data_referencia=date(2026, 12, 22),
    )
    assert c5["saldo_devedor"] == Decimal("1110.00"), c5
    assert c5["juros_aberto"] == Decimal("110.00"), c5
    assert c5["data_cobranca"] == date(2026, 12, 1), c5
    assert c5["dias_atraso"] == 21, c5
    assert c5["periodos_em_atraso"] == 1, c5

    # 6. Pagar R$ 250 sobre 2 meses em atraso -> R$ 210 juros + R$ 40 capital
    c6 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 12, 5), "valor": Decimal("250.00")}],
        data_referencia=date(2026, 12, 22),
    )
    assert c6["saldo_devedor"] == Decimal("960.00"), c6
    assert c6["principal_aberto"] == Decimal("960.00"), c6
    assert c6["juros_aberto"] == Decimal("0.00"), c6
    assert c6["juros_recebidos_total"] == Decimal("210.00"), c6
    assert c6["capital_recebido_total"] == Decimal("40.00"), c6
    assert c6["situacao"] == "em_dia", c6

    # 7. Quitação integral com excedente
    c7 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 11, 5), "valor": Decimal("1150.00")}],
        data_referencia=date(2026, 11, 10),
    )
    assert c7["situacao"] == "quitado", c7
    assert c7["juros_recebidos_total"] == Decimal("100.00"), c7
    assert c7["capital_recebido_total"] == Decimal("1000.00"), c7
    assert c7["excedente_recebido_total"] == Decimal("50.00"), c7
    assert c7["saldo_devedor"] == Decimal("-50.00"), c7

    # 8. Desconto abate juros primeiro antes de capital
    c8 = calcular_evolucao_saldo(
        valor_inicial=Decimal("1000.00"),
        taxa_percentual=Decimal("10.00"),
        data_inicio=date(2026, 10, 1),
        periodicidade="Mensal",
        ajustes=[{"data": date(2026, 11, 2), "tipo": "desconto", "valor": Decimal("60.00")}],
        pagamentos=[{"data": date(2026, 11, 3), "valor": Decimal("200.00")}],
        data_referencia=date(2026, 11, 10),
    )
    assert c8["juros_recebidos_total"] == Decimal("40.00"), c8
    assert c8["capital_recebido_total"] == Decimal("160.00"), c8
    assert c8["saldo_devedor"] == Decimal("840.00"), c8

    # 9. Precisão Decimal sem deriva de float (3,33% em 12 meses)
    c9 = calcular_evolucao_saldo(
        valor_inicial=Decimal("100.00"),
        taxa_percentual=Decimal("3.33"),
        data_inicio=date(2026, 1, 1),
        periodicidade="Mensal",
        pagamentos=[{"data": date(2026, 6, 15), "valor": Decimal("25.55")}],
        data_referencia=date(2027, 1, 1),
    )
    aloc = c9["pagamentos_alocados"][0]
    assert aloc["juros_pago"] + aloc["capital_pago"] + aloc["excedente_pago"] == Decimal("25.55"), aloc
    assert c9["saldo_devedor"] == c9["principal_aberto"] + c9["juros_aberto"], c9

    # 10. Âncora de fim de mês (31/01 -> 28/02 -> 31/03)
    assert avancar_data(date(2026, 1, 31), "Mensal", 1) == date(2026, 2, 28)
    assert avancar_data(date(2026, 1, 31), "Mensal", 2) == date(2026, 3, 31)

    # 11. Simulação instantânea bate com regra
    s = simular_alocacao_pagamento(Decimal("300.00"), Decimal("1000.00"), Decimal("200.00"))
    assert s["juros_pago"] == Decimal("200.00")
    assert s["capital_pago"] == Decimal("100.00")
    assert s["saldo_restante"] == Decimal("900.00")

    # 12. Parse BRL
    assert parse_valor_brl("R$ 1.250,50") == Decimal("1250.50")
    assert parse_valor_brl("1.000") == Decimal("1000.00")

    print("TODOS OS 12 TESTES FINANCEIROS PASSARAM COM EXATIDÃO DECIMAL!")


if __name__ == "__main__":
    _run_all()
