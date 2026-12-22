#!/usr/bin/env python3
"""Restaura um backup técnico (.json.gz) gerado pelo Gestor de Contratos v1.0.

Exemplos:
  python restaurar_backup.py backup_geral_2026-12-22_08h10.json.gz --simular
  python restaurar_backup.py backup_geral_2026-12-22_08h10.json.gz --banco sqlite:///teste_restore.db
  python restaurar_backup.py backup_geral_2026-12-22_08h10.json.gz --banco postgresql://...
"""

import argparse
import gzip
import hashlib
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    return dt


def _parse_date(val: str) -> date:
    return date.fromisoformat(str(val)[:10])


def carregar_e_validar(caminho: str) -> dict:
    with open(caminho, "rb") as f:
        gz_data = f.read()
    raw = gzip.decompress(gz_data).decode("utf-8")
    envelope = json.loads(raw)

    dados = envelope.get("dados")
    if not isinstance(dados, dict):
        raise ValueError("Arquivo inválido: bloco 'dados' ausente.")

    dados_canon = json.dumps(dados, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    sha_calc = hashlib.sha256(dados_canon.encode("utf-8")).hexdigest()
    sha_esp = str(envelope.get("sha256") or "")
    if sha_calc != sha_esp:
        raise ValueError(f"FALHA DE INTEGRIDADE SHA-256! Esperado={sha_esp}, Calculado={sha_calc}")

    return envelope


def main() -> int:
    parser = argparse.ArgumentParser(description="Restaurar backup .json.gz do Gestor de Contratos.")
    parser.add_argument("arquivo", help="Caminho para o arquivo backup_geral_*.json.gz")
    parser.add_argument("--banco", default="", help="URL do banco de destino (padrão: env DATABASE_URL)")
    parser.add_argument("--simular", action="store_true", help="Valida integridade e exibe contagens sem gravar")
    parser.add_argument("--limpar-antes", action="store_true", help="Apaga dados atuais antes de restaurar")
    args = parser.parse_args()

    envelope = carregar_e_validar(args.arquivo)
    dados = envelope["dados"]

    print(f"Versão do app no backup : {envelope.get('versao_app')}")
    print(f"Gerado em (Fortaleza)   : {envelope.get('gerado_em')}")
    print(f"SHA-256 conferido       : OK ({envelope['sha256'][:16]}...)")
    print(f"Saldos ativos (ref)     : R$ {envelope.get('soma_saldos_ativos')} ({envelope.get('data_ref_saldos')})")
    print("Contagens no arquivo    :")
    for tabela, qtd in envelope.get("contagens", {}).items():
        print(f"  - {tabela}: {qtd}")

    if args.simular:
        print("\n[SIMULAÇÃO] Integridade aprovada. Nenhum dado foi alterado.")
        return 0

    if args.banco:
        os.environ["DATABASE_URL"] = args.banco
    elif not os.getenv("DATABASE_URL"):
        print("\nERRO: Informe --banco URL ou defina DATABASE_URL no ambiente.", file=sys.stderr)
        return 2

    from sqlalchemy import text
    import database as dbm
    from financeiro import arredondar, calcular_evolucao_saldo

    dbm.init_db()

    ordem_tabelas = [
        ("clientes", dbm.Cliente),
        ("chaves_pix", dbm.ChavePix),
        ("contratos", dbm.Contrato),
        ("pagamentos", dbm.Pagamento),
        ("ajustes_saldo", dbm.AjusteSaldo),
        ("app_meta", dbm.AppMeta),
    ]

    with dbm.SessionLocal() as db:
        existentes = {nome: db.query(cls).count() for nome, cls in ordem_tabelas}
        if any(v > 0 for v in existentes.values()):
            if not args.limpar_antes:
                print(f"\nERRO: O banco de destino não está vazio: {existentes}", file=sys.stderr)
                print("Use um banco vazio ou informe --limpar-antes (com cuidado!).", file=sys.stderr)
                return 3
            confirma = input(
                "ATENÇÃO: Isso APAGARÁ todos os dados do banco de destino. Digite RESTAURAR para confirmar: "
            ).strip()
            if confirma != "RESTAURAR":
                print("Operação cancelada.")
                return 1
            for _, cls in reversed(ordem_tabelas):
                db.query(cls).delete(synchronize_session=False)
            db.flush()

        for row in dados.get("clientes", []):
            db.add(
                dbm.Cliente(
                    id=int(row["id"]),
                    nome=row["nome"],
                    cpf_cnpj=row.get("cpf_cnpj"),
                    telefone=row.get("telefone"),
                    email=row.get("email"),
                    cidade=row.get("cidade"),
                    rua=row.get("rua"),
                    ativo=bool(row.get("ativo", True)),
                    excluido_em=_parse_dt(row.get("excluido_em")),
                )
            )
        db.flush()

        for row in dados.get("chaves_pix", []):
            db.add(
                dbm.ChavePix(
                    id=int(row["id"]),
                    apelido=row["apelido"],
                    tipo=row["tipo"],
                    chave=row["chave"],
                    titular=row["titular"],
                    banco=row.get("banco"),
                    padrao=bool(row.get("padrao", False)),
                    ativa=bool(row.get("ativa", True)),
                )
            )
        db.flush()

        for row in dados.get("contratos", []):
            db.add(
                dbm.Contrato(
                    id=int(row["id"]),
                    cliente_id=int(row["cliente_id"]),
                    chave_pix_id=int(row["chave_pix_id"]) if row.get("chave_pix_id") is not None else None,
                    descricao=row.get("descricao"),
                    data_inicio=_parse_date(row["data_inicio"]),
                    valor_inicial=Decimal(str(row["valor_inicial"])),
                    taxa_juros=Decimal(str(row["taxa_juros"])),
                    periodicidade=row["periodicidade"],
                    ativo=bool(row.get("ativo", True)),
                    excluido_em=_parse_dt(row.get("excluido_em")),
                    idempotency_key=row.get("idempotency_key"),
                    criado_em=_parse_dt(row.get("criado_em")),
                )
            )
        db.flush()

        for row in dados.get("pagamentos", []):
            db.add(
                dbm.Pagamento(
                    id=int(row["id"]),
                    contrato_id=int(row["contrato_id"]),
                    data_pagamento=_parse_date(row["data_pagamento"]),
                    valor=Decimal(str(row["valor"])),
                    observacao=row.get("observacao"),
                    ativo=bool(row.get("ativo", True)),
                    excluido_em=_parse_dt(row.get("excluido_em")),
                    idempotency_key=row.get("idempotency_key"),
                    criado_em=_parse_dt(row.get("criado_em")),
                )
            )
        db.flush()

        for row in dados.get("ajustes_saldo", []):
            db.add(
                dbm.AjusteSaldo(
                    id=int(row["id"]),
                    contrato_id=int(row["contrato_id"]),
                    data_ajuste=_parse_date(row["data_ajuste"]),
                    tipo=row["tipo"],
                    valor=Decimal(str(row["valor"])),
                    motivo=row.get("motivo"),
                    ativo=bool(row.get("ativo", True)),
                    excluido_em=_parse_dt(row.get("excluido_em")),
                    idempotency_key=row.get("idempotency_key"),
                    criado_em=_parse_dt(row.get("criado_em")),
                )
            )
        db.flush()

        for row in dados.get("app_meta", []):
            db.add(
                dbm.AppMeta(
                    chave=row["chave"],
                    valor=row.get("valor"),
                    atualizado_em=_parse_dt(row.get("atualizado_em")),
                )
            )

        if not dbm.IS_SQLITE:
            for tabela in ("clientes", "chaves_pix", "contratos", "pagamentos", "ajustes_saldo"):
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{tabela}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {tabela}), 1), "
                        f"(SELECT MAX(id) IS NOT NULL FROM {tabela}))"
                    )
                )

        db.commit()

    # Conferência pós-restauração
    dt_ref_saldos = _parse_date(envelope["data_ref_saldos"])
    with dbm.SessionLocal() as db:
        print("\nConferência pós-restauração:")
        ok_all = True
        for nome, cls in ordem_tabelas:
            qtd_db = db.query(cls).count()
            qtd_bk = len(dados.get(nome, []))
            status = "OK" if qtd_db == qtd_bk else "DIVERGENTE!"
            if qtd_db != qtd_bk:
                ok_all = False
            print(f"  - {nome}: banco={qtd_db} vs backup={qtd_bk} [{status}]")

        soma_db = Decimal("0.00")
        for c in db.query(dbm.Contrato).filter(dbm.Contrato.ativo.is_(True)).all():
            pags = [
                {"data": p.data_pagamento, "valor": arredondar(p.valor), "observacao": p.observacao or ""}
                for p in c.pagamentos if p.ativo
            ]
            ajs = [
                {"data": a.data_ajuste, "tipo": a.tipo, "valor": arredondar(a.valor), "motivo": a.motivo or ""}
                for a in c.ajustes if a.ativo
            ]
            calc = calcular_evolucao_saldo(c.valor_inicial, c.taxa_juros, c.data_inicio, c.periodicidade, pags, dt_ref_saldos, ajs)
            if calc["situacao"] != "quitado":
                soma_db += calc["saldo_devedor"]

        soma_bk = Decimal(str(envelope["soma_saldos_ativos"]))
        status_sld = "OK" if arredondar(soma_db) == arredondar(soma_bk) else "DIVERGENTE!"
        if arredondar(soma_db) != arredondar(soma_bk):
            ok_all = False
        print(f"  - Saldos ativos ({dt_ref_saldos}): banco=R$ {arredondar(soma_db)} vs backup=R$ {soma_bk} [{status_sld}]")

    return 0 if ok_all else 4


if __name__ == "__main__":
    raise SystemExit(main())
