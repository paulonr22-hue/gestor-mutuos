import gzip
import hashlib
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.orm import declarative_base, relationship, selectinload, sessionmaker

from financeiro import arredondar, calcular_evolucao_saldo

APP_VERSION = "v1.0"
MAX_LOGS_RETENCAO = 500
DIAS_LOGS_RETENCAO = 90

TIPOS_CHAVE_PIX = ["CPF", "CNPJ", "TELEFONE", "EMAIL", "ALEATORIA"]
ROTULOS_TIPO_PIX = {
    "CPF": "CPF",
    "CNPJ": "CNPJ",
    "TELEFONE": "Telefone",
    "EMAIL": "E-mail",
    "ALEATORIA": "Chave aleatória",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalizar_chave_pix(tipo: str, chave: str) -> str:
    tipo = (tipo or "").upper().strip()
    chave = (chave or "").strip()

    if tipo in ("CPF", "CNPJ"):
        return re.sub(r"\D", "", chave)

    if tipo == "TELEFONE":
        digitos = re.sub(r"\D", "", chave)
        if digitos.startswith("55") and len(digitos) in (12, 13):
            digitos = digitos[2:]
        return digitos

    if tipo in ("EMAIL", "ALEATORIA"):
        return chave.lower()

    return chave


def _validar_cpf(digitos: str) -> bool:
    if len(digitos) != 11 or not digitos.isdigit() or len(set(digitos)) == 1:
        return False
    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    dv1 = (soma1 * 10 % 11) % 10
    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    dv2 = (soma2 * 10 % 11) % 10
    return dv1 == int(digitos[9]) and dv2 == int(digitos[10])


def _validar_cnpj(digitos: str) -> bool:
    if len(digitos) != 14 or not digitos.isdigit() or len(set(digitos)) == 1:
        return False
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r1 = sum(int(digitos[i]) * pesos1[i] for i in range(12)) % 11
    dv1 = 0 if r1 < 2 else 11 - r1
    r2 = sum(int(digitos[i]) * pesos2[i] for i in range(13)) % 11
    dv2 = 0 if r2 < 2 else 11 - r2
    return dv1 == int(digitos[12]) and dv2 == int(digitos[13])


def validar_chave_pix(tipo: str, chave: str) -> tuple[bool, str]:
    tipo = (tipo or "").upper().strip()
    chave_norm = normalizar_chave_pix(tipo, chave)

    if tipo == "CPF":
        if _validar_cpf(chave_norm):
            return True, ""
        return False, "CPF inválido. Confira os 11 dígitos."

    if tipo == "CNPJ":
        if _validar_cnpj(chave_norm):
            return True, ""
        return False, "CNPJ inválido. Confira os 14 dígitos."

    if tipo == "TELEFONE":
        if (
            len(chave_norm) in (10, 11)
            and chave_norm.isdigit()
            and 11 <= int(chave_norm[:2]) <= 99
        ):
            return True, ""
        return False, "Telefone inválido. Informe DDD + número (ex.: 88999990000)."

    if tipo == "EMAIL":
        if len(chave_norm) <= 77 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", chave_norm):
            return True, ""
        return False, "E-mail inválido (máximo de 77 caracteres)."

    if tipo == "ALEATORIA":
        padrao_uuid = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        if re.fullmatch(padrao_uuid, chave_norm):
            return True, ""
        return False, "Chave aleatória inválida. Esperado formato UUID."

    return False, f"Tipo de chave não suportado: {tipo}."


def _ler_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if url:
        return url

    try:
        import streamlit as st

        if "DATABASE_URL" in st.secrets:
            url_secret = str(st.secrets["DATABASE_URL"]).strip()
            if url_secret:
                return url_secret
    except Exception:
        pass

    return "sqlite:///mutuos.db"


def _normalizar_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]
    return url


DATABASE_URL = _normalizar_url(_ler_database_url())
IS_SQLITE = DATABASE_URL.startswith("sqlite")

