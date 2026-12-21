import os
import re
from sqlalchemy import (
    Boolean,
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

TIPOS_CHAVE_PIX = ["CPF", "CNPJ", "TELEFONE", "EMAIL", "ALEATORIA"]
ROTULOS_TIPO_PIX = {
    "CPF": "CPF",
    "CNPJ": "CNPJ",
    "TELEFONE": "Telefone",
    "EMAIL": "E-mail",
    "ALEATORIA": "Chave aleatória",
}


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
    tabelas = set(insp.get_table_names())
    comandos = []

    if "clientes" in tabelas:
        colunas_cli = {c["name"].lower() for c in insp.get_columns("clientes")}
        if "cidade" not in colunas_cli:
            comandos.append(
                "ALTER TABLE clientes ADD COLUMN cidade VARCHAR(120)"
                if IS_SQLITE
                else "ALTER TABLE clientes ADD COLUMN IF NOT EXISTS cidade VARCHAR(120)"
            )
        if "rua" not in colunas_cli:
            comandos.append(
                "ALTER TABLE clientes ADD COLUMN rua VARCHAR(200)"
                if IS_SQLITE
                else "ALTER TABLE clientes ADD COLUMN IF NOT EXISTS rua VARCHAR(200)"
            )

    if "contratos" in tabelas:
        colunas_con = {c["name"].lower() for c in insp.get_columns("contratos")}
        if "chave_pix_id" not in colunas_con:
            comandos.append(
                "ALTER TABLE contratos ADD COLUMN chave_pix_id INTEGER"
                if IS_SQLITE
                else (
                    "ALTER TABLE contratos ADD COLUMN IF NOT EXISTS "
                    "chave_pix_id INTEGER REFERENCES chaves_pix(id) ON DELETE SET NULL"
                )
            )
        comandos.append(
            "CREATE INDEX IF NOT EXISTS ix_contratos_chave_pix_id ON contratos (chave_pix_id)"
        )

    if comandos:
        with engine.begin() as conn:
            for sql in comandos:
                conn.execute(text(sql))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _garantir_colunas_novas()
