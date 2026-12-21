import hashlib
import hmac
import html
import io
import json
import os
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

import pandas as pd
from sqlalchemy.orm import joinedload, selectinload
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from database import AjusteSaldo, Cliente, Contrato, Pagamento, SessionLocal, init_db
from financeiro import arredondar, calcular_evolucao_saldo, parse_valor_brl

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USER_ID = int(os.getenv("ALLOWED_USER_ID", "0").strip() or "0")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
PORT = int(os.getenv("PORT", "0").strip() or "0")
WEBHOOK_URL_RAW = (os.getenv("WEBHOOK_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")).strip()
WEBHOOK_SECRET_RAW = os.getenv("WEBHOOK_SECRET", "").strip()


def hoje_brasil() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Fortaleza")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


def norm_busca(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).strip().lower()


def fmt_brl(valor) -> str:
    v = float(valor or 0)
    sinal = "-" if v < 0 else ""
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {texto}"


def esc(texto: str) -> str:
    return html.escape(str(texto or ""))


def autorizado(update: Update) -> bool:
    user = update.effective_user
    if not user or not ALLOWED_USER_ID:
        return False
    return user.id == ALLOWED_USER_ID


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

    def log_message(self, format, *args):
        return


def _iniciar_healthcheck() -> None:
    if PORT > 0:
        srv = HTTPServer(("0.0.0.0", PORT), _HealthHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()


def _carregar_contratos():
    with SessionLocal() as db:
        return (
            db.query(Contrato)
            .options(
                joinedload(Contrato.cliente),
                selectinload(Contrato.pagamentos),
                selectinload(Contrato.ajustes),
            )
            .order_by(Contrato.id.desc())
            .all()
        )


def _calcular_contrato(c: Contrato, hoje: date) -> dict:
    pags = [{"data": p.data_pagamento, "valor": p.valor, "obs": p.observacao or ""} for p in c.pagamentos]
    ajs = [{"data": a.data_ajuste, "tipo": a.tipo, "valor": a.valor, "motivo": a.motivo or ""} for a in c.ajustes]
    return calcular_evolucao_saldo(
        valor_inicial=c.valor_inicial,
        taxa_percentual=c.taxa_juros,
        data_inicio=c.data_inicio,
        periodicidade=c.periodicidade,
        pagamentos=pags,
        data_referencia=hoje,
        ajustes=ajs,
    )


async def _enviar_saldo(update: Update, termo: str) -> None:
    termo_n = norm_busca(termo)
    if not termo_n:
        await update.message.reply_text(
            "Uso: <code>/saldo João</code>, <code>/saldo cidade</code> ou <code>/saldo 1</code>",
            parse_mode="HTML",
        )
        return

    hoje = hoje_brasil()
    linhas = []
    for c in _carregar_contratos():
        alvo = norm_busca(
            f"{c.cliente.nome} {c.cliente.cidade or ''} {c.cliente.rua or ''} {c.descricao or ''}"
        )
        if termo_n.isdigit() and str(c.id) != termo_n and termo_n not in alvo:
            continue
        if not termo_n.isdigit() and termo_n not in alvo:
            continue
        r = _calcular_contrato(c, hoje)
        status = "Quitado" if r["situacao"] == "quitado" else ("Vencido" if r["situacao"] == "vencido" else "Em aberto")
        local_txt = f" — {esc(c.cliente.cidade)}" if c.cliente.cidade else ""
        linhas.append(
            f"• <b>#{c.id} {esc(c.cliente.nome)}</b>{local_txt} ({status})\n"
            f"  Saldo: <b>{fmt_brl(r['saldo_devedor'])}</b> | "
            f"Cobrança: {fmt_brl(r['valor_cobranca'])} ({r['data_cobranca'].strftime('%d/%m/%Y')})"
        )

    if not linhas:
        await update.message.reply_text("Nenhum contrato encontrado para esse filtro.")
        return

    texto = "\n\n".join(linhas[:15])
    await update.message.reply_text(texto[:4000], parse_mode="HTML")


async def _enviar_vencimentos(update: Update) -> None:
    hoje = hoje_brasil()
    itens = []
    for c in _carregar_contratos():
        r = _calcular_contrato(c, hoje)
        if r["situacao"] != "quitado":
            itens.append(
                (r["data_cobranca"], r["situacao"], c.id, c.cliente.nome, c.cliente.cidade or "", r["valor_cobranca"])
            )

    itens.sort(key=lambda x: x[0])
    if not itens:
        await update.message.reply_text("Nenhum contrato em aberto com vencimento pendente.")
        return

    linhas = []
    for dt, sit, cid, nome, cidade, juro in itens[:12]:
        tag = "🔴" if sit == "vencido" else ("🟠" if sit == "hoje" else "🟢")
        cid_txt = f" ({esc(cidade)})" if cidade else ""
        linhas.append(f"{tag} {dt.strftime('%d/%m/%Y')} — <b>#{cid} {esc(nome)}</b>{cid_txt}: {fmt_brl(juro)}")
    texto = "<b>Próximos vencimentos:</b>\n\n" + "\n".join(linhas)
    await update.message.reply_text(texto[:4000], parse_mode="HTML")


async def _preparar_confirmacao_pagamento(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cid: int,
    valor: Decimal,
    data_pag: date,
    obs: str,
) -> None:
    with SessionLocal() as db:
        c = db.query(Contrato).options(joinedload(Contrato.cliente)).filter(Contrato.id == cid).first()
        if not c:
            await update.message.reply_text(f"Contrato #{cid} não encontrado.")
            return
        nome_cli = c.cliente.nome

    context.user_data["pag_pendente"] = {
        "cid": cid,
        "valor": str(arredondar(valor)),
        "obs": obs.strip() or "Lançado via Telegram",
        "data": data_pag.isoformat(),
    }
    teclado = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirmar", callback_data="confirmar_pag"),
                InlineKeyboardButton("❌ Cancelar", callback_data="cancelar_pag"),
            ]
        ]
    )
    await update.message.reply_text(
        f"Confirmar pagamento de <b>{fmt_brl(valor)}</b> no contrato "
        f"<b>#{cid} ({esc(nome_cli)})</b>?\n"
        f"Data: {data_pag.strftime('%d/%m/%Y')}\n"
        f"Obs.: {esc(obs or 'Lançado via Telegram')}",
        reply_markup=teclado,
        parse_mode="HTML",
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    ia_status = "ativada" if GEMINI_API_KEY else "desativada (opcional)"
    modo = "webhook" if (_normalizar_base_url(WEBHOOK_URL_RAW) and PORT > 0) else "polling"
    await update.message.reply_text(
        "<b>Gestor de Contratos — Bot conectado ao banco</b>\n\n"
        "Comandos:\n"
        "• <code>/saldo &lt;nome, cidade ou ID&gt;</code> — consultar saldo\n"
        "• <code>/vencimentos</code> — próximos vencimentos\n"
        "• <code>/pagar &lt;ID&gt; &lt;VALOR&gt; [obs]</code> — lançar pagamento\n"
        "• <code>/backup</code> — receber backup Excel (.xlsx)\n\n"
        f"Modo: <i>{modo}</i> | IA de texto livre: <i>{ia_status}</i>",
        parse_mode="HTML",
    )


async def cmd_saldo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await _enviar_saldo(update, " ".join(context.args))


async def cmd_vencimentos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await _enviar_vencimentos(update)


async def cmd_pagar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    if len(context.args) < 2:
        await update.message.reply_text(
            "Uso: <code>/pagar &lt;ID&gt; &lt;VALOR&gt; [obs]</code>\nEx.: <code>/pagar 1 500,00 Pix</code>",
            parse_mode="HTML",
        )
        return
    try:
        cid = int(context.args[0].replace("#", ""))
        valor = parse_valor_brl(context.args[1])
        if valor <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text(
            "ID ou valor inválido. Exemplo: <code>/pagar 1 500,00 Pix</code>",
            parse_mode="HTML",
        )
        return

    obs = " ".join(context.args[2:]).strip() or "Lançado via Telegram"
    await _preparar_confirmacao_pagamento(update, context, cid, valor, hoje_brasil(), obs)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not autorizado(update):
        await query.answer()
        return
    await query.answer()

    if query.data == "cancelar_pag":
        context.user_data.pop("pag_pendente", None)
        await query.edit_message_text("Pagamento cancelado.")
        return

    if query.data == "confirmar_pag":
        dados = context.user_data.pop("pag_pendente", None)
        if not dados:
            await query.edit_message_text("Nenhum pagamento pendente para confirmar.")
            return
        with SessionLocal() as db:
            db.add(
                Pagamento(
                    contrato_id=dados["cid"],
                    data_pagamento=date.fromisoformat(dados["data"]),
                    valor=Decimal(dados["valor"]),
                    observacao=dados["obs"],
                )
            )
            db.commit()
        await query.edit_message_text(
            f"✅ Pagamento de <b>{fmt_brl(dados['valor'])}</b> gravado no banco (contrato #{dados['cid']}).",
            parse_mode="HTML",
        )


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update):
        return
    await update.message.reply_text("Gerando backup completo...")
    hoje = hoje_brasil()
    contratos = _carregar_contratos()
    with SessionLocal() as db:
        clientes = [
            {
                "id": x.id,
                "nome": x.nome,
                "cpf_cnpj": x.cpf_cnpj,
                "telefone": x.telefone,
                "email": x.email,
                "cidade": x.cidade,
                "rua": x.rua,
            }
            for x in db.query(Cliente).all()
        ]
        pagamentos = [
            {
                "id": x.id,
                "contrato_id": x.contrato_id,
                "data_pagamento": str(x.data_pagamento),
                "valor": float(x.valor),
                "observacao": x.observacao,
            }
            for x in db.query(Pagamento).all()
        ]
        ajustes = [
            {
                "id": x.id,
                "contrato_id": x.contrato_id,
                "data_ajuste": str(x.data_ajuste),
                "tipo": x.tipo,
                "valor": float(x.valor),
                "motivo": x.motivo,
            }
            for x in db.query(AjusteSaldo).all()
        ]

    resumo_rows = []
    contratos_rows = []
    for c in contratos:
        r = _calcular_contrato(c, hoje)
        contratos_rows.append(
            {
                "id": c.id,
                "cliente_id": c.cliente_id,
                "descricao": c.descricao,
                "data_inicio": str(c.data_inicio),
                "valor_inicial": float(c.valor_inicial),
                "taxa_juros": float(c.taxa_juros),
                "periodicidade": c.periodicidade,
            }
        )
        resumo_rows.append(
            {
                "ID": c.id,
                "Cliente": c.cliente.nome,
                "Saldo Atual": float(r["saldo_devedor"]),
                "Situação": r["situacao"],
                "Data Cobrança": str(r["data_cobranca"]),
                "Valor Cobrança": float(r["valor_cobranca"]),
            }
        )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(resumo_rows).to_excel(writer, sheet_name="Resumo_Saldos", index=False)
        pd.DataFrame(clientes).to_excel(writer, sheet_name="Clientes", index=False)
        pd.DataFrame(contratos_rows).to_excel(writer, sheet_name="Contratos", index=False)
        pd.DataFrame(pagamentos).to_excel(writer, sheet_name="Pagamentos", index=False)
        pd.DataFrame(ajustes).to_excel(writer, sheet_name="Ajustes", index=False)
    buf.seek(0)

    nome_arq = f"backup_contratos_{hoje.strftime('%Y%m%d')}.xlsx"
    await update.message.reply_document(document=buf, filename=nome_arq)