_engine_kwargs = {"future": True}
if IS_SQLITE:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    _engine_kwargs["pool_pre_ping"] = True
    _engine_kwargs["pool_recycle"] = 300
    _engine_kwargs["pool_size"] = 3
    _engine_kwargs["max_overflow"] = 5
    _engine_kwargs["connect_args"] = {"connect_timeout": 15}

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def is_postgres() -> bool:
    return not IS_SQLITE


class ChavePix(Base):
    __tablename__ = "chaves_pix"

    id = Column(Integer, primary_key=True, index=True)
    apelido = Column(String(100), nullable=False)
    tipo = Column(String(20), nullable=False)
    chave = Column(String(140), nullable=False)
    titular = Column(String(160), nullable=False)
    banco = Column(String(100), nullable=True)
    padrao = Column(Boolean, nullable=False, default=False)
    ativa = Column(Boolean, nullable=False, default=True)

    contratos = relationship("Contrato", back_populates="chave_pix")


class Cliente(Base):
    __tablename__ = "clientes"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String(200), nullable=False, index=True)
    cpf_cnpj = Column(String(40), nullable=True)
    telefone = Column(String(40), nullable=True)
    email = Column(String(160), nullable=True)
    cidade = Column(String(120), nullable=True, index=True)
    rua = Column(String(200), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True, index=True)
    excluido_em = Column(DateTime(timezone=True), nullable=True)

    contratos = relationship("Contrato", back_populates="cliente")


