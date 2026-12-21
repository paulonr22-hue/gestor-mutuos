import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import threading
import traceback
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote

from sqlalchemy.orm import joinedload, selectinload
from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from database import (
    AjusteSaldo,
    ChavePix,
    Cliente,
    Contrato,
    Pagamento,
    ROTULOS_TIPO_PIX,
    SessionLocal,
    TIPOS_CHAVE_PIX,
    init_db,
    normalizar_chave_pix,
    validar_chave_pix,
)
from financeiro import (
    PERIODICIDADES,
    arredondar,
    avancar_data,
    calcular_evolucao_saldo,
    parse_valor_brl,
)

# ------------------------------------------------------------------------------
# Configuração por variáveis de ambiente
# ------------------------------------------------------------------------------
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USER_ID = int(os.getenv("ALLOWED_USER_ID", "0").strip() or "0")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
PORT = int(os.getenv("PORT", "0").strip() or "0")
WEBHOOK_URL_RAW = (os.getenv("WEBHOOK_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")).strip()
WEBHOOK_SECRET_RAW = os.getenv("WEBHOOK_SECRET", "").strip()

POR_PAGINA = 6
MAX_WA_URL = 2000

TECLADO_FIXO = ReplyKeyboardMarkup(
    [
        [KeyboardButton("📌 Menu"), KeyboardButton("📋 Cobranças"), KeyboardButton("💰 Resumo")],
        [KeyboardButton("🔎 Buscar"), KeyboardButton("🗺️ Rota"), KeyboardButton("💵 Recebidos")],
        [KeyboardButton("➕ Novo Contrato"), KeyboardButton("👤 Novo Cliente"), KeyboardButton("📦 Backup")],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


# ------------------------------------------------------------------------------
# Utilitários de data, formatação, busca e segurança
# ------------------------------------------------------------------------------
def hoje_brasil() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Fortaleza")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


def norm_busca(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).strip().lower()


def somente_digitos(texto: str) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def fmt_taxa(valor) -> str:
    return f"{float(valor or 0):.2f}".replace(".", ",") + "%"


def fmt_endereco(cidade: str, rua: str) -> str:
    partes = [p.strip() for p in (rua, cidade) if p and p.strip()]
    return " — ".join(partes) if partes else "Sem endereço"


def primeiro_nome(nome: str) -> str:
    partes = (nome or "cliente").strip().split()
    return partes[0] if partes else "cliente"


def esc(texto: str) -> str:
    return html.escape(str(texto or ""))


def truncar(texto: str, limite: int = 58) -> str:
    t = str(texto or "").strip()
    return t if len(t) <= limite else t[: limite - 1] + "…"


def autorizado(update: Update) -> bool:
    user = update.effective_user
    if not user or not ALLOWED_USER_ID:
        return False
    return user.id == ALLOWED_USER_ID


def match_texto(termo_raw: str, campos: list[str]) -> bool:
    if not termo_raw:
        return True
    termo = norm_busca(termo_raw)
    termo_dig = somente_digitos(termo_raw)
    alvo = " ".join(norm_busca(c) for c in campos if c)
    if termo in alvo:
        return True
    if termo_dig and len(termo_dig) >= 3:
        alvo_dig = " ".join(somente_digitos(c) for c in campos if c)
        if termo_dig in alvo_dig:
            return True
    return False


def badge_situacao(calc: dict) -> str:
    sit = calc["situacao"]
    if sit == "quitado":
        return "⚪ Quitado"
    if sit == "vencido":
        return f"🔴 Vencido ({calc['dias_atraso']}d)"
    if sit == "hoje":
        return "🟠 Hoje"
    if sit == "futuro":
        return "🔵 Futuro"
    return "🟢 Em dia"


def icone_situacao(calc: dict) -> str:
    sit = calc["situacao"]
    if sit == "quitado":
        return "⚪"
    if sit == "vencido":
        return "🔴"
    if sit == "hoje":
        return "🟠"
    if sit == "futuro":
        return "🔵"
    return "🟢"


def limpar_telefone_br(telefone: str) -> str:
    dig = somente_digitos(telefone)
    if not dig:
        return ""
    if len(dig) in (10, 11):
        dig = "55" + dig
    return dig


def gerar_link_whatsapp(telefone: str, mensagem: str) -> str:
    tel = limpar_telefone_br(telefone)
    texto_url = quote(mensagem, safe="")
    return f"https://wa.me/{tel}?text={texto_url}" if tel else f"https://wa.me/?text={texto_url}"


def botao_whatsapp(telefone: str, mensagem: str, rotulo: str = "📲 Enviar no WhatsApp") -> InlineKeyboardButton | None:
    link = gerar_link_whatsapp(telefone, mensagem)
    if len(link) > MAX_WA_URL:
        return None
    if not limpar_telefone_br(telefone):
        rotulo = "📲 Escolher contato no WhatsApp"
    return InlineKeyboardButton(rotulo, url=link)


def parse_data_br(texto: str, hoje: date) -> date | None:
    t = norm_busca(texto)
    if t == "hoje":
        return hoje
    if t == "ontem":
        return hoje - timedelta(days=1)
    if t == "anteontem":
        return hoje - timedelta(days=2)
    if t == "amanha":
        return hoje + timedelta(days=1)

    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?", t)
    if m:
        d, mo, y_s = int(m.group(1)), int(m.group(2)), m.group(3)
        y = hoje.year if y_s is None else int(y_s)
        if y < 100:
            y += 2000
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def parse_valor_positivo(texto: str) -> Decimal | None:
    try:
        v = parse_valor_brl(texto)
        return v if v > 0 else None
    except (ValueError, InvalidOperation, Exception):
        return None


def parse_taxa(texto: str) -> Decimal | None:
    limpo = str(texto or "").strip().replace("%", "").replace(" ", "").replace(",", ".")
    if not limpo:
        return None
    try:
        v = Decimal(limpo).quantize(Decimal("0.0001"))
        if v < 0 or v > Decimal("500"):
            return None
        return v
    except (InvalidOperation, ValueError):
        return None


def parse_valor_data_obs(texto: str, hoje: date, obs_padrao: str) -> tuple[Decimal, date, str] | None:
    tokens = [tk for tk in str(texto or "").strip().split() if tk.upper() != "R$"]
    if not tokens:
        return None
    valor = parse_valor_positivo(tokens[0])
    if valor is None:
        return None
    rest = tokens[1:]
    dt = hoje
    if rest:
        dt_cand = parse_data_br(rest[0], hoje)
        if dt_cand is not None:
            dt = dt_cand
            rest = rest[1:]
    obs = " ".join(rest).strip() or obs_padrao
    return valor, dt, obs


# ------------------------------------------------------------------------------
# Mensagens para WhatsApp (sem "mútuo" e sem número do contrato)
# ------------------------------------------------------------------------------
def gerar_msg_novo_contrato(
    nome_cliente: str,
    valor_inicial,
    taxa_percentual,
    periodicidade: str,
    data_inicio: date,
    primeiro_vencimento: date,
    juro_primeiro_periodo,
    descricao: str = "",
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    linha_ref = f"• Referência: {descricao.strip()}\n" if descricao and descricao.strip() else ""
    return (
        f"Olá, {p_nome}! Tudo bem? ✅\n\n"
        f"Seu contrato deu certo e já está registrado! Seguem as informações:\n\n"
        f"{linha_ref}"
        f"• Valor liberado: {fmt_brl(valor_inicial)}\n"
        f"• Data de início: {data_inicio.strftime('%d/%m/%Y')}\n"
        f"• Taxa de juros: {fmt_taxa(taxa_percentual)} ({periodicidade})\n"
        f"• 1º vencimento: {primeiro_vencimento.strftime('%d/%m/%Y')}\n"
        f"• Juro previsto no 1º período: {fmt_brl(juro_primeiro_periodo)}\n\n"
        f"Qualquer dúvida, estou à disposição!"
    )


def _formatar_bloco_pix(chave_pix: dict | None) -> str:
    if not chave_pix:
        return ""
    rotulo = ROTULOS_TIPO_PIX.get(chave_pix["tipo"], chave_pix["tipo"])
    linhas = [
        "Dados para pagamento via Pix:",
        f"• Chave ({rotulo}): {chave_pix['chave']}",
        f"• Favorecido: {chave_pix['titular']}",
    ]
    if chave_pix.get("banco"):
        linhas.append(f"• Banco: {chave_pix['banco']}")
    return "\n".join(linhas)


def _resolver_chave_pix_contrato(contrato: dict | None, chaves_ativas: list[dict]) -> dict | None:
    if not chaves_ativas:
        return None
    if contrato:
        cid_pix = contrato.get("chave_pix_id")
        if cid_pix:
            for k in chaves_ativas:
                if k["id"] == cid_pix:
                    return k
    for k in chaves_ativas:
        if k["padrao"]:
            return k
    return chaves_ativas[0]


def _resolver_selecao_pix(
    pix_arg: str,
    contrato: dict | None,
    chaves_ativas: list[dict],
) -> tuple[dict | None, str]:
    arg = str(pix_arg or "d").strip()
    if not chaves_ativas or arg == "0":
        return None, "0"
    if arg.isdigit():
        kid = int(arg)
        for k in chaves_ativas:
            if k["id"] == kid:
                return k, str(k["id"])
    chave_def = _resolver_chave_pix_contrato(contrato, chaves_ativas)
    return (chave_def, str(chave_def["id"])) if chave_def else (None, "0")


def _rotulo_pix_status(chave_sel: dict | None, chaves_ativas: list[dict]) -> str:
    if chave_sel:
        rot_tp = ROTULOS_TIPO_PIX.get(chave_sel["tipo"], chave_sel["tipo"])
        return f"{esc(chave_sel['apelido'])} ({esc(rot_tp)})"
    if chaves_ativas:
        return "Sem chave Pix"
    return "Nenhuma chave Pix ativa"


def gerar_msg_cobranca(
    nome_cliente: str,
    situacao: str,
    data_cobranca: date,
    valor_cobranca,
    saldo_devedor,
    modelo: str = "pad",
    dias_atraso: int = 0,
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    dt_txt = data_cobranca.strftime("%d/%m/%Y")
    juro_txt = fmt_brl(valor_cobranca)
    saldo_txt = fmt_brl(saldo_devedor)
    bloco_pix = _formatar_bloco_pix(chave_pix)

    if modelo == "pre":
        msg = (
            f"Olá, {p_nome}! Tudo bem?\n"
            f"Só passando com antecedência para lembrar que no dia {dt_txt} vence o juro "
            f"no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
        if bloco_pix:
            return f"{msg}\n\n{bloco_pix}\n\nQualquer dúvida, me avise!"
        return f"{msg}\nQualquer dúvida, me avise!"

    if modelo == "atr":
        atraso_txt = f" ({dias_atraso} dia(s) de atraso)" if dias_atraso > 0 else ""
        msg = (
            f"Olá, {p_nome}. Tudo bem?\n"
            f"Consta em aberto o valor de {juro_txt} referente ao vencimento de {dt_txt}{atraso_txt} "
            f"(saldo atualizado: {saldo_txt})."
        )
        if bloco_pix:
            return (
                f"{msg}\n\n{bloco_pix}\n\n"
                f"Consegue me confirmar uma data para acerto ou conversarmos sobre a melhor forma de resolver?"
            )
        return (
            f"{msg}\n"
            f"Consegue me confirmar uma data para acerto ou conversarmos sobre a melhor forma de resolver?"
        )

    if situacao == "vencido":
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o juro com vencimento "
            f"em {dt_txt} está em aberto, no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
    elif situacao == "hoje":
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que hoje ({dt_txt}) "
            f"vence o juro no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )
    else:
        msg = (
            f"Olá, {p_nome}! Tudo bem? Passando para lembrar que o próximo juro vence "
            f"em {dt_txt}, no valor de {juro_txt} (saldo atualizado: {saldo_txt})."
        )

    if bloco_pix:
        return f"{msg}\n\n{bloco_pix}\n\nQualquer dúvida, estou à disposição!"
    return f"{msg} Qualquer dúvida, estou à disposição!"


def gerar_msg_comprovante(
    nome_cliente: str,
    valor_pago,
    data_pagamento: date,
    saldo_atualizado,
    proximo_vencimento: date,
    juro_proximo,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    dt_txt = data_pagamento.strftime("%d/%m/%Y")
    if float(saldo_atualizado) <= 0.005:
        return (
            f"Olá, {p_nome}! Tudo bem? ✅\n\n"
            f"Confirmando o recebimento de {fmt_brl(valor_pago)} em {dt_txt}. "
            f"Seu contrato está totalmente quitado. Muito obrigado!"
        )
    return (
        f"Olá, {p_nome}! Tudo bem? ✅\n\n"
        f"Confirmando o recebimento de {fmt_brl(valor_pago)} em {dt_txt}.\n"
        f"• Saldo atualizado: {fmt_brl(saldo_atualizado)}\n"
        f"• Próximo vencimento: {proximo_vencimento.strftime('%d/%m/%Y')} ({fmt_brl(juro_proximo)})\n\n"
        f"Qualquer dúvida, estou à disposição!"
    )


def gerar_msg_extrato(
    nome_cliente: str,
    data_ref: date,
    contrato: dict,
    calc: dict,
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    ref_linha = f"• Referência: {contrato['descricao']}\n" if contrato["descricao"] else ""
    linhas = (
        f"Olá, {p_nome}! Tudo bem?\n"
        f"Segue o resumo atualizado do seu contrato em {data_ref.strftime('%d/%m/%Y')}:\n\n"
        f"{ref_linha}"
        f"• Valor inicial: {fmt_brl(contrato['valor_inicial'])}\n"
        f"• Data de início: {contrato['data_inicio'].strftime('%d/%m/%Y')}\n"
        f"• Taxa: {fmt_taxa(contrato['taxa_juros'])} ({contrato['periodicidade']})\n"
        f"• Total pago até hoje: {fmt_brl(calc['total_pago'])}\n"
        f"• Saldo atualizado: {fmt_brl(calc['saldo_devedor'])}\n"
    )
    if calc["situacao"] == "quitado":
        linhas += "• Situação: Quitado ✅\n"
    else:
        linhas += (
            f"• Próximo vencimento: {calc['data_cobranca'].strftime('%d/%m/%Y')} "
            f"({fmt_brl(calc['valor_cobranca'])})\n"
        )
    if calc["extrato"]:
        linhas += "\nÚltimas movimentações:\n"
        for e in calc["extrato"][-5:]:
            linhas += f"  - {e['data'].strftime('%d/%m/%Y')} | {e['evento']}: {fmt_brl(e['valor'])}\n"
    bloco_pix = _formatar_bloco_pix(chave_pix) if calc["situacao"] != "quitado" else ""
    if bloco_pix:
        linhas += f"\n{bloco_pix}\n"
    return linhas + "\nQualquer dúvida, estou à disposição!"


def gerar_msg_consolidada(
    nome_cliente: str,
    data_ref: date,
    contratos_abertos: list[dict],
    chave_pix: dict | None = None,
) -> str:
    p_nome = primeiro_nome(nome_cliente)
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in contratos_abertos), Decimal("0.00"))
    cobranca_total = sum((c["calc"]["valor_cobranca"] for c in contratos_abertos), Decimal("0.00"))
    linhas = (
        f"Olá, {p_nome}! Tudo bem?\n"
        f"Segue a posição atualizada dos seus contratos em {data_ref.strftime('%d/%m/%Y')}:\n\n"
    )
    for c in contratos_abertos:
        calc = c["calc"]
        rotulo = c["descricao"] if c["descricao"] else f"Início em {c['data_inicio'].strftime('%d/%m/%Y')}"
        status = "Vencido" if calc["situacao"] == "vencido" else ("Vence hoje" if calc["situacao"] == "hoje" else "Em aberto")
        linhas += (
            f"• {rotulo} ({status})\n"
            f"  Vencimento: {calc['data_cobranca'].strftime('%d/%m/%Y')} — Juro: {fmt_brl(calc['valor_cobranca'])} | Saldo: {fmt_brl(calc['saldo_devedor'])}\n"
        )
    linhas += (
        f"\n• Total em juros/vencimentos listados: {fmt_brl(cobranca_total)}\n"
        f"• Saldo total atualizado: {fmt_brl(saldo_total)}\n"
    )
    bloco_pix = _formatar_bloco_pix(chave_pix)
    if bloco_pix:
        linhas += f"\n{bloco_pix}\n"
    return linhas + "\nQualquer dúvida, estou à disposição!"


# ------------------------------------------------------------------------------
# Webhook / Healthcheck
# ------------------------------------------------------------------------------
def _normalizar_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if u and not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


def _derivar_webhook_config() -> tuple[str, str]:
    secret_limpo = "".join(ch for ch in WEBHOOK_SECRET_RAW if ch.isalnum() or ch in ("_", "-"))[:128]
    secret = secret_limpo or hmac.new(TOKEN.encode("utf-8"), b"webhook-secret", hashlib.sha256).hexdigest()
    path_hash = hmac.new(TOKEN.encode("utf-8"), b"webhook-path", hashlib.sha256).hexdigest()[:32]
    return f"webhook/{path_hash}", secret


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        return


def _iniciar_healthcheck() -> None:
    if PORT > 0:
        srv = HTTPServer(("0.0.0.0", PORT), _HealthHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()


# ------------------------------------------------------------------------------
# Camada de acesso ao banco (retorna dicts puros, sem DetachedInstanceError)
# ------------------------------------------------------------------------------
def _contrato_orm_para_dict(c: Contrato, data_ref: date) -> dict:
    pags = sorted(
        [
            {
                "id": p.id,
                "contrato_id": c.id,
                "cliente_nome": c.cliente.nome,
                "data": p.data_pagamento,
                "valor": arredondar(p.valor),
                "observacao": p.observacao or "",
                "obs": p.observacao or "",
            }
            for p in c.pagamentos
        ],
        key=lambda x: (x["data"], x["id"]),
    )
    ajs = sorted(
        [
            {
                "id": a.id,
                "contrato_id": c.id,
                "data": a.data_ajuste,
                "tipo": a.tipo,
                "valor": arredondar(a.valor),
                "motivo": a.motivo or "",
            }
            for a in c.ajustes
        ],
        key=lambda x: (x["data"], x["id"]),
    )
    calc = calcular_evolucao_saldo(
        valor_inicial=c.valor_inicial,
        taxa_percentual=c.taxa_juros,
        data_inicio=c.data_inicio,
        periodicidade=c.periodicidade,
        pagamentos=pags,
        data_referencia=data_ref,
        ajustes=ajs,
    )
    return {
        "id": c.id,
        "cliente_id": c.cliente_id,
        "chave_pix_id": c.chave_pix_id,
        "cliente_nome": c.cliente.nome,
        "cliente_cpf_cnpj": c.cliente.cpf_cnpj or "",
        "cliente_telefone": c.cliente.telefone or "",
        "cliente_email": c.cliente.email or "",
        "cliente_cidade": c.cliente.cidade or "",
        "cliente_rua": c.cliente.rua or "",
        "descricao": c.descricao or "",
        "data_inicio": c.data_inicio,
        "valor_inicial": arredondar(c.valor_inicial),
        "taxa_juros": Decimal(str(c.taxa_juros)),
        "periodicidade": c.periodicidade,
        "pagamentos": pags,
        "ajustes": ajs,
        "calc": calc,
    }


def _carregar_carteira(data_ref: date) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    with SessionLocal() as db:
        clientes_orm = db.query(Cliente).order_by(Cliente.nome.asc()).all()
        contratos_orm = (
            db.query(Contrato)
            .options(
                joinedload(Contrato.cliente),
                selectinload(Contrato.pagamentos),
                selectinload(Contrato.ajustes),
            )
            .order_by(Contrato.id.desc())
            .all()
        )
        clientes = [
            {
                "id": cli.id,
                "nome": cli.nome,
                "cpf_cnpj": cli.cpf_cnpj or "",
                "telefone": cli.telefone or "",
                "email": cli.email or "",
                "cidade": cli.cidade or "",
                "rua": cli.rua or "",
            }
            for cli in clientes_orm
        ]
        contratos = [_contrato_orm_para_dict(c, data_ref) for c in contratos_orm]
        pagamentos = [p for c in contratos for p in c["pagamentos"]]
        ajustes = [a for c in contratos for a in c["ajustes"]]
    return clientes, contratos, pagamentos, ajustes


def _buscar_contrato_dict(cid: int, data_ref: date) -> dict | None:
    with SessionLocal() as db:
        c = (
            db.query(Contrato)
            .options(
                joinedload(Contrato.cliente),
                selectinload(Contrato.pagamentos),
                selectinload(Contrato.ajustes),
            )
            .filter(Contrato.id == cid)
            .first()
        )
        return _contrato_orm_para_dict(c, data_ref) if c else None


def _buscar_cliente_dict(cli_id: int) -> dict | None:
    with SessionLocal() as db:
        cli = db.query(Cliente).filter(Cliente.id == cli_id).first()
        if not cli:
            return None
        return {
            "id": cli.id,
            "nome": cli.nome,
            "cpf_cnpj": cli.cpf_cnpj or "",
            "telefone": cli.telefone or "",
            "email": cli.email or "",
            "cidade": cli.cidade or "",
            "rua": cli.rua or "",
        }


def _chave_pix_orm_para_dict(k: ChavePix) -> dict:
    return {
        "id": k.id,
        "apelido": k.apelido,
        "tipo": k.tipo,
        "chave": k.chave,
        "titular": k.titular,
        "banco": k.banco or "",
        "padrao": bool(k.padrao),
        "ativa": bool(k.ativa),
    }


def _carregar_chaves_pix(somente_ativas: bool = False) -> list[dict]:
    with SessionLocal() as db:
        q = db.query(ChavePix)
        if somente_ativas:
            q = q.filter(ChavePix.ativa.is_(True))
        rows = q.order_by(ChavePix.padrao.desc(), ChavePix.ativa.desc(), ChavePix.apelido.asc()).all()
        return [_chave_pix_orm_para_dict(k) for k in rows]


def _buscar_chave_pix_dict(kid: int) -> dict | None:
    with SessionLocal() as db:
        k = db.query(ChavePix).filter(ChavePix.id == kid).first()
        return _chave_pix_orm_para_dict(k) if k else None


def _contar_vinculos_pix() -> dict[int, int]:
    contagem: dict[int, int] = {}
    with SessionLocal() as db:
        for (cid_pix,) in db.query(Contrato.chave_pix_id).filter(Contrato.chave_pix_id.isnot(None)).all():
            contagem[cid_pix] = contagem.get(cid_pix, 0) + 1
    return contagem


def _lista_cidades() -> list[str]:
    with SessionLocal() as db:
        rows = db.query(Cliente.cidade).all()
    cidades = sorted({(r[0] or "").strip() for r in rows if (r[0] or "").strip()}, key=norm_busca)
    if any(not (r[0] or "").strip() for r in rows):
        cidades.append("Sem cidade")
    return cidades


def _filtrar_cobrancas(ativos: list[dict], filtro: str, hoje: date) -> list[dict]:
    if filtro == "venc":
        res = [c for c in ativos if c["calc"]["situacao"] == "vencido"]
    elif filtro == "hoje":
        res = [c for c in ativos if c["calc"]["situacao"] == "hoje"]
    elif filtro == "7d":
        res = [
            c
            for c in ativos
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - hoje).days <= 7
        ]
    elif filtro == "30d":
        res = [
            c
            for c in ativos
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - hoje).days <= 30
        ]
    elif filtro == "prior":
        res = [
            c
            for c in ativos
            if c["calc"]["situacao"] in ("vencido", "hoje")
            or 0 < (c["calc"]["data_cobranca"] - hoje).days <= 7
        ]
    else:
        res = list(ativos)

    ordem_sit = {"vencido": 0, "hoje": 1, "em_dia": 2, "futuro": 3}
    res.sort(key=lambda c: (ordem_sit.get(c["calc"]["situacao"], 9), c["calc"]["data_cobranca"], c["id"]))
    return res


def _gerar_excel_bytes(hoje: date) -> bytes:
    import pandas as pd

    clientes, contratos, pagamentos, ajustes = _carregar_carteira(hoje)
    resumo_rows = [
        {
            "ID": c["id"],
            "Cliente": c["cliente_nome"],
            "Referência": c["descricao"],
            "Data Início": str(c["data_inicio"]),
            "Valor Inicial": float(c["valor_inicial"]),
            "Taxa (%)": float(c["taxa_juros"]),
            "Periodicidade": c["periodicidade"],
            "Total Pago": float(c["calc"]["total_pago"]),
            "Juros Capitalizados": float(c["calc"]["total_juros_capitalizados"]),
            "Saldo Atual": float(c["calc"]["saldo_devedor"]),
            "Situação": c["calc"]["situacao"],
            "Data Cobrança": str(c["calc"]["data_cobranca"]),
            "Valor Cobrança": float(c["calc"]["valor_cobranca"]),
        }
        for c in contratos
    ]
    df_resumo = pd.DataFrame(resumo_rows) if resumo_rows else pd.DataFrame(columns=["ID", "Cliente", "Saldo Atual"])
    df_cli = (
        pd.DataFrame(clientes)
        if clientes
        else pd.DataFrame(columns=["id", "nome", "cpf_cnpj", "telefone", "email", "cidade", "rua"])
    )
    df_con = (
        pd.DataFrame(
            [
                {
                    "id": c["id"],
                    "cliente_id": c["cliente_id"],
                    "chave_pix_id": c.get("chave_pix_id"),
                    "descricao": c["descricao"],
                    "data_inicio": str(c["data_inicio"]),
                    "valor_inicial": float(c["valor_inicial"]),
                    "taxa_juros": float(c["taxa_juros"]),
                    "periodicidade": c["periodicidade"],
                }
                for c in contratos
            ]
        )
        if contratos
        else pd.DataFrame(columns=["id", "cliente_id", "chave_pix_id", "descricao", "data_inicio", "valor_inicial", "taxa_juros", "periodicidade"])
    )
    df_pag = (
        pd.DataFrame(
            [
                {
                    "id": p["id"],
                    "contrato_id": p["contrato_id"],
                    "data_pagamento": str(p["data"]),
                    "valor": float(p["valor"]),
                    "observacao": p["observacao"],
                }
                for p in pagamentos
            ]
        )
        if pagamentos
        else pd.DataFrame(columns=["id", "contrato_id", "data_pagamento", "valor", "observacao"])
    )
    df_aj = (
        pd.DataFrame(
            [
                {
                    "id": a["id"],
                    "contrato_id": a["contrato_id"],
                    "data_ajuste": str(a["data"]),
                    "tipo": a["tipo"],
                    "valor": float(a["valor"]),
                    "motivo": a["motivo"],
                }
                for a in ajustes
            ]
        )
        if ajustes
        else pd.DataFrame(columns=["id", "contrato_id", "data_ajuste", "tipo", "valor", "motivo"])
    )

    chaves_pix = _carregar_chaves_pix(somente_ativas=False)
    df_pix = (
        pd.DataFrame(chaves_pix)
        if chaves_pix
        else pd.DataFrame(columns=["id", "apelido", "tipo", "chave", "titular", "banco", "padrao", "ativa"])
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_resumo.to_excel(writer, sheet_name="Resumo_Saldos", index=False)
        df_cli.to_excel(writer, sheet_name="Clientes", index=False)
        df_con.to_excel(writer, sheet_name="Contratos", index=False)
        df_pag.to_excel(writer, sheet_name="Pagamentos", index=False)
        df_aj.to_excel(writer, sheet_name="Ajustes", index=False)
        df_pix.to_excel(writer, sheet_name="Chaves_Pix", index=False)
    return buf.getvalue()


def _gerar_json_bytes(hoje: date) -> bytes:
    clientes, contratos, pagamentos, ajustes = _carregar_carteira(hoje)
    chaves_pix = _carregar_chaves_pix(somente_ativas=False)
    payload = {
        "gerado_em": datetime.now(timezone(timedelta(hours=-3))).isoformat(),
        "clientes": clientes,
        "chaves_pix": chaves_pix,
        "contratos": [
            {
                "id": c["id"],
                "cliente_id": c["cliente_id"],
                "chave_pix_id": c.get("chave_pix_id"),
                "descricao": c["descricao"],
                "data_inicio": str(c["data_inicio"]),
                "valor_inicial": float(c["valor_inicial"]),
                "taxa_juros": float(c["taxa_juros"]),
                "periodicidade": c["periodicidade"],
            }
            for c in contratos
        ],
        "pagamentos": [
            {
                "id": p["id"],
                "contrato_id": p["contrato_id"],
                "data_pagamento": str(p["data"]),
                "valor": float(p["valor"]),
                "observacao": p["observacao"],
            }
            for p in pagamentos
        ],
        "ajustes": [
            {
                "id": a["id"],
                "contrato_id": a["contrato_id"],
                "data_ajuste": str(a["data"]),
                "tipo": a["tipo"],
                "valor": float(a["valor"]),
                "motivo": a["motivo"],
            }
            for a in ajustes
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------------------
# Helpers de interface (edição segura e confirmações com token)
# ------------------------------------------------------------------------------
async def _editar_ou_enviar(
    update: Update,
    texto: str,
    reply_markup=None,
    editar: bool = True,
) -> None:
    texto_ok = texto[:4000]
    query = update.callback_query
    if editar and query:
        try:
            await query.edit_message_text(texto_ok, reply_markup=reply_markup, parse_mode="HTML")
            return
        except BadRequest as exc:
            if "not modified" in str(exc).lower():
                return
    await update.effective_chat.send_message(texto_ok, reply_markup=reply_markup, parse_mode="HTML")


def _guardar_pendencia(context: ContextTypes.DEFAULT_TYPE, payload: dict) -> str:
    pend = context.user_data.setdefault("pend", {})
    tok = secrets.token_hex(4)
    pend[tok] = payload
    if len(pend) > 20:
        mais_antigos = list(pend.keys())[:-20]
        for k in mais_antigos:
            pend.pop(k, None)
    return tok


def _teclado_menu_principal() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📋 Cobranças", callback_data="cob:prior:0"),
                InlineKeyboardButton("💰 Resumo", callback_data="res"),
            ],
            [
                InlineKeyboardButton("🔴 Só Vencidos", callback_data="cob:venc:0"),
                InlineKeyboardButton("🟠 Vence Hoje", callback_data="cob:hoje:0"),
            ],
            [
                InlineKeyboardButton("🗺️ Rota por Cidade", callback_data="rota:-1:p"),
                InlineKeyboardButton("💵 Recebidos", callback_data="rec:mes"),
            ],
            [
                InlineKeyboardButton("➕ Novo Contrato", callback_data="ncon:0"),
                InlineKeyboardButton("👤 Novo Cliente", callback_data="ncli"),
            ],
            [
                InlineKeyboardButton("🔑 Chaves Pix", callback_data="pix:menu"),
            ],
            [
                InlineKeyboardButton("📦 Backup Excel", callback_data="bkp:xlsx"),
                InlineKeyboardButton("🧾 Backup JSON", callback_data="bkp:json"),
            ],
        ]
    )


def _botoes_seletor_pix(
    chaves_ativas: list[dict],
    pix_id_ativo: int,
    prefixo_cb: str,
) -> list[list[InlineKeyboardButton]]:
    if not chaves_ativas:
        return [[InlineKeyboardButton("➕ Cadastrar chave Pix", callback_data="pix:add")]]

    opcoes = [
        (
            "[🚫 Sem Pix]" if pix_id_ativo == 0 else "🚫 Sem Pix",
            f"{prefixo_cb}:0",
        )
    ]
    for k in chaves_ativas:
        estrela = " ★" if k["padrao"] else ""
        base = truncar(f"🔑 {k['apelido']}{estrela}", 22)
        rot = f"[{base}]" if k["id"] == pix_id_ativo else base
        opcoes.append((rot, f"{prefixo_cb}:{k['id']}"))

    linhas = []
    par = []
    for rot, cb in opcoes:
        par.append(InlineKeyboardButton(rot, callback_data=cb))
        if len(par) == 2:
            linhas.append(par)
            par = []
    if par:
        linhas.append(par)
    return linhas


def _teclado_cancelar(pode_pular: bool = False, rotulo_pular: str = "⏭️ Pular") -> InlineKeyboardMarkup:
    linha = []
    if pode_pular:
        linha.append(InlineKeyboardButton(rotulo_pular, callback_data="skip"))
    linha.append(InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel"))
    return InlineKeyboardMarkup([linha])


# ------------------------------------------------------------------------------
# Telas principais (Menu, Resumo, Cobranças, Rota, Recebidos, Busca)
# ------------------------------------------------------------------------------
async def mostrar_menu(update: Update, editar: bool = False) -> None:
    ia_status = "ativada" if GEMINI_API_KEY else "desativada (texto busca direto)"
    modo = "webhook" if (_normalizar_base_url(WEBHOOK_URL_RAW) and PORT > 0) else "polling"
    texto = (
        "<b>💼 Gestor de Contratos</b>\n"
        "Escolha uma ação abaixo (ou use o teclado fixo no rodapé):\n\n"
        f"<i>Modo: {modo} · IA texto livre: {ia_status}</i>"
    )
    if editar and update.callback_query:
        await _editar_ou_enviar(update, texto, _teclado_menu_principal(), editar=True)
    else:
        await update.effective_chat.send_message(
            texto,
            reply_markup=_teclado_menu_principal(),
            parse_mode="HTML",
        )


async def mostrar_resumo(update: Update, editar: bool = False) -> None:
    hoje = hoje_brasil()
    clientes, contratos, pagamentos, _ = _carregar_carteira(hoje)
    ativos = [c for c in contratos if c["calc"]["situacao"] != "quitado"]
    vencidos = [c for c in ativos if c["calc"]["situacao"] == "vencido"]
    v_hoje = [c for c in ativos if c["calc"]["situacao"] == "hoje"]
    prox_7 = [
        c
        for c in ativos
        if c["calc"]["situacao"] in ("em_dia", "futuro")
        and 0 < (c["calc"]["data_cobranca"] - hoje).days <= 7
    ]

    val_venc = sum((c["calc"]["valor_cobranca"] for c in vencidos), Decimal("0.00"))
    val_hoje = sum((c["calc"]["valor_cobranca"] for c in v_hoje), Decimal("0.00"))
    val_7 = sum((c["calc"]["valor_cobranca"] for c in prox_7), Decimal("0.00"))
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in ativos), Decimal("0.00"))
    saldo_venc = sum((c["calc"]["saldo_devedor"] for c in vencidos), Decimal("0.00"))
    maior_atraso = max((c["calc"]["dias_atraso"] for c in vencidos), default=0)
    perc_atraso = (float(saldo_venc) / float(saldo_total) * 100.0) if float(saldo_total) > 0 else 0.0

    rec_mes = sum(
        (p["valor"] for p in pagamentos if p["data"].year == hoje.year and p["data"].month == hoje.month),
        Decimal("0.00"),
    )
    jur_mes = sum(
        (
            cap["juro"]
            for c in contratos
            for cap in c["calc"]["capitalizacoes"]
            if cap["data"].year == hoje.year and cap["data"].month == hoje.month
        ),
        Decimal("0.00"),
    )

    texto = (
        f"<b>💰 Resumo da Carteira ({hoje.strftime('%d/%m/%Y')})</b>\n\n"
        f"🔴 <b>Vencidos:</b> {len(vencidos)} contrato(s) · {fmt_brl(val_venc)}"
        + (f" (máx. {maior_atraso}d)" if vencidos else "")
        + "\n"
        f"🟠 <b>Vence hoje:</b> {len(v_hoje)} contrato(s) · {fmt_brl(val_hoje)}\n"
        f"📅 <b>Próx. 7 dias:</b> {len(prox_7)} contrato(s) · {fmt_brl(val_7)}\n\n"
        f"💼 <b>Saldo em aberto:</b> {fmt_brl(saldo_total)} ({len(ativos)} ativo(s))\n"
        f"⚠️ <b>Saldo em atraso:</b> {fmt_brl(saldo_venc)} ({f'{perc_atraso:.1f}'.replace('.', ',')}%)\n"
        f"👥 <b>Clientes cadastrados:</b> {len(clientes)}\n\n"
        f"<b>Mês {hoje.strftime('%m/%Y')}:</b>\n"
        f"• Recebido: <b>{fmt_brl(rec_mes)}</b>\n"
        f"• Juros apurados: <b>{fmt_brl(jur_mes)}</b>"
    )
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"🔴 Vencidos ({len(vencidos)})", callback_data="cob:venc:0"),
                InlineKeyboardButton(f"🟠 Hoje ({len(v_hoje)})", callback_data="cob:hoje:0"),
            ],
            [
                InlineKeyboardButton("📅 Próx. 7d", callback_data="cob:7d:0"),
                InlineKeyboardButton("💵 Recebidos mês", callback_data="rec:mes"),
            ],
            [InlineKeyboardButton("⬅️ Menu", callback_data="menu")],
        ]
    )
    await _editar_ou_enviar(update, texto, teclado, editar=editar)


