import os
from sqlalchemy import (
    Column,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker


def _obter_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        try:
            import streamlit as st
            url = st.secrets.get("DATABASE_URL")
        except Exception:
            url = None
    if not url:
        return "sqlite:///mutuos.db"
    url = str(url).strip()
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url


DATABASE_URL = _obter_database_url()
_is_sqlite = DATABASE_URL.startswith("sqlite")

# pool_pre_ping + pool_recycle evitam erro de conexão ao acordar o banco no Neon
_engine_kwargs = (
    {"connect_args": {"check_same_thread": False}}
    if _is_sqlite
    else {"pool_pre_ping": True, "pool_recycle": 240}
)

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class Cliente(Base):
    __tablename__ = "clientes"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String(200), nullable=False, index=True)
    cpf_cnpj = Column(String(30), unique=True, nullable=True, index=True)
    telefone = Column(String(40), nullable=True)
    email = Column(String(200), nullable=True)
    observacoes = Column(Text, nullable=True)

    contratos = relationship(
        "Contrato",
        back_populates="cliente",
        cascade="all, delete-orphan",
    )


class Contrato(Base):
    __tablename__ = "contratos"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    descricao = Column(String(200), nullable=True)
    data_inicio = Column(Date, nullable=False)
    valor_inicial = Column(Numeric(14, 2), nullable=False)
    taxa_juros = Column(Numeric(8, 4), nullable=False)
    periodicidade = Column(String(20), nullable=False, default="MENSAL")
    observacoes = Column(Text, nullable=True)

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
    data_pagamento = Column(Date, nullable=False)
    valor = Column(Numeric(14, 2), nullable=False)
    observacao = Column(Text, nullable=True)

    contrato = relationship("Contrato", back_populates="pagamentos")


class AjusteSaldo(Base):
    __tablename__ = "ajustes_saldo"

    id = Column(Integer, primary_key=True, index=True)
    contrato_id = Column(Integer, ForeignKey("contratos.id"), nullable=False, index=True)
    data_ajuste = Column(Date, nullable=False)
    tipo = Column(String(20), nullable=False)
    valor = Column(Numeric(14, 2), nullable=False)
    motivo = Column(Text, nullable=True)

    contrato = relationship("Contrato", back_populates="ajustes")


def init_db():
    Base.metadata.create_all(bind=engine)