class Contrato(Base):
    __tablename__ = "contratos"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    chave_pix_id = Column(
        Integer,
        ForeignKey("chaves_pix.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    descricao = Column(String(255), nullable=True)
    data_inicio = Column(Date, nullable=False)
    valor_inicial = Column(Numeric(14, 2), nullable=False)
    taxa_juros = Column(Numeric(10, 4), nullable=False)
    periodicidade = Column(String(40), nullable=False, default="Mensal")
    ativo = Column(Boolean, nullable=False, default=True, index=True)
    excluido_em = Column(DateTime(timezone=True), nullable=True)
    idempotency_key = Column(String(80), unique=True, nullable=True, index=True)
    criado_em = Column(DateTime(timezone=True), nullable=True, default=utcnow)

    cliente = relationship("Cliente", back_populates="contratos")
    chave_pix = relationship("ChavePix", back_populates="contratos")
    pagamentos = relationship(
        "Pagamento",
        back_populates="contrato",
        cascade="all, delete-orphan",
    )
    ajustes = relationship(
        "AjusteSaldo",
        back_populates="contrato",
        cascade="all, delete-orphan",
    )


class Pagamento(Base):
    __tablename__ = "pagamentos"

    id = Column(Integer, primary_key=True, index=True)
    contrato_id = Column(Integer, ForeignKey("contratos.id"), nullable=False, index=True)
    data_pagamento = Column(Date, nullable=False, index=True)
    valor = Column(Numeric(14, 2), nullable=False)
    observacao = Column(String(255), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True, index=True)
    excluido_em = Column(DateTime(timezone=True), nullable=True)
    idempotency_key = Column(String(80), unique=True, nullable=True, index=True)
    criado_em = Column(DateTime(timezone=True), nullable=True, default=utcnow)

    contrato = relationship("Contrato", back_populates="pagamentos")


class AjusteSaldo(Base):
    __tablename__ = "ajustes_saldo"

    id = Column(Integer, primary_key=True, index=True)
    contrato_id = Column(Integer, ForeignKey("contratos.id"), nullable=False, index=True)
    data_ajuste = Column(Date, nullable=False, index=True)
    tipo = Column(String(30), nullable=False)
    valor = Column(Numeric(14, 2), nullable=False)
    motivo = Column(String(255), nullable=True)
    ativo = Column(Boolean, nullable=False, default=True, index=True)
    excluido_em = Column(DateTime(timezone=True), nullable=True)
    idempotency_key = Column(String(80), unique=True, nullable=True, index=True)
    criado_em = Column(DateTime(timezone=True), nullable=True, default=utcnow)

    contrato = relationship("Contrato", back_populates="ajustes")


class AppLog(Base):
    __tablename__ = "app_logs"

    id = Column(Integer, primary_key=True, index=True)
    criado_em = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    nivel = Column(String(20), nullable=False, default="INFO")
    acao = Column(String(80), nullable=False, index=True)
    contrato_id = Column(Integer, nullable=True, index=True)
    detalhe = Column(String(500), nullable=True)


class AppMeta(Base):
    __tablename__ = "app_meta"

    chave = Column(String(80), primary_key=True)
    valor = Column(String(500), nullable=True)
    atualizado_em = Column(DateTime(timezone=True), nullable=True, default=utcnow)


def executar_com_retry(fn, tentativas: int = 3, espera_base: float = 1.5):
    """Repete operações transitórias (ex.: Neon acordando da hibernação)."""
    ultimo_erro = None
    for i in range(tentativas):
        try:
            return fn()
        except (OperationalError, InterfaceError) as exc:
            ultimo_erro = exc
            if i == tentativas - 1:
                raise
            time.sleep(espera_base * (i + 1))
        except DBAPIError as exc:
            if not getattr(exc, "connection_invalidated", False) or i == tentativas - 1:
                raise
            ultimo_erro = exc
            time.sleep(espera_base * (i + 1))
    raise ultimo_erro  # pragma: no cover


def _garantir_colunas_novas() -> None:
    insp = inspect(engine)
    tabelas = set(insp.get_table_names())
    comandos: list[str] = []

    bool_true = "1" if IS_SQLITE else "TRUE"
    ts_type = "TIMESTAMP" if IS_SQLITE else "TIMESTAMPTZ"

    def add_col(tabela: str, col_name: str, ddl_tipo: str, existing: set[str]) -> None:
        if col_name not in existing:
            if IS_SQLITE:
                comandos.append(f"ALTER TABLE {tabela} ADD COLUMN {col_name} {ddl_tipo}")
            else:
                comandos.append(
                    f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS {col_name} {ddl_tipo}"
                )

    if "clientes" in tabelas:
        cols = {c["name"].lower() for c in insp.get_columns("clientes")}
        add_col("clientes", "cidade", "VARCHAR(120)", cols)
        add_col("clientes", "rua", "VARCHAR(200)", cols)
        add_col("clientes", "ativo", f"BOOLEAN NOT NULL DEFAULT {bool_true}", cols)
        add_col("clientes", "excluido_em", ts_type, cols)
        comandos.append("CREATE INDEX IF NOT EXISTS ix_clientes_ativo ON clientes (ativo)")

    if "contratos" in tabelas:
        cols = {c["name"].lower() for c in insp.get_columns("contratos")}
        if "chave_pix_id" not in cols:
            comandos.append(
                "ALTER TABLE contratos ADD COLUMN chave_pix_id INTEGER"
                if IS_SQLITE
                else (
                    "ALTER TABLE contratos ADD COLUMN IF NOT EXISTS "
                    "chave_pix_id INTEGER REFERENCES chaves_pix(id) ON DELETE SET NULL"
                )
            )
        add_col("contratos", "ativo", f"BOOLEAN NOT NULL DEFAULT {bool_true}", cols)
        add_col("contratos", "excluido_em", ts_type, cols)
        add_col("contratos", "idempotency_key", "VARCHAR(80)", cols)
        add_col("contratos", "criado_em", ts_type, cols)
        comandos.append(
            "CREATE INDEX IF NOT EXISTS ix_contratos_chave_pix_id ON contratos (chave_pix_id)"
        )
        comandos.append("CREATE INDEX IF NOT EXISTS ix_contratos_ativo ON contratos (ativo)")
        comandos.append(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_contratos_idempotency_key "
            "ON contratos (idempotency_key)"
        )

    for tabela in ("pagamentos", "ajustes_saldo"):
        if tabela in tabelas:
            cols = {c["name"].lower() for c in insp.get_columns(tabela)}
            add_col(tabela, "ativo", f"BOOLEAN NOT NULL DEFAULT {bool_true}", cols)
            add_col(tabela, "excluido_em", ts_type, cols)
            add_col(tabela, "idempotency_key", "VARCHAR(80)", cols)
            add_col(tabela, "criado_em", ts_type, cols)
            comandos.append(f"CREATE INDEX IF NOT EXISTS ix_{tabela}_ativo ON {tabela} (ativo)")
            comandos.append(
                f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{tabela}_idempotency_key "
                f"ON {tabela} (idempotency_key)"
            )

    if comandos:
        with engine.begin() as conn:
            for sql in comandos:
                conn.execute(text(sql))


def init_db() -> None:
    def _exec():
        Base.metadata.create_all(bind=engine)
        _garantir_colunas_novas()

    executar_com_retry(_exec, tentativas=3, espera_base=1.5)


def testar_conexao() -> tuple[bool, float, str]:
    inicio = time.perf_counter()
    try:
        def _ping():
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))

        executar_com_retry(_ping, tentativas=2, espera_base=1.0)
        ms = (time.perf_counter() - inicio) * 1000.0
        return True, ms, "OK"
    except Exception as exc:
        ms = (time.perf_counter() - inicio) * 1000.0
        return False, ms, str(exc)[:200]


