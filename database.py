import os
from sqlalchemy import (
    Column,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker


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

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def is_postgres() -> bool:
    return not IS_SQLITE


class Cliente(Base):
    __tablename__ = "clientes"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String(200), nullable=False, index=True)
    cpf_cnpj = Column(String(40), nullable=True)
    telefone = Column(String(40), nullable=True)
    email = Column(String(160), nullable=True)
    cidade = Column(String(120), nullable=True, index=True)
    rua = Column(String(200), nullable=True)

    contratos = relationship("Contrato", back_populates="cliente")


class Contrato(Base):
    __tablename__ = "contratos"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    descricao = Column(String(255), nullable=True)
    data_inicio = Column(Date, nullable=False)
    valor_inicial = Column(Numeric(14, 2), nullable=False)
    taxa_juros = Column(Numeric(10, 4), nullable=False)
    periodicidade = Column(String(40), nullable=False, default="Mensal")

    cliente = relationship("Cliente", back_populates="contratos")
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

    contrato = relationship("Contrato", back_populates="pagamentos")


class AjusteSaldo(Base):
    __tablename__ = "ajustes_saldo"

    id = Column(Integer, primary_key=True, index=True)
    contrato_id = Column(Integer, ForeignKey("contratos.id"), nullable=False, index=True)
    data_ajuste = Column(Date, nullable=False, index=True)
    tipo = Column(String(30), nullable=False)
    valor = Column(Numeric(14, 2), nullable=False)
    motivo = Column(String(255), nullable=True)

    contrato = relationship("Contrato", back_populates="ajustes")


def _garantir_colunas_novas() -> None:
    insp = inspect(engine)
    if "clientes" not in insp.get_table_names():
        return
    colunas = {c["name"].lower() for c in insp.get_columns("clientes")}
    comandos = []
    if "cidade" not in colunas:
        if IS_SQLITE:
            comandos.append("ALTER TABLE clientes ADD COLUMN cidade VARCHAR(120)")
        else:
            comandos.append("ALTER TABLE clientes ADD COLUMN IF NOT EXISTS cidade VARCHAR(120)")
    if "rua" not in colunas:
        if IS_SQLITE:
            comandos.append("ALTER TABLE clientes ADD COLUMN rua VARCHAR(200)")
        else:
            comandos.append("ALTER TABLE clientes ADD COLUMN IF NOT EXISTS rua VARCHAR(200)")
    if comandos:
        with engine.begin() as conn:
            for sql in comandos:
                conn.execute(text(sql))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _garantir_colunas_novas()