async def mostrar_cobrancas(update: Update, filtro: str = "prior", pagina: int = 0, editar: bool = True) -> None:
    hoje = hoje_brasil()
    _, contratos, _, _ = _carregar_carteira(hoje)
    ativos = [c for c in contratos if c["calc"]["situacao"] != "quitado"]
    lista = _filtrar_cobrancas(ativos, filtro, hoje)

    rotulos = {
        "prior": "Prioridade (venc., hoje e 7d)",
        "venc": "Somente Vencidos",
        "hoje": "Vence Hoje",
        "7d": "Até 7 dias",
        "30d": "Até 30 dias",
        "all": "Todos em aberto",
    }
    titulo = rotulos.get(filtro, "Cobranças")
    total_cob = sum((c["calc"]["valor_cobranca"] for c in lista), Decimal("0.00"))
    total_sld = sum((c["calc"]["saldo_devedor"] for c in lista), Decimal("0.00"))

    botoes_filtro = [
        [
            InlineKeyboardButton("🔴 Venc." if filtro != "venc" else "[🔴 Venc.]", callback_data="cob:venc:0"),
            InlineKeyboardButton("🟠 Hoje" if filtro != "hoje" else "[🟠 Hoje]", callback_data="cob:hoje:0"),
            InlineKeyboardButton("📅 7d" if filtro != "7d" else "[📅 7d]", callback_data="cob:7d:0"),
        ],
        [
            InlineKeyboardButton("📆 30d" if filtro != "30d" else "[📆 30d]", callback_data="cob:30d:0"),
            InlineKeyboardButton("📋 Todos" if filtro != "all" else "[📋 Todos]", callback_data="cob:all:0"),
            InlineKeyboardButton("🏠 Menu", callback_data="menu"),
        ],
    ]

    if not lista:
        texto = f"<b>📋 Cobranças — {titulo}</b>\n\nNenhum contrato nesse filtro."
        await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes_filtro), editar=editar)
        return

    total_pags = max(1, (len(lista) + POR_PAGINA - 1) // POR_PAGINA)
    pagina = max(0, min(pagina, total_pags - 1))
    ini = pagina * POR_PAGINA
    fatia = lista[ini : ini + POR_PAGINA]

    linhas = [
        f"<b>📋 Cobranças — {titulo}</b>",
        f"<i>{len(lista)} contrato(s) · Cobrar: {fmt_brl(total_cob)} · Saldo: {fmt_brl(total_sld)}</i>\n",
    ]
    botoes_itens = []
    for c in fatia:
        calc = c["calc"]
        cid_txt = f" ({esc(c['cliente_cidade'])})" if c["cliente_cidade"] else ""
        sit_txt = f"atraso {calc['dias_atraso']}d" if calc["situacao"] == "vencido" else calc["data_cobranca"].strftime("%d/%m")
        linhas.append(
            f"{icone_situacao(calc)} <b>#{c['id']} {esc(c['cliente_nome'])}</b>{cid_txt}\n"
            f"   {sit_txt} · Cobrar: <b>{fmt_brl(calc['valor_cobranca'])}</b> · Saldo: {fmt_brl(calc['saldo_devedor'])}"
        )
        rot_btn = truncar(
            f"{icone_situacao(calc)} #{c['id']} {primeiro_nome(c['cliente_nome'])} · {fmt_brl(calc['valor_cobranca'])}",
            45,
        )
        botoes_itens.append([InlineKeyboardButton(rot_btn, callback_data=f"fc:{c['id']}")])

    nav = []
    if pagina > 0:
        nav.append(InlineKeyboardButton("◀️ Ant.", callback_data=f"cob:{filtro}:{pagina - 1}"))
    nav.append(InlineKeyboardButton(f"{pagina + 1}/{total_pags}", callback_data="nop"))
    if pagina < total_pags - 1:
        nav.append(InlineKeyboardButton("Próx. ▶️", callback_data=f"cob:{filtro}:{pagina + 1}"))
    if len(nav) > 1:
        botoes_itens.append(nav)

    texto = "\n".join(linhas) + "\n\n<i>Toque em um contrato abaixo para baixar, cobrar ou ver extrato:</i>"
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes_filtro + botoes_itens), editar=editar)