def limpar_logs_antigos(
    max_registros: int = MAX_LOGS_RETENCAO,
    dias_retencao: int = DIAS_LOGS_RETENCAO,
    db=None,
) -> int:
    """Mantém app_logs enxuta (últimos N registros e últimos D dias)."""
    propria = db is None
    sess = SessionLocal() if propria else db
    removidos = 0
    try:
        limite_dt = utcnow() - timedelta(days=dias_retencao)
        q_antigos = sess.query(AppLog).filter(AppLog.criado_em < limite_dt)
        removidos += q_antigos.delete(synchronize_session=False)

        ids_excesso = (
            sess.query(AppLog.id)
            .order_by(AppLog.id.desc())
            .offset(max_registros)
            .all()
        )
        if ids_excesso:
            ids = [r[0] for r in ids_excesso]
            removidos += (
                sess.query(AppLog)
                .filter(AppLog.id.in_(ids))
                .delete(synchronize_session=False)
            )
        if propria:
            sess.commit()
    except Exception:
        if propria:
            sess.rollback()
    finally:
        if propria:
            sess.close()
    return removidos


def registrar_log(
    nivel: str,
    acao: str,
    detalhe: str = "",
    contrato_id: int | None = None,
    db=None,
    podar: bool = False,
) -> None:
    """Registra evento operacional sem nunca derrubar a operação principal."""
    propria = db is None
    sess = SessionLocal() if propria else db
    try:
        sess.add(
            AppLog(
                criado_em=utcnow(),
                nivel=(nivel or "INFO").upper()[:20],
                acao=(acao or "evento")[:80],
                contrato_id=contrato_id,
                detalhe=(detalhe or "")[:500] or None,
            )
        )
        if propria:
            sess.commit()
        if podar and propria:
            limpar_logs_antigos()
    except Exception:
        if propria:
            sess.rollback()
    finally:
        if propria:
            sess.close()


def set_meta(chave: str, valor: str) -> None:
    def _exec():
        with SessionLocal() as db:
            obj = db.query(AppMeta).filter(AppMeta.chave == chave).first()
            agora = utcnow()
            if obj:
                obj.valor = str(valor)[:500]
                obj.atualizado_em = agora
            else:
                db.add(AppMeta(chave=chave[:80], valor=str(valor)[:500], atualizado_em=agora))
            db.commit()

    executar_com_retry(_exec, tentativas=3, espera_base=1.0)