def _interpretar_com_ia(texto: str, hoje: date) -> dict:
    from google import genai
    from google.genai import types

    schema = {
        "type": "OBJECT",
        "properties": {
            "acao": {
                "type": "STRING",
                "enum": ["consultar_saldo", "listar_vencimentos", "registrar_pagamento", "desconhecido"],
            },
            "contrato_id": {"type": "INTEGER", "nullable": True},
            "termo_busca": {"type": "STRING", "nullable": True},
            "valor": {"type": "NUMBER", "nullable": True},
            "data_pagamento": {"type": "STRING", "nullable": True},
            "observacao": {"type": "STRING", "nullable": True},
        },
        "required": ["acao"],
    }

    with SessionLocal() as db:
        contratos = (
            db.query(Contrato)
            .options(joinedload(Contrato.cliente))
            .order_by(Contrato.id.desc())
            .limit(40)
            .all()
        )
        resumo = [
            {
                "id": c.id,
                "cliente": c.cliente.nome,
                "cidade": c.cliente.cidade or "",
                "descricao": c.descricao or "",
            }
            for c in contratos
        ]

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"Hoje é {hoje.isoformat()} (America/Fortaleza). "
        f"Contratos: {json.dumps(resumo, ensure_ascii=False)}\n"
        f"Interprete em JSON estrito a mensagem: \"{texto}\".\n"
        "Regras: nunca invente valor; se houver dúvida de contrato, deixe contrato_id nulo e preencha termo_busca."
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