async def mostrar_rota_menu(update: Update, editar: bool = True) -> None:
    cidades = _lista_cidades()
    linhas_btn = [[InlineKeyboardButton("🗺️ Todas as cidades (prioridade)", callback_data="rota:0:p")]]
    par = []
    for idx, cid in enumerate(cidades, start=1):
        par.append(InlineKeyboardButton(truncar(cid, 24), callback_data=f"rota:{idx}:p"))
        if len(par) == 2:
            linhas_btn.append(par)
            par = []
    if par:
        linhas_btn.append(par)
    linhas_btn.append([InlineKeyboardButton("⬅️ Menu", callback_data="menu")])

    await _editar_ou_enviar(
        update,
        "<b>🗺️ Rota de Cobrança</b>\nEscolha a cidade (ou todas) para ordenar por <b>Cidade → Rua → Nome</b>:",
        InlineKeyboardMarkup(linhas_btn),
        editar=editar,
    )


async def mostrar_rota_cidade(update: Update, idx_cidade: int, modo: str = "p", editar: bool = True) -> None:
    hoje = hoje_brasil()
    cidades = _lista_cidades()
    if idx_cidade <= 0 or idx_cidade > len(cidades):
        nome_filtro = None
        titulo_cid = "Todas as cidades"
    else:
        nome_filtro = cidades[idx_cidade - 1]
        titulo_cid = nome_filtro

    _, contratos, _, _ = _carregar_carteira(hoje)
    ativos = [c for c in contratos if c["calc"]["situacao"] != "quitado"]
    if modo == "p":
        ativos = _filtrar_cobrancas(ativos, "prior", hoje)
        rot_modo = "Prioridade (venc., hoje e 7d)"
    else:
        rot_modo = "Todos em aberto"

    if nome_filtro == "Sem cidade":
        ativos = [c for c in ativos if not c["cliente_cidade"].strip()]
    elif nome_filtro is not None:
        ativos = [c for c in ativos if c["cliente_cidade"].strip() == nome_filtro]

    ativos.sort(
        key=lambda c: (
            norm_busca(c["cliente_cidade"]) or "zzz",
            norm_busca(c["cliente_rua"]) or "zzz",
            norm_busca(c["cliente_nome"]),
        )
    )

    modo_alt = "t" if modo == "p" else "p"
    rot_alt = "Ver todos abertos" if modo == "p" else "Ver só prioridade"
    botoes = [
        [
            InlineKeyboardButton(rot_alt, callback_data=f"rota:{idx_cidade}:{modo_alt}"),
            InlineKeyboardButton("🏙️ Outra cidade", callback_data="rota:-1:p"),
        ]
    ]

    if not ativos:
        await _editar_ou_enviar(
            update,
            f"<b>🗺️ Rota — {esc(titulo_cid)}</b> ({rot_modo})\n\nNenhum contrato para cobrar aqui.",
            InlineKeyboardMarkup(botoes + [[InlineKeyboardButton("⬅️ Menu", callback_data="menu")]]),
            editar=editar,
        )
        return

    total_cob = sum((c["calc"]["valor_cobranca"] for c in ativos), Decimal("0.00"))
    linhas = [
        f"<b>🗺️ Rota — {esc(titulo_cid)}</b>",
        f"<i>{rot_modo} · {len(ativos)} item(ns) · Cobrar: {fmt_brl(total_cob)}</i>\n",
    ]
    for c in ativos[:25]:
        calc = c["calc"]
        sit_txt = f"Atraso {calc['dias_atraso']}d" if calc["situacao"] == "vencido" else calc["data_cobranca"].strftime("%d/%m")
        end_txt = fmt_endereco(c["cliente_cidade"], c["cliente_rua"])
        tel_txt = c["cliente_telefone"] or "sem tel."
        linhas.append(
            f"{icone_situacao(calc)} <b>{esc(c['cliente_nome'])}</b> (#{c['id']})\n"
            f"   📍 {esc(end_txt)}\n"
            f"   📞 {esc(tel_txt)} · {sit_txt} · <b>{fmt_brl(calc['valor_cobranca'])}</b>"
        )
    if len(ativos) > 25:
        linhas.append(f"\n<i>… e mais {len(ativos) - 25} contrato(s). Filtre por cidade para ver todos.</i>")

    for c in ativos[:6]:
        botoes.append(
            [InlineKeyboardButton(truncar(f"Abrir #{c['id']} {primeiro_nome(c['cliente_nome'])} · {fmt_brl(c['calc']['valor_cobranca'])}"), callback_data=f"fc:{c['id']}")]
        )
    botoes.append([InlineKeyboardButton("⬅️ Menu", callback_data="menu")])
    await _editar_ou_enviar(update, "\n".join(linhas), InlineKeyboardMarkup(botoes), editar=editar)


async def mostrar_recebidos(update: Update, periodo: str = "mes", editar: bool = True) -> None:
    hoje = hoje_brasil()
    _, _, pagamentos, _ = _carregar_carteira(hoje)
    if periodo == "hoje":
        filtrados = [p for p in pagamentos if p["data"] == hoje]
        titulo = f"Hoje ({hoje.strftime('%d/%m/%Y')})"
    elif periodo == "sem":
        ini = hoje - timedelta(days=6)
        filtrados = [p for p in pagamentos if ini <= p["data"] <= hoje]
        titulo = f"Últimos 7 dias (desde {ini.strftime('%d/%m')})"
    else:
        filtrados = [p for p in pagamentos if p["data"].year == hoje.year and p["data"].month == hoje.month]
        titulo = f"Mês atual ({hoje.strftime('%m/%Y')})"

    filtrados.sort(key=lambda p: (p["data"], p["id"]), reverse=True)
    total = sum((p["valor"] for p in filtrados), Decimal("0.00"))

    botoes = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Hoje" if periodo != "hoje" else "[Hoje]", callback_data="rec:hoje"),
                InlineKeyboardButton("7 dias" if periodo != "sem" else "[7 dias]", callback_data="rec:sem"),
                InlineKeyboardButton("Mês" if periodo != "mes" else "[Mês]", callback_data="rec:mes"),
            ],
            [InlineKeyboardButton("⬅️ Menu", callback_data="menu")],
        ]
    )

    if not filtrados:
        await _editar_ou_enviar(
            update,
            f"<b>💵 Recebimentos — {titulo}</b>\n\nNenhum pagamento registrado nesse período.",
            botoes,
            editar=editar,
        )
        return

    linhas = [
        f"<b>💵 Recebimentos — {titulo}</b>",
        f"<b>Total: {fmt_brl(total)}</b> ({len(filtrados)} lançamento(s))\n",
    ]
    for p in filtrados[:25]:
        obs = f" — {esc(p['observacao'])}" if p["observacao"] else ""
        linhas.append(f"• {p['data'].strftime('%d/%m')} · <b>{fmt_brl(p['valor'])}</b> · {esc(p['cliente_nome'])} (#{p['contrato_id']}){obs}")
    if len(filtrados) > 25:
        linhas.append(f"\n<i>Mostrando os 25 mais recentes de {len(filtrados)}.</i>")
    await _editar_ou_enviar(update, "\n".join(linhas), botoes, editar=editar)


async def executar_busca(update: Update, termo: str) -> None:
    termo_limpo = termo.strip().lstrip("#")
    if not termo_limpo:
        await update.effective_chat.send_message(
            "Digite nome, CPF/CNPJ, telefone, cidade, rua, referência ou <code>#ID</code>:",
            parse_mode="HTML",
        )
        return

    hoje = hoje_brasil()
    clientes, contratos, _, _ = _carregar_carteira(hoje)

    if termo_limpo.isdigit() and len(termo_limpo) <= 6:
        cons_encontrados = [
            c
            for c in contratos
            if str(c["id"]) == termo_limpo
            or match_texto(termo_limpo, [c["cliente_nome"], c["cliente_cpf_cnpj"], c["cliente_telefone"], c["descricao"]])
        ]
    else:
        cons_encontrados = [
            c
            for c in contratos
            if match_texto(
                termo_limpo,
                [
                    c["cliente_nome"],
                    c["cliente_cpf_cnpj"],
                    c["cliente_telefone"],
                    c["cliente_cidade"],
                    c["cliente_rua"],
                    c["descricao"],
                    str(c["id"]),
                ],
            )
        ]

    if termo_limpo.isdigit() and len(cons_encontrados) == 1 and str(cons_encontrados[0]["id"]) == termo_limpo:
        await mostrar_ficha_contrato(update, cons_encontrados[0]["id"], editar=False)
        return

    clis_encontrados = [
        cli
        for cli in clientes
        if match_texto(
            termo_limpo,
            [cli["nome"], cli["cpf_cnpj"], cli["telefone"], cli["email"], cli["cidade"], cli["rua"]],
        )
    ]

    if not cons_encontrados and not clis_encontrados:
        await update.effective_chat.send_message(
            f"Nada encontrado para <b>{esc(termo)}</b>.\n<i>Use o teclado abaixo para navegar pelo menu.</i>",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Menu", callback_data="menu")]]),
            parse_mode="HTML",
        )
        return

    linhas = [f"<b>🔎 Resultados para \"{esc(termo)}\"</b>\n"]
    botoes = []

    if clis_encontrados:
        linhas.append(f"<b>Clientes ({len(clis_encontrados)}):</b>")
        for cli in clis_encontrados[:5]:
            cid_txt = f" · {esc(cli['cidade'])}" if cli["cidade"] else ""
            linhas.append(f"• 👤 {esc(cli['nome'])}{cid_txt} ({esc(cli['telefone'] or 'sem tel.')})")
            botoes.append([InlineKeyboardButton(truncar(f"👤 {cli['nome']}"), callback_data=f"fcl:{cli['id']}")])
        linhas.append("")

    if cons_encontrados:
        linhas.append(f"<b>Contratos ({len(cons_encontrados)}):</b>")
        for c in cons_encontrados[:10]:
            calc = c["calc"]
            linhas.append(
                f"• {icone_situacao(calc)} <b>#{c['id']} {esc(c['cliente_nome'])}</b> — "
                f"Saldo: <b>{fmt_brl(calc['saldo_devedor'])}</b>"
            )
            botoes.append(
                [InlineKeyboardButton(truncar(f"{icone_situacao(calc)} #{c['id']} {primeiro_nome(c['cliente_nome'])} · {fmt_brl(calc['saldo_devedor'])}"), callback_data=f"fc:{c['id']}")]
            )

    botoes.append([InlineKeyboardButton("⬅️ Menu", callback_data="menu")])
    await update.effective_chat.send_message(
        "\n".join(linhas)[:4000],
        reply_markup=InlineKeyboardMarkup(botoes),
        parse_mode="HTML",
    )


# ------------------------------------------------------------------------------
# Ficha do Contrato e Ficha do Cliente
# ------------------------------------------------------------------------------
async def mostrar_ficha_contrato(update: Update, cid: int, editar: bool = True) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return

    calc = c["calc"]
    chaves_todas = _carregar_chaves_pix(somente_ativas=False)
    chaves_ativas = [k for k in chaves_todas if k["ativa"]]
    pix_vinculada = next((k for k in chaves_todas if k["id"] == c.get("chave_pix_id")), None)
    pix_padrao = _resolver_chave_pix_contrato(None, chaves_ativas)
    if pix_vinculada:
        rot_tp_p = ROTULOS_TIPO_PIX.get(pix_vinculada["tipo"], pix_vinculada["tipo"])
        if pix_vinculada["ativa"]:
            pix_txt = f"{esc(pix_vinculada['apelido'])} ({esc(rot_tp_p)}) · vinculada"
        elif pix_padrao:
            pix_txt = f"{esc(pix_vinculada['apelido'])} (inativa — usando {esc(pix_padrao['apelido'])})"
        else:
            pix_txt = f"{esc(pix_vinculada['apelido'])} (inativa)"
    elif pix_padrao:
        rot_tp_p = ROTULOS_TIPO_PIX.get(pix_padrao["tipo"], pix_padrao["tipo"])
        pix_txt = f"{esc(pix_padrao['apelido'])} ({esc(rot_tp_p)}) · padrão"
    else:
        pix_txt = "Nenhuma chave ativa"

    ref_txt = f"\n📝 <b>Referência:</b> {esc(c['descricao'])}" if c["descricao"] else ""
    texto = (
        f"<b>{badge_situacao(calc)} | Contrato #{c['id']}</b>\n"
        f"👤 <b>{esc(c['cliente_nome'])}</b>\n"
        f"📍 {esc(fmt_endereco(c['cliente_cidade'], c['cliente_rua']))}\n"
        f"📞 {esc(c['cliente_telefone'] or 'não informado')}"
        f"{ref_txt}\n\n"
        f"• <b>Início:</b> {c['data_inicio'].strftime('%d/%m/%Y')} · <b>Taxa:</b> {fmt_taxa(c['taxa_juros'])} ({c['periodicidade']})\n"
        f"• <b>Inicial:</b> {fmt_brl(c['valor_inicial'])}\n"
        f"• <b>Juros acumulados:</b> {fmt_brl(calc['total_juros_capitalizados'])}\n"
        f"• <b>Total pago:</b> {fmt_brl(calc['total_pago'])}\n"
        f"• <b>Saldo atual:</b> <b>{fmt_brl(calc['saldo_devedor'])}</b>\n"
        f"• <b>Pix do contrato:</b> {pix_txt}\n"
    )
    if calc["situacao"] != "quitado":
        texto += (
            f"• <b>Cobrança ({calc['data_cobranca'].strftime('%d/%m/%Y')}):</b> "
            f"<b>{fmt_brl(calc['valor_cobranca'])}</b>"
        )
    else:
        texto += "• <b>Situação:</b> Totalmente quitado ✅"

    botoes = []
    if calc["situacao"] != "quitado":
        botoes.append(
            [
                InlineKeyboardButton(f"💰 Juro {fmt_brl(calc['valor_cobranca'])}", callback_data=f"pgq:{cid}:juro"),
                InlineKeyboardButton("½ 50% juro", callback_data=f"pgq:{cid}:meio"),
            ]
        )
        botoes.append(
            [
                InlineKeyboardButton(f"🏁 Quitar {fmt_brl(calc['saldo_devedor'])}", callback_data=f"pgq:{cid}:quit"),
                InlineKeyboardButton("✏️ Outro valor", callback_data=f"pgo:{cid}"),
            ]
        )
        botoes.append(
            [
                InlineKeyboardButton("📲 Cobrança WhatsApp", callback_data=f"zap:{cid}:pad:d"),
                InlineKeyboardButton("📄 Extrato", callback_data=f"ext:{cid}"),
            ]
        )
    else:
        botoes.append(
            [
                InlineKeyboardButton("📄 Extrato", callback_data=f"ext:{cid}"),
                InlineKeyboardButton("✏️ Lançar pag.", callback_data=f"pgo:{cid}"),
            ]
        )

    botoes.append(
        [
            InlineKeyboardButton("🧮 Simular data", callback_data=f"sim:{cid}:30"),
            InlineKeyboardButton("➖ Desconto", callback_data=f"aj:{cid}:desc"),
            InlineKeyboardButton("➕ Acréscimo", callback_data=f"aj:{cid}:acr"),
        ]
    )
    linha_gestao = []
    if c["pagamentos"]:
        linha_gestao.append(InlineKeyboardButton("↩️ Estornar pag.", callback_data=f"estl:{cid}"))
    linha_gestao.append(InlineKeyboardButton("🔑 Pix do contrato", callback_data=f"conpix:{cid}:menu"))
    linha_gestao.append(InlineKeyboardButton("👤 Cliente", callback_data=f"fcl:{c['cliente_id']}"))
    botoes.append(linha_gestao)
    botoes.append(
        [
            InlineKeyboardButton("📋 Cobranças", callback_data="cob:prior:0"),
            InlineKeyboardButton("🏠 Menu", callback_data="menu"),
        ]
    )
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes), editar=editar)