def get_meta(chave: str, default: str | None = None) -> str | None:
    def _exec():
        with SessionLocal() as db:
            obj = db.query(AppMeta).filter(AppMeta.chave == chave).first()
            return obj.valor if obj else default

    return executar_com_retry(_exec, tentativas=2, espera_base=1.0)


def _dt_iso(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc).isoformat()
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


def _dec_str(val) -> str:
    return str(arredondar(val))


def _dec4_str(val) -> str:
    return str(Decimal(str(val or 0)).quantize(Decimal("0.0001")))


def gerar_backup_json_gz_bytes(versao_app: str = APP_VERSION) -> tuple[bytes, dict]:
    """Gera backup técnico completo (.json.gz) dentro de transação consistente.

    - Inclui TODOS os registros (inclusive exclusões lógicas com ativo=false).
    - Decimal gravado como string exata (zero float).
    - Cabeçalho com contagens, somatório dos saldos ativos e SHA-256 canônico.
    """
    try:
        from zoneinfo import ZoneInfo

        agora_fort = datetime.now(ZoneInfo("America/Fortaleza"))
    except Exception:
        agora_fort = datetime.now(timezone(timedelta(hours=-3)))
    agora_utc = agora_fort.astimezone(timezone.utc)
    hoje_ref = agora_fort.date()

    def _ler_snapshot():
        with SessionLocal() as db:
            if not IS_SQLITE:
                db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            clientes_orm = db.query(Cliente).order_by(Cliente.id.asc()).all()
            chaves_orm = db.query(ChavePix).order_by(ChavePix.id.asc()).all()
            contratos_orm = (
                db.query(Contrato)
                .options(selectinload(Contrato.pagamentos), selectinload(Contrato.ajustes))
                .order_by(Contrato.id.asc())
                .all()
            )
            pagamentos_orm = db.query(Pagamento).order_by(Pagamento.id.asc()).all()
            ajustes_orm = db.query(AjusteSaldo).order_by(AjusteSaldo.id.asc()).all()
            meta_orm = db.query(AppMeta).order_by(AppMeta.chave.asc()).all()

            dados = {
                "clientes": [
                    {
                        "id": x.id,
                        "nome": x.nome,
                        "cpf_cnpj": x.cpf_cnpj,
                        "telefone": x.telefone,
                        "email": x.email,
                        "cidade": x.cidade,
                        "rua": x.rua,
                        "ativo": bool(x.ativo),
                        "excluido_em": _dt_iso(x.excluido_em),
                    }
                    for x in clientes_orm
                ],
                "chaves_pix": [
                    {
                        "id": x.id,
                        "apelido": x.apelido,
                        "tipo": x.tipo,
                        "chave": x.chave,
                        "titular": x.titular,
                        "banco": x.banco,
                        "padrao": bool(x.padrao),
                        "ativa": bool(x.ativa),
                    }
                    for x in chaves_orm
                ],
                "contratos": [
                    {
                        "id": x.id,
                        "cliente_id": x.cliente_id,
                        "chave_pix_id": x.chave_pix_id,
                        "descricao": x.descricao,
                        "data_inicio": _dt_iso(x.data_inicio),
                        "valor_inicial": _dec_str(x.valor_inicial),
                        "taxa_juros": _dec4_str(x.taxa_juros),
                        "periodicidade": x.periodicidade,
                        "ativo": bool(x.ativo),
                        "excluido_em": _dt_iso(x.excluido_em),
                        "idempotency_key": x.idempotency_key,
                        "criado_em": _dt_iso(x.criado_em),
                    }
                    for x in contratos_orm
                ],
                "pagamentos": [
                    {
                        "id": x.id,
                        "contrato_id": x.contrato_id,
                        "data_pagamento": _dt_iso(x.data_pagamento),
                        "valor": _dec_str(x.valor),
                        "observacao": x.observacao,
                        "ativo": bool(x.ativo),
                        "excluido_em": _dt_iso(x.excluido_em),
                        "idempotency_key": x.idempotency_key,
                        "criado_em": _dt_iso(x.criado_em),
                    }
                    for x in pagamentos_orm
                ],
                "ajustes_saldo": [
                    {
                        "id": x.id,
                        "contrato_id": x.contrato_id,
                        "data_ajuste": _dt_iso(x.data_ajuste),
                        "tipo": x.tipo,
                        "valor": _dec_str(x.valor),
                        "motivo": x.motivo,
                        "ativo": bool(x.ativo),
                        "excluido_em": _dt_iso(x.excluido_em),
                        "idempotency_key": x.idempotency_key,
                        "criado_em": _dt_iso(x.criado_em),
                    }
                    for x in ajustes_orm
                ],
                "app_meta": [
                    {
                        "chave": x.chave,
                        "valor": x.valor,
                        "atualizado_em": _dt_iso(x.atualizado_em),
                    }
                    for x in meta_orm
                ],
            }

            soma_saldos = Decimal("0.00")
            soma_capital = Decimal("0.00")
            soma_pagamentos = Decimal("0.00")
            for c in contratos_orm:
                if not c.ativo:
                    continue
                soma_capital += arredondar(c.valor_inicial)
                pags_at = [
                    {"id": p.id, "data": p.data_pagamento, "valor": arredondar(p.valor), "observacao": p.observacao or ""}
                    for p in c.pagamentos
                    if p.ativo
                ]
                ajs_at = [
                    {"id": a.id, "data": a.data_ajuste, "tipo": a.tipo, "valor": arredondar(a.valor), "motivo": a.motivo or ""}
                    for a in c.ajustes
                    if a.ativo
                ]
                soma_pagamentos += sum((p["valor"] for p in pags_at), Decimal("0.00"))
                calc = calcular_evolucao_saldo(
                    valor_inicial=c.valor_inicial,
                    taxa_percentual=c.taxa_juros,
                    data_inicio=c.data_inicio,
                    periodicidade=c.periodicidade,
                    pagamentos=pags_at,
                    data_referencia=hoje_ref,
                    ajustes=ajs_at,
                )
                if calc["situacao"] != "quitado":
                    soma_saldos += calc["saldo_devedor"]

            contagens = {k: len(v) for k, v in dados.items()}
            return dados, contagens, soma_saldos, soma_capital, soma_pagamentos

    dados, contagens, soma_saldos, soma_capital, soma_pagamentos = executar_com_retry(_ler_snapshot)
    dados_canon = json.dumps(dados, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    sha256_hash = hashlib.sha256(dados_canon.encode("utf-8")).hexdigest()

    envelope = {
        "versao_app": versao_app,
        "formato_backup": 1,
        "gerado_em": agora_fort.isoformat(),
        "gerado_em_utc": agora_utc.isoformat(),
        "data_ref_saldos": hoje_ref.isoformat(),
        "contagens": contagens,
        "soma_saldos_ativos": str(arredondar(soma_saldos)),
        "soma_capital_contratos_ativos": str(arredondar(soma_capital)),
        "soma_pagamentos_ativos": str(arredondar(soma_pagamentos)),
        "sha256": sha256_hash,
        "dados": dados,
    }
    raw_bytes = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=9)
    resumo = {
        "arquivo": f"backup_geral_{agora_fort.strftime('%Y-%m-%d_%Hh%M')}.json.gz",
        "gerado_em_fort": agora_fort,
        "tamanho_bytes": len(gz_bytes),
        "contagens": contagens,
        "soma_saldos_ativos": str(arredondar(soma_saldos)),
        "sha256": sha256_hash,
    }
    return gz_bytes, resumo