async def on_texto_livre(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not autorizado(update) or not update.message or not update.message.text:
        return
    if not GEMINI_API_KEY:
        await update.message.reply_text(
            "Use os comandos <code>/saldo</code>, <code>/vencimentos</code>, <code>/pagar</code> ou <code>/backup</code>.",
            parse_mode="HTML",
        )
        return

    hoje = hoje_brasil()
    try:
        dados = _interpretar_com_ia(update.message.text.strip(), hoje)
    except Exception:
        await update.message.reply_text("Falha ao interpretar via IA. Tente usar os comandos diretos.")
        return

    acao = dados.get("acao")
    if acao == "listar_vencimentos":
        await _enviar_vencimentos(update)
        return
    if acao == "consultar_saldo":
        await _enviar_saldo(update, dados.get("termo_busca") or "")
        return
    if acao == "registrar_pagamento":
        valor_raw = dados.get("valor")
        cid = dados.get("contrato_id")
        termo = (dados.get("termo_busca") or "").strip()

        with SessionLocal() as db:
            candidatos = []
            if cid:
                c = db.query(Contrato).options(joinedload(Contrato.cliente)).filter(Contrato.id == int(cid)).first()
                if c:
                    candidatos = [c]
            elif termo:
                candidatos = (
                    db.query(Contrato)
                    .options(joinedload(Contrato.cliente))
                    .join(Cliente)
                    .filter(Cliente.nome.ilike(f"%{termo}%"))
                    .all()
                )

        if len(candidatos) > 1:
            lista = "\n".join(f"• #{c.id} — {esc(c.cliente.nome)}" for c in candidatos[:8])
            await update.message.reply_text(
                f"Encontrei mais de um contrato. Use <code>/pagar ID valor</code>:\n{lista}",
                parse_mode="HTML",
            )
            return
        if not candidatos or valor_raw is None or float(valor_raw) <= 0:
            await update.message.reply_text(
                "Não identifiquei contrato e valor com segurança. Ex.: <code>/pagar 1 500 Pix</code>",
                parse_mode="HTML",
            )
            return

        dt_str = dados.get("data_pagamento") or hoje.isoformat()
        try:
            dt_pag = date.fromisoformat(dt_str)
        except ValueError:
            dt_pag = hoje

        await _preparar_confirmacao_pagamento(
            update,
            context,
            candidatos[0].id,
            arredondar(valor_raw),
            dt_pag,
            (dados.get("observacao") or "Via Telegram").strip(),
        )
        return

    await update.message.reply_text(
        "Não entendi. Use <code>/saldo</code>, <code>/vencimentos</code>, <code>/pagar</code> ou <code>/backup</code>.",
        parse_mode="HTML",
    )


def main() -> None:
    if not TOKEN or not ALLOWED_USER_ID:
        raise RuntimeError("Defina TELEGRAM_BOT_TOKEN e ALLOWED_USER_ID nas variáveis de ambiente.")
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler(["start", "ajuda"], cmd_start))
    app.add_handler(CommandHandler("saldo", cmd_saldo))
    app.add_handler(CommandHandler("vencimentos", cmd_vencimentos))
    app.add_handler(CommandHandler("pagar", cmd_pagar))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_texto_livre))

    base_url = _normalizar_base_url(WEBHOOK_URL_RAW)
    if base_url and PORT > 0:
        url_path, secret_token = _derivar_webhook_config()
        webhook_full_url = f"{base_url}/{url_path}"
        print(f"Iniciando bot em modo WEBHOOK na porta {PORT} ({url_path})...", flush=True)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=url_path,
            webhook_url=webhook_full_url,
            secret_token=secret_token,
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=False,
        )
    else:
        _iniciar_healthcheck()
        print("Iniciando bot em modo POLLING...", flush=True)
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()