async def mostrar_ficha_cliente(update: Update, cli_id: int, editar: bool = True) -> None:
    hoje = hoje_brasil()
    clientes, contratos, _, _ = _carregar_carteira(hoje)
    cli = next((x for x in clientes if x["id"] == cli_id), None)
    if not cli:
        await _editar_ou_enviar(update, "Cliente não encontrado.", editar=editar)
        return

    cons = [c for c in contratos if c["cliente_id"] == cli_id]
    abertos = [c for c in cons if c["calc"]["situacao"] != "quitado"]
    saldo_total = sum((c["calc"]["saldo_devedor"] for c in abertos), Decimal("0.00"))
    liberado = sum((c["valor_inicial"] for c in cons), Decimal("0.00"))
    pago = sum((c["calc"]["total_pago"] for c in cons), Decimal("0.00"))

    texto = (
        f"<b>👤 {esc(cli['nome'])}</b>\n"
        f"📞 {esc(cli['telefone'] or 'sem telefone')}\n"
        f"📍 {esc(fmt_endereco(cli['cidade'], cli['rua']))}\n"
        + (f"🪪 CPF/CNPJ: {esc(cli['cpf_cnpj'])}\n" if cli["cpf_cnpj"] else "")
        + (f"✉️ {esc(cli['email'])}\n" if cli["email"] else "")
        + f"\n• Total liberado: {fmt_brl(liberado)}\n"
        f"• Total pago: {fmt_brl(pago)}\n"
        f"• <b>Saldo em aberto: {fmt_brl(saldo_total)}</b> ({len(abertos)} ativo(s) / {len(cons)} total)"
    )

    botoes = [
        [
            InlineKeyboardButton("➕ Novo contrato", callback_data=f"ncon:{cli_id}"),
            InlineKeyboardButton("✏️ Editar dados", callback_data=f"edcli:{cli_id}:menu"),
        ]
    ]
    if abertos:
        botoes.append([InlineKeyboardButton("📲 Posição consolidada (WhatsApp)", callback_data=f"zapc:{cli_id}:d")])
    for c in cons[:8]:
        botoes.append(
            [InlineKeyboardButton(truncar(f"{icone_situacao(c['calc'])} #{c['id']} · {fmt_brl(c['calc']['saldo_devedor'])}"), callback_data=f"fc:{c['id']}")]
        )
    botoes.append([InlineKeyboardButton("⬅️ Menu", callback_data="menu")])
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes), editar=editar)


async def mostrar_extrato(update: Update, cid: int, editar: bool = True) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return
    calc = c["calc"]
    linhas = [
        f"<b>📄 Extrato — #{c['id']} {esc(c['cliente_nome'])}</b>",
        f"<i>Inicial: {fmt_brl(c['valor_inicial'])} · Juros: {fmt_brl(calc['total_juros_capitalizados'])} · Pago: {fmt_brl(calc['total_pago'])}</i>\n",
    ]
    evs = calc["extrato"][-15:]
    if not evs:
        linhas.append("Sem movimentações até hoje.")
    else:
        if len(calc["extrato"]) > 15:
            linhas.append(f"<i>(Últimas 15 de {len(calc['extrato'])} movimentações)</i>")
        for e in evs:
            linhas.append(
                f"• {e['data'].strftime('%d/%m/%Y')} | <b>{esc(e['evento'])}</b>: {fmt_brl(e['valor'])} "
                f"(saldo {fmt_brl(e['saldo_apos'])})"
            )
    linhas.append(f"\n<b>Saldo atual: {fmt_brl(calc['saldo_devedor'])}</b>")
    botoes = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📲 Enviar resumo no WhatsApp", callback_data=f"extz:{cid}:d")],
            [InlineKeyboardButton("⬅️ Voltar à ficha", callback_data=f"fc:{cid}")],
        ]
    )
    await _editar_ou_enviar(update, "\n".join(linhas), botoes, editar=editar)


async def mostrar_simulacao(update: Update, cid: int, dias: int, editar: bool = True) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return
    dt_sim = max(c["data_inicio"], hoje + timedelta(days=dias))
    dias_reais = (dt_sim - hoje).days
    sinal_dias = f"+{dias_reais}" if dias_reais >= 0 else str(dias_reais)
    calc_hoje = c["calc"]
    calc_sim = calcular_evolucao_saldo(
        valor_inicial=c["valor_inicial"],
        taxa_percentual=c["taxa_juros"],
        data_inicio=c["data_inicio"],
        periodicidade=c["periodicidade"],
        pagamentos=c["pagamentos"],
        data_referencia=dt_sim,
        ajustes=c["ajustes"],
    )
    diff = calc_sim["saldo_devedor"] - calc_hoje["saldo_devedor"]
    texto = (
        f"<b>🧮 Simulação — #{c['id']} {esc(c['cliente_nome'])}</b>\n"
        f"Se pagar em <b>{dt_sim.strftime('%d/%m/%Y')}</b> ({sinal_dias} dia(s)):\n\n"
        f"• Saldo hoje ({hoje.strftime('%d/%m/%Y')}): {fmt_brl(calc_hoje['saldo_devedor'])}\n"
        f"• Saldo projetado: <b>{fmt_brl(calc_sim['saldo_devedor'])}</b>\n"
        f"• Diferença (juros do período): {fmt_brl(diff)}\n"
        f"• Juros totais acumulados até lá: {fmt_brl(calc_sim['total_juros_capitalizados'])}"
    )
    botoes = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("+7d", callback_data=f"sim:{cid}:7"),
                InlineKeyboardButton("+15d", callback_data=f"sim:{cid}:15"),
                InlineKeyboardButton("+30d", callback_data=f"sim:{cid}:30"),
                InlineKeyboardButton("+60d", callback_data=f"sim:{cid}:60"),
            ],
            [InlineKeyboardButton("📅 Outra data", callback_data=f"simc:{cid}")],
            [InlineKeyboardButton("⬅️ Voltar à ficha", callback_data=f"fc:{cid}")],
        ]
    )
    await _editar_ou_enviar(update, texto, botoes, editar=editar)


async def enviar_msg_cobranca_whatsapp(
    update: Update,
    cid: int,
    modelo: str = "pad",
    pix_arg: str = "d",
    editar: bool = True,
) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return
    if modelo not in ("pad", "pre", "atr"):
        modelo = "pad"
    chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
    chave_sel, pix_state = _resolver_selecao_pix(pix_arg, c, chaves_ativas)
    pix_id_ativo = chave_sel["id"] if chave_sel else 0
    calc = c["calc"]
    msg = gerar_msg_cobranca(
        nome_cliente=c["cliente_nome"],
        situacao=calc["situacao"],
        data_cobranca=calc["data_cobranca"],
        valor_cobranca=calc["valor_cobranca"],
        saldo_devedor=calc["saldo_devedor"],
        modelo=modelo,
        dias_atraso=calc["dias_atraso"],
        chave_pix=chave_sel,
    )
    rot_mod = {"pad": "Padrão", "pre": "Pré-vencimento", "atr": "Atraso"}.get(modelo, "Padrão")
    texto = (
        f"<b>📲 Mensagem de Cobrança ({rot_mod})</b>\n"
        f"🔑 <b>Pix na mensagem:</b> {_rotulo_pix_status(chave_sel, chaves_ativas)}\n"
        f"<i>Toque no texto para copiar, escolha modelo/chave Pix abaixo ou abra o WhatsApp:</i>\n\n"
        f"<pre>{esc(msg)}</pre>"
    )
    linhas_btn = []
    btn_wa = botao_whatsapp(c["cliente_telefone"], msg)
    if btn_wa:
        linhas_btn.append([btn_wa])
    else:
        texto += "\n<i>(Mensagem longa demais para link direto do WhatsApp — toque no texto acima para copiar.)</i>"
    linhas_btn.append(
        [
            InlineKeyboardButton("Padrão" if modelo != "pad" else "[Padrão]", callback_data=f"zap:{cid}:pad:{pix_state}"),
            InlineKeyboardButton("Pré-venc." if modelo != "pre" else "[Pré-venc.]", callback_data=f"zap:{cid}:pre:{pix_state}"),
            InlineKeyboardButton("Atraso" if modelo != "atr" else "[Atraso]", callback_data=f"zap:{cid}:atr:{pix_state}"),
        ]
    )
    linhas_btn.extend(_botoes_seletor_pix(chaves_ativas, pix_id_ativo, f"zap:{cid}:{modelo}"))
    linhas_btn.append([InlineKeyboardButton("⬅️ Voltar à ficha", callback_data=f"fc:{cid}")])
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(linhas_btn), editar=editar)


async def enviar_msg_extrato_whatsapp(
    update: Update,
    cid: int,
    pix_arg: str = "d",
    editar: bool = True,
) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, "Contrato não encontrado.", editar=editar)
        return
    quitado = c["calc"]["situacao"] == "quitado"
    chaves_ativas = [] if quitado else _carregar_chaves_pix(somente_ativas=True)
    if quitado:
        chave_sel, pix_id_ativo = None, 0
    else:
        chave_sel, _ = _resolver_selecao_pix(pix_arg, c, chaves_ativas)
        pix_id_ativo = chave_sel["id"] if chave_sel else 0
    msg = gerar_msg_extrato(c["cliente_nome"], hoje, c, c["calc"], chave_pix=chave_sel)
    linha_pix = (
        ""
        if quitado
        else f"🔑 <b>Pix na mensagem:</b> {_rotulo_pix_status(chave_sel, chaves_ativas)}\n"
    )
    texto = (
        f"<b>📲 Resumo do extrato (WhatsApp)</b>\n"
        f"{linha_pix}"
        f"<i>Toque no texto para copiar ou use os botões abaixo:</i>\n\n"
        f"<pre>{esc(msg)}</pre>"
    )
    btns = []
    btn_wa = botao_whatsapp(c["cliente_telefone"], msg)
    if btn_wa:
        btns.append([btn_wa])
    else:
        texto += "\n<i>(Mensagem longa demais para link direto do WhatsApp — toque no texto acima para copiar.)</i>"
    if not quitado:
        btns.extend(_botoes_seletor_pix(chaves_ativas, pix_id_ativo, f"extz:{cid}"))
    btns.append([InlineKeyboardButton("⬅️ Voltar", callback_data=f"ext:{cid}")])
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(btns), editar=editar)


async def enviar_msg_consolidada_whatsapp(
    update: Update,
    cli_id: int,
    pix_arg: str = "d",
    editar: bool = True,
) -> None:
    hoje = hoje_brasil()
    clientes, contratos, _, _ = _carregar_carteira(hoje)
    cli = next((x for x in clientes if x["id"] == cli_id), None)
    abertos = [c for c in contratos if c["cliente_id"] == cli_id and c["calc"]["situacao"] != "quitado"]
    if not cli or not abertos:
        await _editar_ou_enviar(update, "Cliente sem contratos em aberto.", editar=editar)
        return
    chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
    chave_sel, _ = _resolver_selecao_pix(pix_arg, None, chaves_ativas)
    pix_id_ativo = chave_sel["id"] if chave_sel else 0
    msg = gerar_msg_consolidada(cli["nome"], hoje, abertos, chave_pix=chave_sel)
    texto = (
        f"<b>📲 Posição consolidada ({esc(cli['nome'])})</b>\n"
        f"🔑 <b>Pix na mensagem:</b> {_rotulo_pix_status(chave_sel, chaves_ativas)}\n"
        f"<i>Toque no texto para copiar ou use os botões abaixo:</i>\n\n"
        f"<pre>{esc(msg)}</pre>"
    )
    btns = []
    btn_wa = botao_whatsapp(cli["telefone"], msg)
    if btn_wa:
        btns.append([btn_wa])
    else:
        texto += "\n<i>(Mensagem longa demais para link direto do WhatsApp — toque no texto acima para copiar.)</i>"
    btns.extend(_botoes_seletor_pix(chaves_ativas, pix_id_ativo, f"zapc:{cli_id}"))
    btns.append([InlineKeyboardButton("⬅️ Voltar ao cliente", callback_data=f"fcl:{cli_id}")])
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(btns), editar=editar)


async def mostrar_menu_pix_contrato(update: Update, cid: int, editar: bool = True) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return
    chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
    atual_id = c.get("chave_pix_id") or 0
    pix_padrao = _resolver_chave_pix_contrato(None, chaves_ativas)
    rot_pad = f" ({esc(pix_padrao['apelido'])})" if pix_padrao else " (nenhuma ativa)"
    botoes = [
        [
            InlineKeyboardButton(
                "[⭐ Usar padrão do sistema]" if atual_id == 0 else "⭐ Usar padrão do sistema",
                callback_data=f"conpix:{cid}:0",
            )
        ]
    ]
    for k in chaves_ativas:
        rot_tp = ROTULOS_TIPO_PIX.get(k["tipo"], k["tipo"])
        base = truncar(f"🔑 {k['apelido']} ({rot_tp})", 42)
        rot = f"[{base}]" if k["id"] == atual_id else base
        botoes.append([InlineKeyboardButton(rot, callback_data=f"conpix:{cid}:{k['id']}")])
    if not chaves_ativas:
        botoes.append([InlineKeyboardButton("➕ Cadastrar chave Pix", callback_data="pix:add")])
    botoes.append([InlineKeyboardButton("⬅️ Voltar à ficha", callback_data=f"fc:{cid}")])
    texto = (
        f"<b>🔑 Pix do Contrato #{cid} ({esc(c['cliente_nome'])})</b>\n"
        f"Escolha qual chave Pix virá pré-selecionada nas mensagens desse contrato:\n"
        f"<i>Padrão atual do sistema:{rot_pad}</i>"
    )
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes), editar=editar)


async def mostrar_chaves_pix_menu(update: Update, editar: bool = True) -> None:
    chaves = _carregar_chaves_pix(somente_ativas=False)
    vinculos = _contar_vinculos_pix()
    linhas = ["<b>🔑 Chaves Pix</b>"]
    botoes = []
    if not chaves:
        linhas.append("\nNenhuma chave Pix cadastrada ainda.")
    else:
        ativas = sum(1 for k in chaves if k["ativa"])
        pad = next((k for k in chaves if k["padrao"] and k["ativa"]), None)
        linhas.append(
            f"<i>{len(chaves)} cadastrada(s) · {ativas} ativa(s)"
            + (f" · Padrão: {esc(pad['apelido'])}" if pad else "")
            + "</i>\n"
        )
        for k in chaves:
            icone = "⭐" if (k["padrao"] and k["ativa"]) else ("🟢" if k["ativa"] else "⚪")
            rot_tp = ROTULOS_TIPO_PIX.get(k["tipo"], k["tipo"])
            qtd = vinculos.get(k["id"], 0)
            vinc_txt = f" · {qtd} contrato(s)" if qtd else ""
            linhas.append(
                f"{icone} <b>{esc(k['apelido'])}</b> ({esc(rot_tp)}){vinc_txt}\n"
                f"   <code>{esc(k['chave'])}</code>"
            )
            botoes.append(
                [
                    InlineKeyboardButton(
                        truncar(f"{icone} {k['apelido']} · {rot_tp}", 44),
                        callback_data=f"pix:ver:{k['id']}",
                    )
                ]
            )
    botoes.append([InlineKeyboardButton("➕ Nova chave Pix", callback_data="pix:add")])
    botoes.append([InlineKeyboardButton("⬅️ Menu", callback_data="menu")])
    await _editar_ou_enviar(update, "\n".join(linhas), InlineKeyboardMarkup(botoes), editar=editar)


async def mostrar_ficha_chave_pix(update: Update, kid: int, editar: bool = True) -> None:
    k = _buscar_chave_pix_dict(kid)
    if not k:
        await _editar_ou_enviar(update, "Chave Pix não encontrada.", editar=editar)
        return
    vinculos = _contar_vinculos_pix()
    qtd = vinculos.get(kid, 0)
    rot_tp = ROTULOS_TIPO_PIX.get(k["tipo"], k["tipo"])
    status = "Ativa" if k["ativa"] else "Inativa"
    if k["padrao"] and k["ativa"]:
        status += " · ⭐ Padrão"
    texto = (
        f"<b>🔑 {esc(k['apelido'])}</b>\n"
        f"• <b>Status:</b> {status}\n"
        f"• <b>Tipo:</b> {esc(rot_tp)}\n"
        f"• <b>Chave:</b> <code>{esc(k['chave'])}</code>\n"
        f"• <b>Favorecido:</b> {esc(k['titular'])}\n"
        f"• <b>Banco:</b> {esc(k['banco'] or '—')}\n"
        f"• <b>Contratos vinculados:</b> {qtd}"
    )
    botoes = []
    linha1 = []
    if not (k["padrao"] and k["ativa"]):
        linha1.append(InlineKeyboardButton("⭐ Definir padrão", callback_data=f"pix:pad:{kid}"))
    linha1.append(
        InlineKeyboardButton(
            "Desativar" if k["ativa"] else "Reativar",
            callback_data=f"pix:tog:{kid}",
        )
    )
    botoes.append(linha1)
    botoes.append(
        [
            InlineKeyboardButton("✏️ Editar", callback_data=f"pix:ed:{kid}:menu"),
            InlineKeyboardButton("🗑️ Excluir", callback_data=f"pix:del:{kid}"),
        ]
    )
    botoes.append([InlineKeyboardButton("⬅️ Chaves Pix", callback_data="pix:menu")])
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(botoes), editar=editar)


# ------------------------------------------------------------------------------
# Confirmações de escrita (Pagamento, Ajuste, Estorno, Novo Cliente/Contrato)
# ------------------------------------------------------------------------------
async def pedir_confirmacao_pagamento(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cid: int,
    valor: Decimal,
    data_pag: date,
    obs: str,
    editar: bool = False,
) -> None:
    hoje = hoje_brasil()
    c = _buscar_contrato_dict(cid, hoje)
    if not c:
        await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=editar)
        return
    valor_ok = arredondar(valor)
    obs_ok = (obs or "Lançado via Telegram").strip()
    tok = _guardar_pendencia(
        context,
        {
            "tipo": "pag",
            "cid": cid,
            "valor": str(valor_ok),
            "data": data_pag.isoformat(),
            "obs": obs_ok,
        },
    )
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirmar pagamento", callback_data=f"ok:{tok}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{tok}"),
            ]
        ]
    )
    texto = (
        f"<b>Confirmar baixa?</b>\n\n"
        f"• Contrato: <b>#{cid} — {esc(c['cliente_nome'])}</b>\n"
        f"• Valor: <b>{fmt_brl(valor_ok)}</b>\n"
        f"• Data: {data_pag.strftime('%d/%m/%Y')}\n"
        f"• Obs.: {esc(obs_ok)}\n"
        f"<i>Saldo antes da baixa: {fmt_brl(c['calc']['saldo_devedor'])}</i>"
    )
    await _editar_ou_enviar(update, texto, teclado, editar=editar)


async def pedir_confirmacao_ajuste(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cid: int,
    tipo: str,
    valor: Decimal,
    data_aj: date,
    motivo: str,
) -> None:
    c = _buscar_contrato_dict(cid, hoje_brasil())
    if not c:
        await update.effective_chat.send_message(f"Contrato #{cid} não encontrado.")
        return
    valor_ok = arredondar(valor)
    mot_ok = (motivo or ("Desconto via Telegram" if tipo == "desconto" else "Acréscimo via Telegram")).strip()
    tok = _guardar_pendencia(
        context,
        {
            "tipo": "ajuste",
            "cid": cid,
            "aj_tipo": tipo,
            "valor": str(valor_ok),
            "data": data_aj.isoformat(),
            "motivo": mot_ok,
        },
    )
    sinal = "-" if tipo == "desconto" else "+"
    nome_tp = "Desconto" if tipo == "desconto" else "Acréscimo"
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"✅ Confirmar {nome_tp}", callback_data=f"ok:{tok}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{tok}"),
            ]
        ]
    )
    await update.effective_chat.send_message(
        f"<b>Confirmar ajuste de saldo?</b>\n\n"
        f"• Contrato: <b>#{cid} — {esc(c['cliente_nome'])}</b>\n"
        f"• Tipo: <b>{nome_tp} ({sinal})</b>\n"
        f"• Valor: <b>{fmt_brl(valor_ok)}</b>\n"
        f"• Data: {data_aj.strftime('%d/%m/%Y')}\n"
        f"• Motivo: {esc(mot_ok)}",
        reply_markup=teclado,
        parse_mode="HTML",
    )


async def confirmar_pendencia(update: Update, context: ContextTypes.DEFAULT_TYPE, tok: str) -> None:
    pend = context.user_data.get("pend", {})
    dados = pend.pop(tok, None)
    if not dados:
        await _editar_ou_enviar(
            update,
            "⏳ Essa confirmação expirou (o servidor pode ter reiniciado). Envie a ação novamente.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu")]]),
            editar=True,
        )
        return

    hoje = hoje_brasil()
    tp = dados["tipo"]

    if tp == "pag":
        cid = dados["cid"]
        valor = Decimal(dados["valor"])
        dt_pag = date.fromisoformat(dados["data"])
        obs = dados["obs"]
        with SessionLocal() as db:
            existe = db.query(Contrato.id).filter(Contrato.id == cid).first()
            if not existe:
                await _editar_ou_enviar(update, f"Contrato #{cid} não existe mais.", editar=True)
                return
            db.add(Pagamento(contrato_id=cid, data_pagamento=dt_pag, valor=valor, observacao=obs))
            db.commit()

        c = _buscar_contrato_dict(cid, max(hoje, dt_pag))
        await _editar_ou_enviar(
            update,
            f"✅ <b>Pagamento registrado!</b>\n"
            f"Contrato #{cid} ({esc(c['cliente_nome'])}) · {fmt_brl(valor)} em {dt_pag.strftime('%d/%m/%Y')}\n"
            f"Novo saldo: <b>{fmt_brl(c['calc']['saldo_devedor'])}</b>",
            InlineKeyboardMarkup([[InlineKeyboardButton("📄 Abrir ficha", callback_data=f"fc:{cid}")]]),
            editar=True,
        )
        msg_comp = gerar_msg_comprovante(
            nome_cliente=c["cliente_nome"],
            valor_pago=valor,
            data_pagamento=dt_pag,
            saldo_atualizado=c["calc"]["saldo_devedor"],
            proximo_vencimento=c["calc"]["data_cobranca"],
            juro_proximo=c["calc"]["valor_cobranca"],
        )
        btns = []
        btn_wa = botao_whatsapp(c["cliente_telefone"], msg_comp, "📲 Enviar comprovante no WhatsApp")
        if btn_wa:
            btns.append([btn_wa])
        await update.effective_chat.send_message(
            f"<b>🧾 Comprovante pronto para enviar:</b>\n<pre>{esc(msg_comp)}</pre>",
            reply_markup=InlineKeyboardMarkup(btns) if btns else None,
            parse_mode="HTML",
        )
        return

    if tp == "ajuste":
        cid = dados["cid"]
        valor = Decimal(dados["valor"])
        dt_aj = date.fromisoformat(dados["data"])
        with SessionLocal() as db:
            existe = db.query(Contrato.id).filter(Contrato.id == cid).first()
            if not existe:
                await _editar_ou_enviar(update, f"Contrato #{cid} não existe mais.", editar=True)
                return
            db.add(
                AjusteSaldo(
                    contrato_id=cid,
                    data_ajuste=dt_aj,
                    tipo=dados["aj_tipo"],
                    valor=valor,
                    motivo=dados["motivo"],
                )
            )
            db.commit()
        c = _buscar_contrato_dict(cid, hoje)
        sinal = "-" if dados["aj_tipo"] == "desconto" else "+"
        await _editar_ou_enviar(
            update,
            f"✅ <b>Ajuste aplicado!</b> ({sinal}{fmt_brl(valor)})\n"
            f"Contrato #{cid} · Novo saldo: <b>{fmt_brl(c['calc']['saldo_devedor'])}</b>",
            InlineKeyboardMarkup([[InlineKeyboardButton("📄 Abrir ficha", callback_data=f"fc:{cid}")]]),
            editar=True,
        )
        return

    if tp == "novo_cli":
        doc_dig = somente_digitos(dados.get("cpf_cnpj") or "")
        with SessionLocal() as db:
            if doc_dig:
                for ex in db.query(Cliente).all():
                    if somente_digitos(ex.cpf_cnpj) == doc_dig:
                        await _editar_ou_enviar(
                            update,
                            f"⚠️ Já existe cliente com esse CPF/CNPJ: <b>{esc(ex.nome)}</b>.",
                            InlineKeyboardMarkup([[InlineKeyboardButton("👤 Ver ficha", callback_data=f"fcl:{ex.id}")]]),
                            editar=True,
                        )
                        return
            novo = Cliente(
                nome=dados["nome"],
                telefone=dados.get("telefone") or None,
                cidade=dados.get("cidade") or None,
                rua=dados.get("rua") or None,
                cpf_cnpj=dados.get("cpf_cnpj") or None,
            )
            db.add(novo)
            db.commit()
            db.refresh(novo)
            nid, nnome = novo.id, novo.nome

        await _editar_ou_enviar(
            update,
            f"✅ Cliente <b>{esc(nnome)}</b> cadastrado!",
            InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("➕ Criar contrato para ele", callback_data=f"ncon:{nid}")],
                    [InlineKeyboardButton("👤 Ver ficha", callback_data=f"fcl:{nid}")],
                ]
            ),
            editar=True,
        )
        return

    if tp == "nova_pix":
        tipo_pix = dados["tipo_pix"]
        chave_norm = normalizar_chave_pix(tipo_pix, dados["chave"])
        ok_pix, erro_pix = validar_chave_pix(tipo_pix, chave_norm)
        if not ok_pix:
            await _editar_ou_enviar(update, f"⚠️ {esc(erro_pix)}", editar=True)
            return
        with SessionLocal() as db:
            dup = (
                db.query(ChavePix)
                .filter(ChavePix.tipo == tipo_pix, ChavePix.chave == chave_norm)
                .first()
            )
            if dup:
                await _editar_ou_enviar(
                    update,
                    f"⚠️ Essa chave já está cadastrada como <b>{esc(dup.apelido)}</b>.",
                    InlineKeyboardMarkup([[InlineKeyboardButton("🔑 Ver chave", callback_data=f"pix:ver:{dup.id}")]]),
                    editar=True,
                )
                return
            tem_ativa = db.query(ChavePix.id).filter(ChavePix.ativa.is_(True)).first() is not None
            marcar_padrao = bool(dados.get("padrao")) or (not tem_ativa)
            if marcar_padrao:
                db.query(ChavePix).update({ChavePix.padrao: False})
            nova = ChavePix(
                apelido=dados["apelido"].strip(),
                tipo=tipo_pix,
                chave=chave_norm,
                titular=dados["titular"].strip(),
                banco=(dados.get("banco") or "").strip() or None,
                padrao=marcar_padrao,
                ativa=True,
            )
            db.add(nova)
            db.commit()
            db.refresh(nova)
            nid, napel = nova.id, nova.apelido
        await _editar_ou_enviar(
            update,
            f"✅ Chave Pix <b>{esc(napel)}</b> cadastrada!",
            InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("🔑 Ver chave", callback_data=f"pix:ver:{nid}")],
                    [InlineKeyboardButton("📋 Todas as chaves", callback_data="pix:menu")],
                ]
            ),
            editar=True,
        )
        return

    if tp == "novo_con":
        cli_id = dados["cli_id"]
        val_dec = Decimal(dados["valor"])
        taxa_dec = Decimal(dados["taxa"])
        dt_ini = date.fromisoformat(dados["data_inicio"])
        per = dados["periodicidade"]
        desc = dados.get("descricao") or None
        chave_pix_id = dados.get("chave_pix_id")
        with SessionLocal() as db:
            cli = db.query(Cliente).filter(Cliente.id == cli_id).first()
            if not cli:
                await _editar_ou_enviar(update, "Cliente não encontrado.", editar=True)
                return
            if chave_pix_id is not None:
                existe_pix = db.query(ChavePix.id).filter(ChavePix.id == int(chave_pix_id)).first()
                if not existe_pix:
                    chave_pix_id = None
            novo = Contrato(
                cliente_id=cli_id,
                chave_pix_id=int(chave_pix_id) if chave_pix_id is not None else None,
                descricao=desc,
                data_inicio=dt_ini,
                valor_inicial=val_dec,
                taxa_juros=taxa_dec,
                periodicidade=per,
            )
            db.add(novo)
            db.commit()
            db.refresh(novo)
            nid = novo.id
            cli_nome = cli.nome
            cli_tel = cli.telefone or ""

        prev = calcular_evolucao_saldo(
            valor_inicial=val_dec,
            taxa_percentual=taxa_dec,
            data_inicio=dt_ini,
            periodicidade=per,
            pagamentos=[],
            data_referencia=dt_ini,
            ajustes=[],
        )
        msg_ok = gerar_msg_novo_contrato(
            nome_cliente=cli_nome,
            valor_inicial=val_dec,
            taxa_percentual=taxa_dec,
            periodicidade=per,
            data_inicio=dt_ini,
            primeiro_vencimento=prev["proxima_capitalizacao"],
            juro_primeiro_periodo=prev["juro_proximo_periodo"],
            descricao=desc or "",
        )
        await _editar_ou_enviar(
            update,
            f"✅ <b>Contrato #{nid} registrado!</b> ({esc(cli_nome)} · {fmt_brl(val_dec)})",
            InlineKeyboardMarkup([[InlineKeyboardButton("📄 Abrir ficha", callback_data=f"fc:{nid}")]]),
            editar=True,
        )
        btns = []
        btn_wa = botao_whatsapp(cli_tel, msg_ok, "📲 Enviar confirmação no WhatsApp")
        if btn_wa:
            btns.append([btn_wa])
        await update.effective_chat.send_message(
            f"<b>📲 Mensagem pronta para enviar ao cliente:</b>\n<pre>{esc(msg_ok)}</pre>",
            reply_markup=InlineKeyboardMarkup(btns) if btns else None,
            parse_mode="HTML",
        )


# ------------------------------------------------------------------------------
# Fluxos guiados (Novo Cliente, Novo Contrato, Outro Valor, Ajuste, Edição)
# ------------------------------------------------------------------------------
async def iniciar_novo_cliente(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["fluxo"] = {"tipo": "ncli", "etapa": "nome", "dados": {}}
    await update.effective_chat.send_message(
        "<b>👤 Novo Cliente (1/5)</b>\nDigite o <b>nome completo</b>:",
        reply_markup=_teclado_cancelar(False),
        parse_mode="HTML",
    )


async def iniciar_novo_contrato(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cli_id: int | None,
) -> None:
    if cli_id:
        cli = _buscar_cliente_dict(cli_id)
        if not cli:
            await update.effective_chat.send_message("Cliente não encontrado.")
            return
        context.user_data["fluxo"] = {
            "tipo": "ncon",
            "etapa": "valor",
            "dados": {"cli_id": cli["id"], "cli_nome": cli["nome"], "cli_tel": cli["telefone"]},
        }
        await update.effective_chat.send_message(
            f"<b>➕ Novo Contrato — {esc(cli['nome'])} (1/5)</b>\n"
            "Digite o <b>valor liberado</b> (ex.: <code>2000</code> ou <code>1.500,00</code>):",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    with SessionLocal() as db:
        clis = db.query(Cliente).order_by(Cliente.id.desc()).limit(8).all()
        recentes = [(x.id, x.nome, x.cidade or "") for x in clis]
    if not recentes:
        await update.effective_chat.send_message(
            "Nenhum cliente cadastrado ainda. Cadastre um cliente primeiro:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👤 Novo Cliente", callback_data="ncli")]]),
        )
        return

    context.user_data["fluxo"] = {"tipo": "ncon", "etapa": "escolher_cli", "dados": {}}
    botoes = [
        [InlineKeyboardButton(truncar(f"{nm}" + (f" · {cd}" if cd else "")), callback_data=f"ncon:{cid}")]
        for cid, nm, cd in recentes
    ]
    botoes.append([InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")])
    await update.effective_chat.send_message(
        "<b>➕ Novo Contrato</b>\nEscolha um cliente recente abaixo <b>ou digite parte do nome</b> para pesquisar:",
        reply_markup=InlineKeyboardMarkup(botoes),
        parse_mode="HTML",
    )


async def _pedir_resumo_novo_cliente(update: Update, context: ContextTypes.DEFAULT_TYPE, d: dict) -> None:
    context.user_data.pop("fluxo", None)
    tok = _guardar_pendencia(context, {"tipo": "novo_cli", **d})
    texto = (
        "<b>Confirmar cadastro do cliente?</b>\n\n"
        f"• Nome: <b>{esc(d['nome'])}</b>\n"
        f"• Telefone: {esc(d.get('telefone') or '—')}\n"
        f"• Cidade: {esc(d.get('cidade') or '—')}\n"
        f"• Rua: {esc(d.get('rua') or '—')}\n"
        f"• CPF/CNPJ: {esc(d.get('cpf_cnpj') or '—')}"
    )
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirmar cadastro", callback_data=f"ok:{tok}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{tok}"),
            ]
        ]
    )
    await update.effective_chat.send_message(texto, reply_markup=teclado, parse_mode="HTML")


async def iniciar_nova_chave_pix(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["fluxo"] = {"tipo": "npix", "etapa": "apelido", "dados": {}}
    await update.effective_chat.send_message(
        "<b>🔑 Nova Chave Pix (1/5)</b>\nDigite um <b>apelido</b> para identificar a chave (ex.: <code>Itaú Principal</code>):",
        reply_markup=_teclado_cancelar(False),
        parse_mode="HTML",
    )


def _teclado_tipos_pix(prefixo_cb: str) -> InlineKeyboardMarkup:
    botoes = []
    par = []
    for idx, tp in enumerate(TIPOS_CHAVE_PIX):
        par.append(InlineKeyboardButton(ROTULOS_TIPO_PIX[tp], callback_data=f"{prefixo_cb}:{idx}"))
        if len(par) == 2:
            botoes.append(par)
            par = []
    if par:
        botoes.append(par)
    botoes.append([InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")])
    return InlineKeyboardMarkup(botoes)


async def _pedir_resumo_nova_pix(update: Update, context: ContextTypes.DEFAULT_TYPE, d: dict) -> None:
    context.user_data.pop("fluxo", None)
    rot_tp = ROTULOS_TIPO_PIX.get(d["tipo_pix"], d["tipo_pix"])
    tok = _guardar_pendencia(context, {"tipo": "nova_pix", **d})
    texto = (
        "<b>Confirmar cadastro da chave Pix?</b>\n\n"
        f"• Apelido: <b>{esc(d['apelido'])}</b>\n"
        f"• Tipo: {esc(rot_tp)}\n"
        f"• Chave: <code>{esc(d['chave'])}</code>\n"
        f"• Favorecido: {esc(d['titular'])}\n"
        f"• Banco: {esc(d.get('banco') or '—')}\n"
        f"• Padrão das cobranças: <b>{'Sim' if d.get('padrao') else 'Não'}</b>"
    )
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirmar chave", callback_data=f"ok:{tok}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{tok}"),
            ]
        ]
    )
    await update.effective_chat.send_message(texto, reply_markup=teclado, parse_mode="HTML")


async def _render_resumo_novo_contrato(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    tok: str,
    editar: bool = False,
) -> None:
    d = context.user_data.get("pend", {}).get(tok)
    if not d:
        await _editar_ou_enviar(
            update,
            "⏳ Essa confirmação expirou. Inicie o novo contrato novamente.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu")]]),
            editar=editar,
        )
        return
    val_dec = Decimal(d["valor"])
    taxa_dec = Decimal(d["taxa"])
    dt_ini = date.fromisoformat(d["data_inicio"])
    per = d["periodicidade"]
    desc = d.get("descricao") or ""
    prev = calcular_evolucao_saldo(
        valor_inicial=val_dec,
        taxa_percentual=taxa_dec,
        data_inicio=dt_ini,
        periodicidade=per,
        pagamentos=[],
        data_referencia=dt_ini,
        ajustes=[],
    )
    d2 = avancar_data(dt_ini, per, 2).strftime("%d/%m/%Y")
    chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
    chave_pix_id = d.get("chave_pix_id") or 0
    chave_esc = next((k for k in chaves_ativas if k["id"] == chave_pix_id), None)
    if chave_pix_id and not chave_esc:
        d["chave_pix_id"] = None
        chave_pix_id = 0
    chave_pad = _resolver_chave_pix_contrato(None, chaves_ativas)
    if chave_esc:
        pix_txt = f"{esc(chave_esc['apelido'])} ({esc(ROTULOS_TIPO_PIX.get(chave_esc['tipo'], chave_esc['tipo']))})"
    elif chave_pad:
        pix_txt = f"Padrão do sistema ({esc(chave_pad['apelido'])})"
    else:
        pix_txt = "Nenhuma chave ativa"

    texto = (
        "<b>Confirmar novo contrato?</b>\n\n"
        f"• Cliente: <b>{esc(d['cli_nome'])}</b>\n"
        + (f"• Referência: {esc(desc)}\n" if desc else "")
        + f"• Valor liberado: <b>{fmt_brl(val_dec)}</b>\n"
        f"• Início: {dt_ini.strftime('%d/%m/%Y')}\n"
        f"• Taxa: {fmt_taxa(taxa_dec)} ({per})\n"
        f"• 1º vencimento: <b>{prev['proxima_capitalizacao'].strftime('%d/%m/%Y')}</b> "
        f"(juro: {fmt_brl(prev['juro_proximo_periodo'])})\n"
        f"• 2º vencimento: {d2}\n"
        f"• Chave Pix: {pix_txt}"
    )
    linhas_btn = []
    if chaves_ativas:
        opcoes = [
            (
                "[⭐ Padrão]" if chave_pix_id == 0 else "⭐ Padrão",
                f"ncpix:{tok}:0",
            )
        ]
        for k in chaves_ativas:
            base = truncar(f"🔑 {k['apelido']}", 22)
            opcoes.append((f"[{base}]" if k["id"] == chave_pix_id else base, f"ncpix:{tok}:{k['id']}"))
        par = []
        for rot, cb in opcoes:
            par.append(InlineKeyboardButton(rot, callback_data=cb))
            if len(par) == 2:
                linhas_btn.append(par)
                par = []
        if par:
            linhas_btn.append(par)
    linhas_btn.append(
        [
            InlineKeyboardButton("✅ Confirmar contrato", callback_data=f"ok:{tok}"),
            InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{tok}"),
        ]
    )
    await _editar_ou_enviar(update, texto, InlineKeyboardMarkup(linhas_btn), editar=editar)


async def _pedir_resumo_novo_contrato(update: Update, context: ContextTypes.DEFAULT_TYPE, d: dict) -> None:
    context.user_data.pop("fluxo", None)
    tok = _guardar_pendencia(context, {"tipo": "novo_con", "chave_pix_id": None, **d})
    await _render_resumo_novo_contrato(update, context, tok, editar=False)


async def _avancar_fluxo_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fluxo = context.user_data.get("fluxo")
    if not fluxo:
        await _editar_ou_enviar(update, "Nenhum cadastro em andamento.", editar=True)
        return
    tp = fluxo["tipo"]
    et = fluxo.get("etapa")
    d = fluxo.get("dados", {})

    if tp == "ncli":
        if et == "tel":
            fluxo["etapa"] = "cidade"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (3/5)</b>\nDigite a <b>cidade</b>:",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "cidade":
            fluxo["etapa"] = "rua"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (4/5)</b>\nDigite a <b>rua</b> (e número, se quiser):",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "rua":
            fluxo["etapa"] = "doc"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (5/5)</b>\nDigite o <b>CPF/CNPJ</b>:",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "doc":
            await _pedir_resumo_novo_cliente(update, context, d)
        return

    if tp == "ncon" and et == "desc":
        d["descricao"] = ""
        await _pedir_resumo_novo_contrato(update, context, d)
        return

    if tp == "npix" and et == "banco":
        d["banco"] = ""
        chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
        if not chaves_ativas:
            d["padrao"] = True
            await _pedir_resumo_nova_pix(update, context, d)
            return
        fluxo["etapa"] = "padrao"
        await update.effective_chat.send_message(
            "<b>🔑 Nova Chave Pix — Padrão</b>\nDefinir como <b>chave padrão</b> das cobranças?",
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("⭐ Sim, padrão", callback_data="pixnp:1"),
                        InlineKeyboardButton("Não", callback_data="pixnp:0"),
                    ],
                    [InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")],
                ]
            ),
            parse_mode="HTML",
        )
        return

    if tp == "edpix":
        kid = fluxo["kid"]
        campo = fluxo["campo"]
        if campo == "banco":
            with SessionLocal() as db:
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    obj.banco = None
                    db.commit()
            context.user_data.pop("fluxo", None)
            await update.effective_chat.send_message("✅ Banco removido da chave Pix.")
            await mostrar_ficha_chave_pix(update, kid, editar=False)
        return

    if tp == "edcli":
        campo = fluxo["campo"]
        cli_id = fluxo["cli_id"]
        if campo != "nome":
            with SessionLocal() as db:
                obj = db.query(Cliente).filter(Cliente.id == cli_id).first()
                if obj:
                    setattr(obj, campo, None)
                    db.commit()
            context.user_data.pop("fluxo", None)
            await update.effective_chat.send_message("✅ Campo limpo.")
            await mostrar_ficha_cliente(update, cli_id, editar=False)


async def _processar_fluxo(update: Update, context: ContextTypes.DEFAULT_TYPE, fluxo: dict, texto: str) -> None:
    hoje = hoje_brasil()
    tp = fluxo["tipo"]

    if tp == "buscar":
        context.user_data.pop("fluxo", None)
        await executar_busca(update, texto)
        return

    if tp == "pgo":
        cid = fluxo["cid"]
        parsed = parse_valor_data_obs(texto, hoje, "Lançado via Telegram")
        if not parsed:
            await update.effective_chat.send_message(
                "Não entendi o valor. Envie ex.: <code>250</code>, <code>250,50 Pix</code> ou <code>250 ontem Dinheiro</code>:",
                reply_markup=_teclado_cancelar(False),
                parse_mode="HTML",
            )
            return
        context.user_data.pop("fluxo", None)
        await pedir_confirmacao_pagamento(update, context, cid, parsed[0], parsed[1], parsed[2])
        return

    if tp == "simc":
        cid = fluxo["cid"]
        dt_sim = parse_data_br(texto, hoje)
        if not dt_sim:
            await update.effective_chat.send_message(
                "Data inválida. Use <code>DD/MM/AAAA</code> (ex.: <code>15/03/2027</code>):",
                reply_markup=_teclado_cancelar(False),
                parse_mode="HTML",
            )
            return
        context.user_data.pop("fluxo", None)
        c = _buscar_contrato_dict(cid, hoje)
        if not c:
            await update.effective_chat.send_message("Contrato não encontrado.")
            return
        dias = (dt_sim - hoje).days
        await mostrar_simulacao(update, cid, dias, editar=False)
        return

    if tp == "aj":
        cid = fluxo["cid"]
        aj_tipo = fluxo["aj_tipo"]
        padrao = "Desconto via Telegram" if aj_tipo == "desconto" else "Acréscimo via Telegram"
        parsed = parse_valor_data_obs(texto, hoje, padrao)
        if not parsed:
            await update.effective_chat.send_message(
                "Não entendi o valor. Envie ex.: <code>50 abatimento</code> ou <code>50 18/12 multa</code>:",
                reply_markup=_teclado_cancelar(False),
                parse_mode="HTML",
            )
            return
        context.user_data.pop("fluxo", None)
        await pedir_confirmacao_ajuste(update, context, cid, aj_tipo, parsed[0], parsed[1], parsed[2])
        return

    if tp == "edcli":
        cli_id = fluxo["cli_id"]
        campo = fluxo["campo"]
        val = texto.strip()
        if campo == "nome" and not val:
            await update.effective_chat.send_message("O nome não pode ficar vazio.")
            return
        with SessionLocal() as db:
            obj = db.query(Cliente).filter(Cliente.id == cli_id).first()
            if obj:
                if campo == "cpf_cnpj":
                    dig = somente_digitos(val)
                    if dig:
                        for ex in db.query(Cliente).filter(Cliente.id != cli_id).all():
                            if somente_digitos(ex.cpf_cnpj) == dig:
                                await update.effective_chat.send_message(
                                    f"⚠️ CPF/CNPJ já usado por <b>{esc(ex.nome)}</b>.",
                                    parse_mode="HTML",
                                )
                                return
                setattr(obj, campo, val)
                db.commit()
        context.user_data.pop("fluxo", None)
        await update.effective_chat.send_message("✅ Dado atualizado!")
        await mostrar_ficha_cliente(update, cli_id, editar=False)
        return

    if tp == "npix":
        et = fluxo["etapa"]
        d = fluxo["dados"]
        if et == "apelido":
            ap = texto.strip()
            if not ap:
                await update.effective_chat.send_message("O apelido não pode ficar vazio.")
                return
            d["apelido"] = ap[:100]
            fluxo["etapa"] = "tipo"
            await update.effective_chat.send_message(
                "<b>🔑 Nova Chave Pix (2/5)</b>\nEscolha o <b>tipo</b> da chave:",
                reply_markup=_teclado_tipos_pix("pixtp"),
                parse_mode="HTML",
            )
        elif et == "chave":
            tipo_pix = d["tipo_pix"]
            ok_pix, erro_pix = validar_chave_pix(tipo_pix, texto)
            if not ok_pix:
                await update.effective_chat.send_message(
                    f"⚠️ {esc(erro_pix)}\nEnvie a chave novamente:",
                    reply_markup=_teclado_cancelar(False),
                    parse_mode="HTML",
                )
                return
            chave_norm = normalizar_chave_pix(tipo_pix, texto)
            chaves_ex = _carregar_chaves_pix(somente_ativas=False)
            dup = next((k for k in chaves_ex if k["tipo"] == tipo_pix and k["chave"] == chave_norm), None)
            if dup:
                await update.effective_chat.send_message(
                    f"⚠️ Essa chave já está cadastrada como <b>{esc(dup['apelido'])}</b>. Informe outra ou cancele:",
                    reply_markup=_teclado_cancelar(False),
                    parse_mode="HTML",
                )
                return
            d["chave"] = chave_norm
            fluxo["etapa"] = "titular"
            await update.effective_chat.send_message(
                "<b>🔑 Nova Chave Pix (4/5)</b>\nDigite o nome do <b>favorecido/titular</b>:",
                reply_markup=_teclado_cancelar(False),
                parse_mode="HTML",
            )
        elif et == "titular":
            tit = texto.strip()
            if not tit:
                await update.effective_chat.send_message("Informe o nome do favorecido.")
                return
            d["titular"] = tit[:160]
            fluxo["etapa"] = "banco"
            await update.effective_chat.send_message(
                "<b>🔑 Nova Chave Pix (5/5)</b>\nDigite o <b>banco/instituição</b> (opcional):",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "banco":
            d["banco"] = texto.strip()[:100]
            chaves_ativas = _carregar_chaves_pix(somente_ativas=True)
            if not chaves_ativas:
                d["padrao"] = True
                await _pedir_resumo_nova_pix(update, context, d)
                return
            fluxo["etapa"] = "padrao"
            await update.effective_chat.send_message(
                "<b>🔑 Nova Chave Pix — Padrão</b>\nDefinir como <b>chave padrão</b> das cobranças?",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("⭐ Sim, padrão", callback_data="pixnp:1"),
                            InlineKeyboardButton("Não", callback_data="pixnp:0"),
                        ],
                        [InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")],
                    ]
                ),
                parse_mode="HTML",
            )
        return

    if tp == "edpix":
        kid = fluxo["kid"]
        campo = fluxo["campo"]
        val = texto.strip()
        if campo in ("apelido", "titular"):
            if not val:
                await update.effective_chat.send_message("Esse campo não pode ficar vazio.")
                return
            limite = 100 if campo == "apelido" else 160
            with SessionLocal() as db:
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    setattr(obj, campo, val[:limite])
                    db.commit()
        elif campo == "banco":
            with SessionLocal() as db:
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    obj.banco = val[:100] or None
                    db.commit()
        elif campo in ("chave", "tipo_chave"):
            tipo_novo = fluxo.get("novo_tipo")
            with SessionLocal() as db:
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if not obj:
                    context.user_data.pop("fluxo", None)
                    await update.effective_chat.send_message("Chave Pix não encontrada.")
                    return
                tipo_alvo = tipo_novo or obj.tipo
                ok_pix, erro_pix = validar_chave_pix(tipo_alvo, val)
                if not ok_pix:
                    await update.effective_chat.send_message(
                        f"⚠️ {esc(erro_pix)}\nEnvie novamente:",
                        reply_markup=_teclado_cancelar(False),
                        parse_mode="HTML",
                    )
                    return
                chave_norm = normalizar_chave_pix(tipo_alvo, val)
                dup = (
                    db.query(ChavePix)
                    .filter(ChavePix.id != kid, ChavePix.tipo == tipo_alvo, ChavePix.chave == chave_norm)
                    .first()
                )
                if dup:
                    await update.effective_chat.send_message(
                        f"⚠️ Essa chave já pertence ao cadastro <b>{esc(dup.apelido)}</b>.",
                        reply_markup=_teclado_cancelar(False),
                        parse_mode="HTML",
                    )
                    return
                obj.tipo = tipo_alvo
                obj.chave = chave_norm
                db.commit()
        context.user_data.pop("fluxo", None)
        await update.effective_chat.send_message("✅ Chave Pix atualizada!")
        await mostrar_ficha_chave_pix(update, kid, editar=False)
        return

    if tp == "ncli":
        et = fluxo["etapa"]
        d = fluxo["dados"]
        if et == "nome":
            d["nome"] = texto.strip()
            fluxo["etapa"] = "tel"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (2/5)</b>\nDigite o <b>telefone/WhatsApp</b> (ex.: <code>88999990000</code>):",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "tel":
            d["telefone"] = texto.strip()
            fluxo["etapa"] = "cidade"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (3/5)</b>\nDigite a <b>cidade</b>:",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "cidade":
            d["cidade"] = texto.strip()
            fluxo["etapa"] = "rua"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (4/5)</b>\nDigite a <b>rua</b> (e número, se quiser):",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "rua":
            d["rua"] = texto.strip()
            fluxo["etapa"] = "doc"
            await update.effective_chat.send_message(
                "<b>👤 Novo Cliente (5/5)</b>\nDigite o <b>CPF/CNPJ</b>:",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
        elif et == "doc":
            d["cpf_cnpj"] = texto.strip()
            await _pedir_resumo_novo_cliente(update, context, d)
        return

    if tp == "ncon":
        et = fluxo["etapa"]
        d = fluxo["dados"]
        if et == "escolher_cli":
            with SessionLocal() as db:
                todos = db.query(Cliente).order_by(Cliente.nome.asc()).all()
                matches = [
                    (x.id, x.nome, x.cidade or "")
                    for x in todos
                    if match_texto(texto, [x.nome, x.cpf_cnpj or "", x.telefone or "", x.cidade or ""])
                ]
            if not matches:
                await update.effective_chat.send_message(
                    "Nenhum cliente encontrado. Digite outro nome ou cancele:",
                    reply_markup=_teclado_cancelar(False),
                )
                return
            botoes = [
                [InlineKeyboardButton(truncar(f"{nm}" + (f" · {cd}" if cd else "")), callback_data=f"ncon:{cid}")]
                for cid, nm, cd in matches[:8]
            ]
            botoes.append([InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")])
            await update.effective_chat.send_message(
                "Selecione o cliente:",
                reply_markup=InlineKeyboardMarkup(botoes),
            )
            return

        if et == "valor":
            val = parse_valor_positivo(texto)
            if val is None:
                await update.effective_chat.send_message(
                    "Valor inválido. Digite ex.: <code>2000</code> ou <code>1.500,00</code>:",
                    reply_markup=_teclado_cancelar(False),
                    parse_mode="HTML",
                )
                return
            d["valor"] = str(val)
            fluxo["etapa"] = "taxa"
            await update.effective_chat.send_message(
                "<b>➕ Novo Contrato (2/5)</b>\nDigite a <b>taxa de juros (%)</b> (ex.: <code>5</code> ou <code>3,5</code>):",
                reply_markup=_teclado_cancelar(False),
                parse_mode="HTML",
            )
            return

        if et == "taxa":
            tx = parse_taxa(texto)
            if tx is None:
                await update.effective_chat.send_message(
                    "Taxa inválida. Digite ex.: <code>5</code> ou <code>2,5</code>:",
                    reply_markup=_teclado_cancelar(False),
                    parse_mode="HTML",
                )
                return
            d["taxa"] = str(tx)
            fluxo["etapa"] = "per"
            botoes = []
            par = []
            for idx, per in enumerate(PERIODICIDADES):
                par.append(InlineKeyboardButton(per, callback_data=f"ncper:{idx}"))
                if len(par) == 2:
                    botoes.append(par)
                    par = []
            if par:
                botoes.append(par)
            botoes.append([InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")])
            await update.effective_chat.send_message(
                "<b>➕ Novo Contrato (3/5)</b>\nEscolha a <b>periodicidade</b>:",
                reply_markup=InlineKeyboardMarkup(botoes),
                parse_mode="HTML",
            )
            return

        if et == "data_ini":
            dt = parse_data_br(texto, hoje)
            if not dt:
                await update.effective_chat.send_message(
                    "Data inválida. Use <code>DD/MM/AAAA</code> ou toque em <b>Hoje</b>:",
                    reply_markup=InlineKeyboardMarkup(
                        [
                            [InlineKeyboardButton(f"📅 Hoje ({hoje.strftime('%d/%m/%Y')})", callback_data="ncdt:hoje")],
                            [InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")],
                        ]
                    ),
                    parse_mode="HTML",
                )
                return
            d["data_inicio"] = dt.isoformat()
            fluxo["etapa"] = "desc"
            await update.effective_chat.send_message(
                "<b>➕ Novo Contrato (5/5)</b>\nDigite uma <b>referência</b> (opcional, ex.: <code>Acordo dezembro</code>):",
                reply_markup=_teclado_cancelar(True),
                parse_mode="HTML",
            )
            return

        if et == "desc":
            d["descricao"] = texto.strip()
            await _pedir_resumo_novo_contrato(update, context, d)


# ------------------------------------------------------------------------------
# Comandos diretos
# ------------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    context.user_data.pop("fluxo", None)
    await update.effective_chat.send_message(
        "Teclado rápido ativado! Use os botões abaixo ou mande mensagem livre.",
        reply_markup=TECLADO_FIXO,
    )
    await mostrar_menu(update, editar=False)


async def cmd_cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    context.user_data.pop("fluxo", None)
    await update.effective_chat.send_message("Operação cancelada.", reply_markup=TECLADO_FIXO)


async def cmd_resumo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_resumo(update, editar=False)


async def cmd_cobrancas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_cobrancas(update, "prior", 0, editar=False)


async def cmd_vencidos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_cobrancas(update, "venc", 0, editar=False)


async def cmd_hoje(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_cobrancas(update, "hoje", 0, editar=False)


async def cmd_rota(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    termo = " ".join(context.args).strip()
    if not termo:
        await mostrar_rota_menu(update, editar=False)
        return
    cidades = _lista_cidades()
    alvo = norm_busca(termo)
    for idx, cid in enumerate(cidades, start=1):
        if alvo in norm_busca(cid):
            await mostrar_rota_cidade(update, idx, "p", editar=False)
            return
    await mostrar_rota_menu(update, editar=False)


async def cmd_recebidos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_recebidos(update, "mes", editar=False)


async def cmd_buscar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    termo = " ".join(context.args).strip()
    if not termo:
        context.user_data["fluxo"] = {"tipo": "buscar"}
        await update.effective_chat.send_message(
            "Digite nome, CPF/CNPJ, telefone, cidade, rua, referência ou <code>#ID</code>:",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return
    await executar_busca(update, termo)


async def cmd_ver(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    if not context.args:
        await update.effective_chat.send_message("Uso: <code>/ver 1</code>", parse_mode="HTML")
        return
    try:
        cid = int(context.args[0].replace("#", ""))
    except ValueError:
        await update.effective_chat.send_message("Informe um número de contrato válido. Ex.: <code>/ver 1</code>", parse_mode="HTML")
        return
    await mostrar_ficha_contrato(update, cid, editar=False)


async def cmd_extrato(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    if not context.args:
        await update.effective_chat.send_message("Uso: <code>/extrato 1</code>", parse_mode="HTML")
        return
    try:
        cid = int(context.args[0].replace("#", ""))
    except ValueError:
        await update.effective_chat.send_message("Informe um número válido. Ex.: <code>/extrato 1</code>", parse_mode="HTML")
        return
    await mostrar_extrato(update, cid, editar=False)


async def cmd_pagar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    if len(context.args) < 2:
        await update.effective_chat.send_message(
            "Uso: <code>/pagar ID VALOR [data] [obs]</code>\nEx.: <code>/pagar 1 500,00 Pix</code>",
            parse_mode="HTML",
        )
        return
    try:
        cid = int(context.args[0].replace("#", ""))
    except ValueError:
        await update.effective_chat.send_message("ID inválido. Ex.: <code>/pagar 1 500,00 Pix</code>", parse_mode="HTML")
        return
    parsed = parse_valor_data_obs(" ".join(context.args[1:]), hoje_brasil(), "Lançado via Telegram")
    if not parsed:
        await update.effective_chat.send_message("Valor inválido. Ex.: <code>/pagar 1 500,00 Pix</code>", parse_mode="HTML")
        return
    await pedir_confirmacao_pagamento(update, context, cid, parsed[0], parsed[1], parsed[2])


async def cmd_pix(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await mostrar_chaves_pix_menu(update, editar=False)


async def cmd_novocliente(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await iniciar_novo_cliente(update, context)


async def cmd_novocontrato(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await iniciar_novo_contrato(update, context, None)


async def _enviar_backup(update: Update, formato: str = "xlsx") -> None:
    hoje = hoje_brasil()
    stamp = hoje.strftime("%Y%m%d")
    if formato == "json":
        await update.effective_chat.send_message("Gerando backup JSON...")
        buf = io.BytesIO(_gerar_json_bytes(hoje))
        await update.effective_chat.send_document(document=buf, filename=f"backup_contratos_{stamp}.json")
        return
    await update.effective_chat.send_message("Gerando backup Excel (.xlsx)...")
    buf = io.BytesIO(_gerar_excel_bytes(hoje))
    await update.effective_chat.send_document(
        document=buf,
        filename=f"backup_contratos_{stamp}.xlsx",
        caption="Backup completo (6 abas, incluindo Chaves_Pix).",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("⬇️ Também baixar em .json", callback_data="bkp:json")]]
        ),
    )


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await _enviar_backup(update, "xlsx")


async def cmd_backupjson(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await _enviar_backup(update, "json")


# ------------------------------------------------------------------------------
# Roteador de botões Inline (CallbackQuery)
# ------------------------------------------------------------------------------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not autorizado(update):
        await query.answer()
        return
    await query.answer()

    data = query.data or ""
    partes = data.split(":")
    op = partes[0]
    hoje = hoje_brasil()

    if op == "nop":
        return

    if op == "menu":
        context.user_data.pop("fluxo", None)
        await mostrar_menu(update, editar=True)
        return

    if op == "res":
        await mostrar_resumo(update, editar=True)
        return

    if op == "cob":
        filtro = partes[1] if len(partes) > 1 else "prior"
        pag = int(partes[2]) if len(partes) > 2 else 0
        await mostrar_cobrancas(update, filtro, pag, editar=True)
        return

    if op == "rota":
        idx = int(partes[1]) if len(partes) > 1 else -1
        modo = partes[2] if len(partes) > 2 else "p"
        if idx == -1:
            await mostrar_rota_menu(update, editar=True)
        else:
            await mostrar_rota_cidade(update, idx, modo, editar=True)
        return

    if op == "rec":
        await mostrar_recebidos(update, partes[1] if len(partes) > 1 else "mes", editar=True)
        return

    if op == "bkp":
        await _enviar_backup(update, partes[1] if len(partes) > 1 else "xlsx")
        return

    if op == "fc":
        await mostrar_ficha_contrato(update, int(partes[1]), editar=True)
        return

    if op == "fcl":
        await mostrar_ficha_cliente(update, int(partes[1]), editar=True)
        return

    if op == "ext":
        await mostrar_extrato(update, int(partes[1]), editar=True)
        return

    if op == "extz":
        cid = int(partes[1])
        pix_arg = partes[2] if len(partes) > 2 else "d"
        await enviar_msg_extrato_whatsapp(update, cid, pix_arg, editar=True)
        return

    if op == "zap":
        cid = int(partes[1])
        mod = partes[2] if len(partes) > 2 else "pad"
        pix_arg = partes[3] if len(partes) > 3 else "d"
        await enviar_msg_cobranca_whatsapp(update, cid, mod, pix_arg, editar=True)
        return

    if op == "zapc":
        cli_id = int(partes[1])
        pix_arg = partes[2] if len(partes) > 2 else "d"
        await enviar_msg_consolidada_whatsapp(update, cli_id, pix_arg, editar=True)
        return

    if op == "conpix":
        cid = int(partes[1])
        alvo = partes[2] if len(partes) > 2 else "menu"
        if alvo == "menu":
            await mostrar_menu_pix_contrato(update, cid, editar=True)
            return
        novo_pix_id = int(alvo) if alvo.isdigit() and int(alvo) > 0 else None
        with SessionLocal() as db:
            obj = db.query(Contrato).filter(Contrato.id == cid).first()
            if not obj:
                await _editar_ou_enviar(update, f"Contrato #{cid} não encontrado.", editar=True)
                return
            if novo_pix_id is not None:
                existe_pix = db.query(ChavePix.id).filter(ChavePix.id == novo_pix_id, ChavePix.ativa.is_(True)).first()
                if not existe_pix:
                    novo_pix_id = None
            obj.chave_pix_id = novo_pix_id
            db.commit()
        await mostrar_ficha_contrato(update, cid, editar=True)
        return

    if op == "ncpix":
        tok = partes[1]
        alvo = partes[2] if len(partes) > 2 else "0"
        d_pend = context.user_data.get("pend", {}).get(tok)
        if d_pend:
            d_pend["chave_pix_id"] = int(alvo) if alvo.isdigit() and int(alvo) > 0 else None
        await _render_resumo_novo_contrato(update, context, tok, editar=True)
        return

    if op == "pix":
        sub = partes[1] if len(partes) > 1 else "menu"
        if sub == "menu":
            await mostrar_chaves_pix_menu(update, editar=True)
            return
        if sub == "add":
            await iniciar_nova_chave_pix(update, context)
            return
        if sub == "ver":
            await mostrar_ficha_chave_pix(update, int(partes[2]), editar=True)
            return
        if sub == "pad":
            kid = int(partes[2])
            with SessionLocal() as db:
                db.query(ChavePix).update({ChavePix.padrao: False})
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    obj.padrao = True
                    obj.ativa = True
                db.commit()
            await mostrar_ficha_chave_pix(update, kid, editar=True)
            return
        if sub == "tog":
            kid = int(partes[2])
            with SessionLocal() as db:
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    obj.ativa = not bool(obj.ativa)
                    if not obj.ativa:
                        obj.padrao = False
                    db.commit()
            await mostrar_ficha_chave_pix(update, kid, editar=True)
            return
        if sub == "del":
            kid = int(partes[2])
            k = _buscar_chave_pix_dict(kid)
            if not k:
                await _editar_ou_enviar(update, "Chave Pix não encontrada.", editar=True)
                return
            qtd = _contar_vinculos_pix().get(kid, 0)
            aviso = (
                f"\n<i>{qtd} contrato(s) vinculado(s) voltarão a usar a chave padrão.</i>"
                if qtd
                else ""
            )
            await _editar_ou_enviar(
                update,
                f"<b>Confirmar exclusão?</b>\n\nRemover <b>{esc(k['apelido'])}</b> (<code>{esc(k['chave'])}</code>)?{aviso}",
                InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("✅ Sim, excluir", callback_data=f"pix:delok:{kid}"),
                            InlineKeyboardButton("❌ Cancelar", callback_data=f"pix:ver:{kid}"),
                        ]
                    ]
                ),
                editar=True,
            )
            return
        if sub == "delok":
            kid = int(partes[2])
            with SessionLocal() as db:
                db.query(Contrato).filter(Contrato.chave_pix_id == kid).update({Contrato.chave_pix_id: None})
                obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
                if obj:
                    db.delete(obj)
                db.commit()
            await mostrar_chaves_pix_menu(update, editar=True)
            return
        if sub == "ed":
            kid = int(partes[2])
            campo = partes[3] if len(partes) > 3 else "menu"
            k = _buscar_chave_pix_dict(kid)
            if not k:
                await _editar_ou_enviar(update, "Chave Pix não encontrada.", editar=True)
                return
            if campo == "menu":
                await _editar_ou_enviar(
                    update,
                    f"<b>✏️ Editar Chave Pix — {esc(k['apelido'])}</b>\nQual campo deseja alterar?",
                    InlineKeyboardMarkup(
                        [
                            [
                                InlineKeyboardButton("🏷️ Apelido", callback_data=f"pix:ed:{kid}:apelido"),
                                InlineKeyboardButton("🔀 Tipo", callback_data=f"pix:ed:{kid}:tipo"),
                            ],
                            [
                                InlineKeyboardButton("🔑 Chave", callback_data=f"pix:ed:{kid}:chave"),
                                InlineKeyboardButton("👤 Favorecido", callback_data=f"pix:ed:{kid}:titular"),
                            ],
                            [
                                InlineKeyboardButton("🏦 Banco", callback_data=f"pix:ed:{kid}:banco"),
                            ],
                            [InlineKeyboardButton("⬅️ Voltar", callback_data=f"pix:ver:{kid}")],
                        ]
                    ),
                    editar=True,
                )
                return
            if campo == "tipo":
                await _editar_ou_enviar(
                    update,
                    f"<b>🔀 Novo tipo para {esc(k['apelido'])}</b>\nEscolha o tipo:",
                    _teclado_tipos_pix(f"pixedtp:{kid}"),
                    editar=True,
                )
                return
            rot_campos = {
                "apelido": "novo apelido",
                "chave": f"nova chave ({ROTULOS_TIPO_PIX.get(k['tipo'], k['tipo'])})",
                "titular": "novo nome do favorecido/titular",
                "banco": "novo banco/instituição",
            }
            context.user_data["fluxo"] = {"tipo": "edpix", "kid": kid, "campo": campo}
            await update.effective_chat.send_message(
                f"Digite o <b>{rot_campos.get(campo, campo)}</b>:",
                reply_markup=_teclado_cancelar(campo == "banco", "🧹 Limpar banco"),
                parse_mode="HTML",
            )
            return

    if op == "pixtp":
        fluxo = context.user_data.get("fluxo")
        if not fluxo or fluxo.get("tipo") != "npix":
            await _editar_ou_enviar(update, "Cadastro expirado. Toque em Nova chave Pix novamente.", editar=True)
            return
        idx = int(partes[1])
        tipo_pix = TIPOS_CHAVE_PIX[idx]
        fluxo["dados"]["tipo_pix"] = tipo_pix
        fluxo["etapa"] = "chave"
        dicas = {
            "CPF": "ex.: <code>123.456.789-00</code>",
            "CNPJ": "ex.: <code>12.345.678/0001-90</code>",
            "TELEFONE": "ex.: <code>88999990000</code>",
            "EMAIL": "ex.: <code>contato@dominio.com</code>",
            "ALEATORIA": "formato UUID",
        }
        await update.effective_chat.send_message(
            f"<b>🔑 Nova Chave Pix (3/5)</b>\n"
            f"Tipo: <b>{ROTULOS_TIPO_PIX[tipo_pix]}</b>\n"
            f"Digite a <b>chave Pix</b> ({dicas.get(tipo_pix, '')}):",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    if op == "pixnp":
        fluxo = context.user_data.get("fluxo")
        if not fluxo or fluxo.get("tipo") != "npix":
            await _editar_ou_enviar(update, "Cadastro expirado. Toque em Nova chave Pix novamente.", editar=True)
            return
        fluxo["dados"]["padrao"] = partes[1] == "1"
        await _pedir_resumo_nova_pix(update, context, fluxo["dados"])
        return

    if op == "pixedtp":
        kid = int(partes[1])
        idx = int(partes[2])
        novo_tipo = TIPOS_CHAVE_PIX[idx]
        with SessionLocal() as db:
            obj = db.query(ChavePix).filter(ChavePix.id == kid).first()
            if not obj:
                await _editar_ou_enviar(update, "Chave Pix não encontrada.", editar=True)
                return
            ok_pix, _ = validar_chave_pix(novo_tipo, obj.chave)
            if ok_pix:
                chave_norm = normalizar_chave_pix(novo_tipo, obj.chave)
                dup = (
                    db.query(ChavePix)
                    .filter(ChavePix.id != kid, ChavePix.tipo == novo_tipo, ChavePix.chave == chave_norm)
                    .first()
                )
                if dup:
                    await _editar_ou_enviar(
                        update,
                        f"⚠️ Essa chave já está cadastrada como <b>{esc(dup.apelido)}</b>.",
                        InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Voltar", callback_data=f"pix:ver:{kid}")]]),
                        editar=True,
                    )
                    return
                obj.tipo = novo_tipo
                obj.chave = chave_norm
                db.commit()
                await mostrar_ficha_chave_pix(update, kid, editar=True)
                return
        context.user_data["fluxo"] = {"tipo": "edpix", "kid": kid, "campo": "tipo_chave", "novo_tipo": novo_tipo}
        await update.effective_chat.send_message(
            f"A chave atual não é válida como <b>{ROTULOS_TIPO_PIX[novo_tipo]}</b>.\n"
            f"Digite a nova <b>chave Pix</b> para concluir a troca de tipo:",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    if op == "pgq":
        cid = int(partes[1])
        tipo_q = partes[2]
        c = _buscar_contrato_dict(cid, hoje)
        if not c:
            await _editar_ou_enviar(update, "Contrato não encontrado.", editar=True)
            return
        calc = c["calc"]
        if tipo_q == "juro":
            val = calc["valor_cobranca"]
            obs = f"Juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"
        elif tipo_q == "meio":
            val = arredondar(calc["valor_cobranca"] / Decimal("2"))
            obs = f"Parcial juro venc. {calc['data_cobranca'].strftime('%d/%m/%Y')}"
        else:
            val = calc["saldo_devedor"]
            obs = "Quitação integral"
        if val <= 0:
            await _editar_ou_enviar(update, "Não há valor pendente nesse contrato.", editar=True)
            return
        await pedir_confirmacao_pagamento(update, context, cid, val, hoje, obs, editar=False)
        return

    if op == "pgo":
        cid = int(partes[1])
        context.user_data["fluxo"] = {"tipo": "pgo", "cid": cid}
        await update.effective_chat.send_message(
            f"<b>✏️ Baixa manual — Contrato #{cid}</b>\n"
            "Digite o <b>valor</b> e opcionalmente <b>data</b> e <b>observação</b>:\n"
            "Ex.: <code>250 Pix</code> · <code>1.200,00 ontem Dinheiro</code> · <code>300 18/12 Pix</code>",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    if op == "sim":
        await mostrar_simulacao(update, int(partes[1]), int(partes[2]), editar=True)
        return

    if op == "simc":
        cid = int(partes[1])
        context.user_data["fluxo"] = {"tipo": "simc", "cid": cid}
        await update.effective_chat.send_message(
            "Digite a data futura para simular (ex.: <code>15/03/2027</code>):",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    if op == "aj":
        cid = int(partes[1])
        aj_tipo = "desconto" if partes[2] == "desc" else "acrescimo"
        nome_tp = "Desconto (-)" if aj_tipo == "desconto" else "Acréscimo (+)"
        context.user_data["fluxo"] = {"tipo": "aj", "cid": cid, "aj_tipo": aj_tipo}
        await update.effective_chat.send_message(
            f"<b>{nome_tp} — Contrato #{cid}</b>\n"
            "Digite o <b>valor</b> e opcionalmente <b>data</b> e <b>motivo</b>:\n"
            "Ex.: <code>50 abatimento negociado</code>",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return

    if op == "estl":
        cid = int(partes[1])
        c = _buscar_contrato_dict(cid, hoje)
        if not c or not c["pagamentos"]:
            await _editar_ou_enviar(update, "Nenhum pagamento para estornar.", editar=True)
            return
        btns = []
        for p in reversed(c["pagamentos"][-8:]):
            rot = truncar(f"{p['data'].strftime('%d/%m/%Y')} · {fmt_brl(p['valor'])} ({p['observacao'] or 'sem obs.'})", 52)
            btns.append([InlineKeyboardButton(f"↩️ {rot}", callback_data=f"estp:{cid}:{p['id']}")])
        btns.append([InlineKeyboardButton("⬅️ Voltar à ficha", callback_data=f"fc:{cid}")])
        await _editar_ou_enviar(
            update,
            f"<b>↩️ Estornar pagamento — Contrato #{cid}</b>\nToque no lançamento que deseja remover:",
            InlineKeyboardMarkup(btns),
            editar=True,
        )
        return

    if op == "estp":
        cid, pid = int(partes[1]), int(partes[2])
        with SessionLocal() as db:
            p = db.query(Pagamento).filter(Pagamento.id == pid, Pagamento.contrato_id == cid).first()
            if not p:
                await _editar_ou_enviar(update, "Pagamento não encontrado.", editar=True)
                return
            info = f"{fmt_brl(p.valor)} em {p.data_pagamento.strftime('%d/%m/%Y')} ({p.observacao or 'sem obs.'})"
        await _editar_ou_enviar(
            update,
            f"<b>Confirmar estorno?</b>\n\nRemover definitivamente:\n• {esc(info)}",
            InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("✅ Sim, estornar", callback_data=f"estok:{cid}:{pid}"),
                        InlineKeyboardButton("❌ Cancelar", callback_data=f"fc:{cid}"),
                    ]
                ]
            ),
            editar=True,
        )
        return

    if op == "estok":
        cid, pid = int(partes[1]), int(partes[2])
        with SessionLocal() as db:
            p = db.query(Pagamento).filter(Pagamento.id == pid, Pagamento.contrato_id == cid).first()
            if not p:
                await _editar_ou_enviar(update, "Esse pagamento já foi removido.", editar=True)
                return
            val_txt = fmt_brl(p.valor)
            db.delete(p)
            db.commit()
        c = _buscar_contrato_dict(cid, hoje)
        await _editar_ou_enviar(
            update,
            f"✅ Estorno de <b>{val_txt}</b> concluído!\nNovo saldo: <b>{fmt_brl(c['calc']['saldo_devedor'])}</b>",
            InlineKeyboardMarkup([[InlineKeyboardButton("📄 Abrir ficha", callback_data=f"fc:{cid}")]]),
            editar=True,
        )
        return

    if op == "ok":
        await confirmar_pendencia(update, context, partes[1])
        return

    if op == "no":
        context.user_data.get("pend", {}).pop(partes[1], None)
        await _editar_ou_enviar(
            update,
            "Operação cancelada.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu")]]),
            editar=True,
        )
        return

    if op == "ncli":
        await iniciar_novo_cliente(update, context)
        return

    if op == "ncon":
        cid_cli = int(partes[1]) if len(partes) > 1 else 0
        await iniciar_novo_contrato(update, context, cid_cli if cid_cli > 0 else None)
        return

    if op == "ncper":
        fluxo = context.user_data.get("fluxo")
        if not fluxo or fluxo.get("tipo") != "ncon":
            await _editar_ou_enviar(update, "Cadastro expirado. Toque em Novo Contrato novamente.", editar=True)
            return
        idx = int(partes[1])
        fluxo["dados"]["periodicidade"] = PERIODICIDADES[idx]
        fluxo["etapa"] = "data_ini"
        await update.effective_chat.send_message(
            "<b>➕ Novo Contrato (4/5)</b>\n"
            f"Periodicidade: <b>{PERIODICIDADES[idx]}</b>\n"
            "Digite a <b>data de início</b> (<code>DD/MM/AAAA</code>) ou toque em Hoje:",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(f"📅 Hoje ({hoje.strftime('%d/%m/%Y')})", callback_data="ncdt:hoje")],
                    [InlineKeyboardButton("❌ Cancelar", callback_data="flx:cancel")],
                ]
            ),
            parse_mode="HTML",
        )
        return

    if op == "ncdt":
        fluxo = context.user_data.get("fluxo")
        if not fluxo or fluxo.get("tipo") != "ncon":
            await _editar_ou_enviar(update, "Cadastro expirado. Toque em Novo Contrato novamente.", editar=True)
            return
        fluxo["dados"]["data_inicio"] = hoje.isoformat()
        fluxo["etapa"] = "desc"
        await update.effective_chat.send_message(
            "<b>➕ Novo Contrato (5/5)</b>\n"
            f"Data de início: <b>{hoje.strftime('%d/%m/%Y')}</b>\n"
            "Digite uma <b>referência</b> (opcional, ex.: <code>Acordo dezembro</code>):",
            reply_markup=_teclado_cancelar(True),
            parse_mode="HTML",
        )
        return

    if op == "edcli":
        cli_id = int(partes[1])
        campo = partes[2]
        if campo == "menu":
            cli = _buscar_cliente_dict(cli_id)
            if not cli:
                await _editar_ou_enviar(update, "Cliente não encontrado.", editar=True)
                return
            await _editar_ou_enviar(
                update,
                f"<b>✏️ Editar — {esc(cli['nome'])}</b>\nQual campo deseja alterar?",
                InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("📝 Nome", callback_data=f"edcli:{cli_id}:nome"),
                            InlineKeyboardButton("📞 Telefone", callback_data=f"edcli:{cli_id}:telefone"),
                        ],
                        [
                            InlineKeyboardButton("🏙️ Cidade", callback_data=f"edcli:{cli_id}:cidade"),
                            InlineKeyboardButton("🛣️ Rua", callback_data=f"edcli:{cli_id}:rua"),
                        ],
                        [
                            InlineKeyboardButton("🪪 CPF/CNPJ", callback_data=f"edcli:{cli_id}:cpf_cnpj"),
                            InlineKeyboardButton("✉️ E-mail", callback_data=f"edcli:{cli_id}:email"),
                        ],
                        [InlineKeyboardButton("⬅️ Voltar", callback_data=f"fcl:{cli_id}")],
                    ]
                ),
                editar=True,
            )
            return
        nomes_campo = {
            "nome": "novo nome completo",
            "telefone": "novo telefone/WhatsApp",
            "cidade": "nova cidade",
            "rua": "nova rua",
            "cpf_cnpj": "novo CPF/CNPJ",
            "email": "novo e-mail",
        }
        context.user_data["fluxo"] = {"tipo": "edcli", "cli_id": cli_id, "campo": campo}
        await update.effective_chat.send_message(
            f"Digite o <b>{nomes_campo.get(campo, campo)}</b>:",
            reply_markup=_teclado_cancelar(campo != "nome", "🧹 Limpar campo"),
            parse_mode="HTML",
        )
        return

    if op == "skip":
        await _avancar_fluxo_skip(update, context)
        return

    if op == "flx" and len(partes) > 1 and partes[1] == "cancel":
        context.user_data.pop("fluxo", None)
        await _editar_ou_enviar(
            update,
            "Operação cancelada.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu")]]),
            editar=True,
        )


# ------------------------------------------------------------------------------
# IA opcional (Gemini) para texto livre
# ------------------------------------------------------------------------------
def _interpretar_com_ia(texto: str, hoje: date) -> dict:
    from google import genai
    from google.genai import types

    schema = {
        "type": "OBJECT",
        "properties": {
            "acao": {
                "type": "STRING",
                "enum": [
                    "ver_resumo",
                    "listar_cobrancas",
                    "ver_rota",
                    "ver_recebidos",
                    "consultar_saldo",
                    "abrir_contrato",
                    "gerar_cobranca_whatsapp",
                    "registrar_pagamento",
                    "registrar_ajuste",
                    "desconhecido",
                ],
            },
            "contrato_id": {"type": "INTEGER", "nullable": True},
            "termo_busca": {"type": "STRING", "nullable": True},
            "filtro_cobranca": {"type": "STRING", "nullable": True},
            "cidade": {"type": "STRING", "nullable": True},
            "periodo_recebidos": {"type": "STRING", "nullable": True},
            "valor": {"type": "NUMBER", "nullable": True},
            "data": {"type": "STRING", "nullable": True},
            "tipo_ajuste": {"type": "STRING", "nullable": True},
            "observacao": {"type": "STRING", "nullable": True},
        },
        "required": ["acao"],
    }

    with SessionLocal() as db:
        cons = (
            db.query(Contrato)
            .options(joinedload(Contrato.cliente))
            .order_by(Contrato.id.desc())
            .limit(50)
            .all()
        )
        resumo = [
            {
                "id": c.id,
                "cliente": c.cliente.nome,
                "cidade": c.cliente.cidade or "",
                "descricao": c.descricao or "",
            }
            for c in cons
        ]

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"Hoje é {hoje.isoformat()} (America/Fortaleza).\n"
        f"Contratos ativos/recentes: {json.dumps(resumo, ensure_ascii=False)}\n"
        f"Interprete em JSON estrito a mensagem do gestor: \"{texto}\".\n"
        "Valores permitidos:\n"
        "- filtro_cobranca: venc, hoje, 7d, 30d, all ou prior\n"
        "- periodo_recebidos: hoje, sem ou mes\n"
        "- tipo_ajuste: desconto ou acrescimo\n"
        "- data: YYYY-MM-DD (resolva 'ontem', 'hoje', 'DD/MM')\n"
        "Regras: nunca invente valor; se houver mais de um contrato possível, deixe contrato_id nulo e preencha termo_busca."
    )
    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )
    return json.loads(resp.text or "{}")


def _localizar_contratos(cid, termo: str, hoje: date) -> list[dict]:
    if cid:
        c = _buscar_contrato_dict(int(cid), hoje)
        return [c] if c else []
    termo_l = (termo or "").strip()
    if not termo_l:
        return []
    _, contratos, _, _ = _carregar_carteira(hoje)
    return [
        c
        for c in contratos
        if match_texto(
            termo_l,
            [c["cliente_nome"], c["cliente_cidade"], c["cliente_rua"], c["descricao"], str(c["id"])],
        )
    ]


async def _pedir_escolha_contrato(update: Update, candidatos: list[dict], titulo: str) -> None:
    btns = [
        [InlineKeyboardButton(truncar(f"{icone_situacao(c['calc'])} #{c['id']} {c['cliente_nome']} · {fmt_brl(c['calc']['saldo_devedor'])}"), callback_data=f"fc:{c['id']}")]
        for c in candidatos[:8]
    ]
    await update.effective_chat.send_message(
        f"{titulo}\nToque no contrato correto:",
        reply_markup=InlineKeyboardMarkup(btns),
        parse_mode="HTML",
    )


async def on_texto_livre(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update) or not update.message or not update.message.text:
        return
    texto = update.message.text.strip()

    # Botões fixos do teclado de rodapé (funcionam mesmo durante um fluxo!)
    if texto == "📌 Menu":
        context.user_data.pop("fluxo", None)
        await mostrar_menu(update, editar=False)
        return
    if texto == "📋 Cobranças":
        context.user_data.pop("fluxo", None)
        await mostrar_cobrancas(update, "prior", 0, editar=False)
        return
    if texto == "💰 Resumo":
        context.user_data.pop("fluxo", None)
        await mostrar_resumo(update, editar=False)
        return
    if texto == "🔎 Buscar":
        context.user_data["fluxo"] = {"tipo": "buscar"}
        await update.effective_chat.send_message(
            "Digite nome, CPF/CNPJ, telefone, cidade, rua, referência ou <code>#ID</code>:",
            reply_markup=_teclado_cancelar(False),
            parse_mode="HTML",
        )
        return
    if texto == "🗺️ Rota":
        context.user_data.pop("fluxo", None)
        await mostrar_rota_menu(update, editar=False)
        return
    if texto == "💵 Recebidos":
        context.user_data.pop("fluxo", None)
        await mostrar_recebidos(update, "mes", editar=False)
        return
    if texto == "➕ Novo Contrato":
        await iniciar_novo_contrato(update, context, None)
        return
    if texto == "👤 Novo Cliente":
        await iniciar_novo_cliente(update, context)
        return
    if texto == "📦 Backup":
        context.user_data.pop("fluxo", None)
        await _enviar_backup(update, "xlsx")
        return

    # Fluxos guiados em andamento
    fluxo = context.user_data.get("fluxo")
    if fluxo:
        if norm_busca(texto) in ("cancelar", "sair"):
            context.user_data.pop("fluxo", None)
            await update.effective_chat.send_message("Operação cancelada.", reply_markup=TECLADO_FIXO)
            return
        await _processar_fluxo(update, context, fluxo, texto)
        return

    # Sem IA configurada: texto livre vira busca direta no banco
    if not GEMINI_API_KEY:
        await executar_busca(update, texto)
        return

    hoje = hoje_brasil()
    try:
        dados = _interpretar_com_ia(texto, hoje)
    except Exception as exc:
        print(f"[IA ERROR] {exc}", flush=True)
        await update.effective_chat.send_message(
            "Falha ao interpretar via IA. Use os botões do menu abaixo.",
            reply_markup=TECLADO_FIXO,
        )
        return

    acao = dados.get("acao")
    if acao == "ver_resumo":
        await mostrar_resumo(update, editar=False)
        return
    if acao == "listar_cobrancas":
        flt = (dados.get("filtro_cobranca") or "prior").strip().lower()
        if flt not in ("venc", "hoje", "7d", "30d", "all", "prior"):
            flt = "prior"
        await mostrar_cobrancas(update, flt, 0, editar=False)
        return
    if acao == "ver_recebidos":
        per = (dados.get("periodo_recebidos") or "mes").strip().lower()
        if per not in ("hoje", "sem", "mes"):
            per = "mes"
        await mostrar_recebidos(update, per, editar=False)
        return
    if acao == "ver_rota":
        cid_nome = (dados.get("cidade") or "").strip()
        if cid_nome:
            cidades = _lista_cidades()
            for idx, nm in enumerate(cidades, start=1):
                if norm_busca(cid_nome) in norm_busca(nm):
                    await mostrar_rota_cidade(update, idx, "p", editar=False)
                    return
        await mostrar_rota_menu(update, editar=False)
        return
    if acao == "consultar_saldo":
        await executar_busca(update, dados.get("termo_busca") or str(dados.get("contrato_id") or ""))
        return
    if acao in ("abrir_contrato", "gerar_cobranca_whatsapp"):
        cands = _localizar_contratos(dados.get("contrato_id"), dados.get("termo_busca") or "", hoje)
        if not cands:
            await update.effective_chat.send_message("Não encontrei esse contrato. Tente pelo botão <b>🔎 Buscar</b>.", parse_mode="HTML")
            return
        if len(cands) > 1:
            await _pedir_escolha_contrato(update, cands, "Encontrei mais de um contrato:")
            return
        if acao == "gerar_cobranca_whatsapp":
            await enviar_msg_cobranca_whatsapp(update, cands[0]["id"], "pad", "d", editar=False)
        else:
            await mostrar_ficha_contrato(update, cands[0]["id"], editar=False)
        return
    if acao == "registrar_pagamento":
        cands = _localizar_contratos(dados.get("contrato_id"), dados.get("termo_busca") or "", hoje)
        valor_raw = dados.get("valor")
        if len(cands) > 1:
            await _pedir_escolha_contrato(update, cands, "Encontrei mais de um contrato para dar baixa:")
            return
        if not cands or valor_raw is None or float(valor_raw) <= 0:
            await update.effective_chat.send_message(
                "Não consegui identificar contrato e valor com segurança. Ex.: <code>/pagar 1 500 Pix</code>",
                parse_mode="HTML",
            )
            return
        dt_pag = parse_data_br(dados.get("data") or "", hoje) or hoje
        obs = (dados.get("observacao") or "Via Telegram").strip()
        await pedir_confirmacao_pagamento(update, context, cands[0]["id"], arredondar(valor_raw), dt_pag, obs)
        return
    if acao == "registrar_ajuste":
        cands = _localizar_contratos(dados.get("contrato_id"), dados.get("termo_busca") or "", hoje)
        valor_raw = dados.get("valor")
        tp_aj = "desconto" if norm_busca(dados.get("tipo_ajuste") or "") == "desconto" else "acrescimo"
        if len(cands) > 1:
            await _pedir_escolha_contrato(update, cands, "Encontrei mais de um contrato para o ajuste:")
            return
        if not cands or valor_raw is None or float(valor_raw) <= 0:
            await update.effective_chat.send_message("Não consegui identificar contrato e valor do ajuste.")
            return
        dt_aj = parse_data_br(dados.get("data") or "", hoje) or hoje
        mot = (dados.get("observacao") or f"{tp_aj.capitalize()} via Telegram").strip()
        await pedir_confirmacao_ajuste(update, context, cands[0]["id"], tp_aj, arredondar(valor_raw), dt_aj, mot)
        return

    await update.effective_chat.send_message(
        "Não entendi o pedido. Use os botões do menu abaixo ou tente: <i>\"quem vence hoje?\"</i>, "
        "<i>\"saldo do João\"</i> ou <i>\"João pagou 250 no Pix\"</i>.",
        reply_markup=TECLADO_FIXO,
        parse_mode="HTML",
    )


# ------------------------------------------------------------------------------
# Inicialização
# ------------------------------------------------------------------------------
async def _post_init(application: Application) -> None:
    try:
        await application.bot.set_my_commands(
            [
                BotCommand("menu", "Abrir menu principal com botões"),
                BotCommand("cobrancas", "Cobranças pendentes e vencidas"),
                BotCommand("resumo", "Resumo geral da carteira"),
                BotCommand("vencidos", "Listar somente vencidos"),
                BotCommand("hoje", "Listar o que vence hoje"),
                BotCommand("buscar", "Buscar cliente, cidade, rua ou #ID"),
                BotCommand("rota", "Rota de cobrança por cidade/rua"),
                BotCommand("recebidos", "Pagamentos recebidos"),
                BotCommand("ver", "Abrir ficha de um contrato (/ver ID)"),
                BotCommand("extrato", "Extrato completo (/extrato ID)"),
                BotCommand("pagar", "Dar baixa (/pagar ID VALOR [obs])"),
                BotCommand("novocontrato", "Cadastrar novo contrato"),
                BotCommand("novocliente", "Cadastrar novo cliente"),
                BotCommand("pix", "Gerenciar chaves Pix"),
                BotCommand("backup", "Receber backup Excel (.xlsx)"),
                BotCommand("backupjson", "Receber backup JSON (.json)"),
                BotCommand("cancelar", "Cancelar operação atual"),
            ]
        )
    except Exception as exc:
        print(f"[WARN set_my_commands] {exc}", flush=True)


async def _on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    print("[BOT ERROR]", flush=True)
    traceback.print_exception(type(context.error), context.error, context.error.__traceback__)


def _registrar_handlers(app: Application) -> None:
    app.add_handler(CommandHandler(["start", "menu", "ajuda"], cmd_start))
    app.add_handler(CommandHandler("cancelar", cmd_cancelar))
    app.add_handler(CommandHandler("resumo", cmd_resumo))
    app.add_handler(CommandHandler(["cobrancas", "vencimentos"], cmd_cobrancas))
    app.add_handler(CommandHandler("vencidos", cmd_vencidos))
    app.add_handler(CommandHandler("hoje", cmd_hoje))
    app.add_handler(CommandHandler("rota", cmd_rota))
    app.add_handler(CommandHandler("recebidos", cmd_recebidos))
    app.add_handler(CommandHandler(["buscar", "saldo"], cmd_buscar))
    app.add_handler(CommandHandler("ver", cmd_ver))
    app.add_handler(CommandHandler("extrato", cmd_extrato))
    app.add_handler(CommandHandler("pagar", cmd_pagar))
    app.add_handler(CommandHandler("novocliente", cmd_novocliente))
    app.add_handler(CommandHandler("novocontrato", cmd_novocontrato))
    app.add_handler(CommandHandler("pix", cmd_pix))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("backupjson", cmd_backupjson))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_texto_livre))
    app.add_error_handler(_on_error)


async def _executar_webhook(base_url: str) -> None:
    import asyncio
    import signal
    import tornado.httpserver
    import tornado.web

    url_path, secret_token = _derivar_webhook_config()
    webhook_full_url = f"{base_url}/{url_path}"

    class _HealthTornadoHandler(tornado.web.RequestHandler):
        def get(self) -> None:
            self.set_status(200)
            self.set_header("Content-Type", "text/plain; charset=utf-8")
            self.finish("OK")

        def head(self) -> None:
            self.set_status(200)
            self.set_header("Content-Type", "text/plain; charset=utf-8")
            self.finish()

    class _WebhookTornadoHandler(tornado.web.RequestHandler):
        def initialize(self, ptb_app: Application, secret: str) -> None:
            self.ptb_app = ptb_app
            self.secret = secret

        async def post(self) -> None:
            header_secret = self.request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if self.secret and not hmac.compare_digest(header_secret, self.secret):
                self.set_status(403)
                self.finish("Forbidden")
                return
            try:
                data = json.loads(self.request.body.decode("utf-8"))
                update = Update.de_json(data, self.ptb_app.bot)
            except Exception as exc:
                print(f"[WEBHOOK PARSE ERROR] {exc}", flush=True)
                self.set_status(400)
                self.finish("Bad Request")
                return
            if update is not None:
                await self.ptb_app.update_queue.put(update)
            self.set_status(200)
            self.finish("OK")

    app = Application.builder().token(TOKEN).updater(None).build()
    _registrar_handlers(app)

    print(f"Iniciando bot em modo WEBHOOK (+ /health) na porta {PORT} ({url_path})...", flush=True)

    async with app:
        tornado_app = tornado.web.Application(
            [
                (r"/", _HealthTornadoHandler),
                (r"/health/?", _HealthTornadoHandler),
                (
                    rf"/{re.escape(url_path)}/?",
                    _WebhookTornadoHandler,
                    {"ptb_app": app, "secret": secret_token},
                ),
            ]
        )
        server = tornado.httpserver.HTTPServer(tornado_app)
        server.listen(PORT, address="0.0.0.0")

        await asyncio.to_thread(init_db)
        await app.start()
        try:
            await _post_init(app)
            try:
                await app.bot.set_webhook(
                    url=webhook_full_url,
                    secret_token=secret_token,
                    allowed_updates=Update.ALL_TYPES,
                    drop_pending_updates=False,
                )
                print("Webhook registrado com sucesso no Telegram.", flush=True)
            except Exception as exc:
                print(f"[WARN set_webhook] {exc}", flush=True)

            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except NotImplementedError:
                    pass

            await stop_event.wait()
            print("Encerrando servidor webhook...", flush=True)
        finally:
            server.stop()
            try:
                await server.close_all_connections()
            except Exception:
                pass
            await app.stop()


def main() -> None:
    if not TOKEN or not ALLOWED_USER_ID:
        raise RuntimeError("Defina TELEGRAM_BOT_TOKEN e ALLOWED_USER_ID nas variáveis de ambiente.")
    base_url = _normalizar_base_url(WEBHOOK_URL_RAW)
    if base_url and PORT > 0:
        import asyncio

        asyncio.run(_executar_webhook(base_url))
    else:
        init_db()
        app = Application.builder().token(TOKEN).post_init(_post_init).build()
        _registrar_handlers(app)
        _iniciar_healthcheck()
        print("Iniciando bot em modo POLLING...", flush=True)
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()