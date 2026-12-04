import hmac
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, time, timedelta
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
from flask_socketio import SocketIO, emit
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "atendimentos.db"
TIMEZONE = ZoneInfo("America/Sao_Paulo")
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
socketio = SocketIO(app, cors_allowed_origins=os.environ.get("CORS_ORIGINS", "*"))
ADMIN_USER = os.environ.get("ADMIN_USER", "admin").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
TIPOS = {
    "M": "Matrícula / Rematrícula (M)",
    "S": "Secretaria Escola SESI (S)",
    "F": "Financeiro / Mensalidades (F)",
    "C": "Coordenação Pedagógica (C)",
    "U": "Carteirinha / Uniforme (U)",
    "O": "Outros Assuntos (O)",
}
STATUS_VALIDOS = {"aguardando", "chamada", "finalizada"}
NOME_MAXIMO = 120
DETALHE_MAXIMO = 200


class ErroValidacao(ValueError):
    pass


def agora_local():
    return datetime.now(TIMEZONE)


def conectar_banco():
    db = sqlite3.connect(DATABASE, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 15000")
    return db


def inicializar_banco():
    with conectar_banco() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("""
            CREATE TABLE IF NOT EXISTS atendimentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                senha TEXT NOT NULL UNIQUE,
                tipo TEXT NOT NULL,
                especificacao TEXT NOT NULL DEFAULT '',
                responsavel TEXT NOT NULL,
                aluno TEXT NOT NULL,
                dataHora TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'aguardando'
                    CHECK(status IN ('aguardando', 'chamada', 'finalizada')),
                guiche TEXT NOT NULL DEFAULT '',
                created_at TEXT
            )
        """)
        colunas = {r["name"] for r in db.execute("PRAGMA table_info(atendimentos)")}
        if "created_at" not in colunas:
            db.execute("ALTER TABLE atendimentos ADD COLUMN created_at TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS idx_atendimentos_created_at ON atendimentos(created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_atendimentos_status ON atendimentos(status)")
        linhas_antigas = db.execute(
            "SELECT id, dataHora FROM atendimentos WHERE created_at IS NULL OR created_at = ''"
        ).fetchall()
        for linha in linhas_antigas:
            try:
                dt = datetime.strptime(linha["dataHora"], "%d/%m/%Y - %H:%M").replace(tzinfo=TIMEZONE)
                iso = dt.isoformat(timespec="seconds")
            except (TypeError, ValueError):
                iso = agora_local().isoformat(timespec="seconds")
            db.execute("UPDATE atendimentos SET created_at = ? WHERE id = ?", (iso, linha["id"]))
        db.execute("""
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL UNIQUE,
                senha_hash TEXT NOT NULL,
                papel TEXT NOT NULL CHECK(papel IN ('admin', 'secretaria', 'portaria')),
                ativo INTEGER NOT NULL DEFAULT 1 CHECK(ativo IN (0, 1)),
                criado_em TEXT NOT NULL
            )
        """)
        definicao_usuarios = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='usuarios'").fetchone()[0]
        if "papel IN ('admin')" in definicao_usuarios:
            db.execute("""CREATE TABLE usuarios_novos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL UNIQUE,
                senha_hash TEXT NOT NULL,
                papel TEXT NOT NULL CHECK(papel IN ('admin', 'secretaria', 'portaria')),
                ativo INTEGER NOT NULL DEFAULT 1 CHECK(ativo IN (0, 1)),
                criado_em TEXT NOT NULL
            )""")
            db.execute("""INSERT INTO usuarios_novos(id, usuario, senha_hash, papel, ativo, criado_em)
                          SELECT id, usuario, senha_hash, papel, ativo, criado_em FROM usuarios""")
            db.execute("DROP TABLE usuarios")
            db.execute("ALTER TABLE usuarios_novos RENAME TO usuarios")
        if ADMIN_USER and ADMIN_PASSWORD:
            db.execute(
                """INSERT OR IGNORE INTO usuarios(usuario, senha_hash, papel, criado_em)
                   VALUES (?, ?, 'admin', ?)""",
                (ADMIN_USER, generate_password_hash(ADMIN_PASSWORD), agora_local().isoformat(timespec="seconds")),
            )


def listar_senhas():
    with conectar_banco() as db:
        rows = db.execute("SELECT * FROM atendimentos ORDER BY id").fetchall()
    return [dict(row) for row in rows]


def validar_texto(valor, campo, minimo=2, maximo=NOME_MAXIMO):
    if not isinstance(valor, str):
        raise ErroValidacao(f"Informe {campo}.")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in valor):
        raise ErroValidacao(f"{campo.capitalize()} contém caracteres inválidos.")
    limpo = " ".join(valor.split())
    if len(limpo) < minimo:
        raise ErroValidacao(f"{campo.capitalize()} deve ter pelo menos {minimo} caracteres.")
    if len(limpo) > maximo:
        raise ErroValidacao(f"{campo.capitalize()} deve ter no máximo {maximo} caracteres.")
    if any(ord(char) < 32 for char in limpo):
        raise ErroValidacao(f"{campo.capitalize()} contém caracteres inválidos.")
    return limpo


def validar_id(valor):
    if isinstance(valor, bool):
        raise ErroValidacao("Identificador de senha inválido.")
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        raise ErroValidacao("Identificador de senha inválido.")
    if numero < 1 or str(numero) != str(valor).strip():
        raise ErroValidacao("Identificador de senha inválido.")
    return numero


def exigir_admin(funcao):
    @wraps(funcao)
    def protegida(*args, **kwargs):
        if session.get("papel") != "admin":
            if request.path.startswith("/api/"):
                return jsonify(ok=False, erro="Acesso restrito ao administrador."), 401
            return redirect(url_for("login", proxima=request.path))
        return funcao(*args, **kwargs)
    return protegida


def emitir_lista():
    socketio.emit("atualizar_lista_senhas", listar_senhas(), to="operadores")


def carregar_data(valor):
    return datetime.fromisoformat(valor).astimezone(TIMEZONE)


def gerar_metricas():
    agora = agora_local()
    hoje = agora.date()
    inicio_semana = hoje - timedelta(days=hoje.weekday())
    inicio_mes = hoje.replace(day=1)
    inicio_historico = hoje - timedelta(days=6)
    with conectar_banco() as db:
        inicio_consulta = min(inicio_mes, inicio_semana)
        registros = db.execute(
            """SELECT tipo, status, created_at FROM atendimentos
               WHERE created_at >= ? ORDER BY created_at""",
            (datetime.combine(inicio_consulta, time.min, TIMEZONE).isoformat(timespec="seconds"),),
        ).fetchall()
        ultimos_dias_rows = db.execute(
            """SELECT substr(created_at, 1, 10) AS dia, COUNT(*) AS total
               FROM atendimentos WHERE created_at >= ? GROUP BY dia""",
            (datetime.combine(inicio_historico, time.min, TIMEZONE).isoformat(timespec="seconds"),),
        ).fetchall()
        total_geral = db.execute("SELECT COUNT(*) FROM atendimentos").fetchone()[0]

    eventos_mes = []
    for row in registros:
        try:
            quando = carregar_data(row["created_at"])
        except (TypeError, ValueError):
            continue
        eventos_mes.append((quando, row["tipo"], row["status"]))

    registros_hoje = [(dt, tipo, status) for dt, tipo, status in eventos_mes if dt.date() == hoje]
    registros_semana = [(dt, tipo, status) for dt, tipo, status in eventos_mes if dt.date() >= inicio_semana]
    por_hora = [0] * 24
    for dt, _, _ in registros_hoje:
        por_hora[dt.hour] += 1
    maior_hora = max(por_hora, default=0)
    horarios_pico = [f"{hora:02d}:00" for hora, total in enumerate(por_hora) if total == maior_hora and maior_hora]
    contagem_tipos = {codigo: 0 for codigo in TIPOS}
    for _, tipo, _ in eventos_mes:
        for codigo, nome in TIPOS.items():
            if tipo == nome:
                contagem_tipos[codigo] += 1
                break
    hoje_status = {status: sum(1 for _, _, atual in registros_hoje if atual == status) for status in STATUS_VALIDOS}
    dias = {row["dia"]: row["total"] for row in ultimos_dias_rows}
    serie_dias = [
        {"data": (inicio_historico + timedelta(days=i)).isoformat(),
         "total": dias.get((inicio_historico + timedelta(days=i)).isoformat(), 0)}
        for i in range(7)
    ]
    return {
        "hoje": len(registros_hoje),
        "semana": len(registros_semana),
        "mes": len(eventos_mes),
        "concluidos_hoje": hoje_status["finalizada"],
        "por_hora": por_hora,
        "horarios_pico": horarios_pico,
        "quantidade_no_pico": maior_hora,
        "assuntos": [{"codigo": codigo, "nome": TIPOS[codigo], "total": total}
                     for codigo, total in sorted(contagem_tipos.items(), key=lambda item: (-item[1], item[0]))],
        "ultimos_7_dias": serie_dias,
        "situacao_hoje": hoje_status,
        "total_historico": total_geral,
        "atualizado_em": agora.isoformat(timespec="seconds"),
    }


inicializar_banco()


@app.route("/")
def inicio():
    if session.get("papel") == "admin":
        return redirect(url_for("dashboard"))
    if session.get("papel") == "portaria":
        return redirect(url_for("emissao"))
    if session.get("papel") == "secretaria":
        return redirect(url_for("atendimento"))
    return redirect(url_for("login"))


@app.route("/emissao")
def emissao():
    if session.get("papel") not in ("admin", "portaria"):
        return redirect(url_for("login", proxima="/emissao"))
    return render_template("emissao.html")


@app.route("/atendimento")
def atendimento():
    if session.get("papel") not in ("admin", "secretaria"):
        return redirect(url_for("login", proxima="/atendimento"))
    return render_template("atendimento.html")


@app.route("/tv")
def tv():
    return render_template("tv.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("papel") == "admin":
        return redirect(url_for("dashboard"))
    if session.get("papel") == "portaria":
        return redirect(url_for("emissao"))
    if session.get("papel") == "secretaria":
        return redirect(url_for("atendimento"))
    if not session.get("csrf_token"):
        session["csrf_token"] = secrets.token_urlsafe(32)
    if request.method == "POST":
        if not hmac.compare_digest(request.form.get("csrf_token", ""), session.get("csrf_token", "")):
            return "Requisição inválida. Atualize a página e tente novamente.", 400
        usuario = request.form.get("usuario", "").strip()
        senha = request.form.get("senha", "")
        with conectar_banco() as db:
            registro = db.execute(
                "SELECT id, usuario, senha_hash, papel FROM usuarios WHERE usuario = ? AND ativo = 1",
                (usuario,),
            ).fetchone()
        valido = bool(registro and check_password_hash(registro["senha_hash"], senha))
        if valido:
            session.clear()
            session["usuario_id"] = registro["id"]
            session["usuario"] = registro["usuario"]
            session["papel"] = registro["papel"]
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            destino = request.args.get("proxima", "")
            if destino.startswith("/") and not destino.startswith("//"):
                if destino == "/admin" and registro["papel"] != "admin":
                    return redirect(url_for("emissao"))
                if destino == "/emissao" and registro["papel"] not in ("admin", "portaria"):
                    return redirect(url_for("emissao"))
                if destino == "/atendimento" and registro["papel"] not in ("admin", "secretaria"):
                    return redirect(url_for("atendimento"))
                return redirect(destino)
            return redirect(url_for("dashboard") if registro["papel"] == "admin" else url_for("emissao") if registro["papel"] == "portaria" else url_for("atendimento"))
        flash("Usuário ou senha incorretos.", "erro")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    if not session.get("papel"):
        return redirect(url_for("login"))
    if not hmac.compare_digest(request.form.get("csrf_token", ""), session.get("csrf_token", "")):
        return "Requisição inválida.", 400
    session.clear()
    return redirect(url_for("login"))


@app.route("/admin")
@exigir_admin
def dashboard():
    return render_template("dashboard.html")


@app.route("/admin/usuarios", methods=["GET", "POST"])
@exigir_admin
def usuarios_admin():
    if request.method == "POST":
        if not hmac.compare_digest(request.form.get("csrf_token", ""), session.get("csrf_token", "")):
            return "Requisição inválida.", 400
        usuario = request.form.get("usuario", "").strip().lower()
        senha = request.form.get("senha", "")
        papel = request.form.get("papel", "")
        if not re.fullmatch(r"[a-z0-9._-]{3,40}", usuario):
            flash("O usuário deve ter de 3 a 40 caracteres: letras, números, ponto, hífen ou sublinhado.", "erro")
        elif len(senha) < 8 or len(senha) > 128:
            flash("A senha deve ter entre 8 e 128 caracteres.", "erro")
        elif papel not in ("admin", "secretaria", "portaria"):
            flash("Selecione um perfil válido.", "erro")
        else:
            try:
                with conectar_banco() as db:
                    db.execute(
                        "INSERT INTO usuarios(usuario, senha_hash, papel, criado_em) VALUES (?, ?, ?, ?)",
                        (usuario, generate_password_hash(senha), papel, agora_local().isoformat(timespec="seconds")),
                    )
                flash("Usuário cadastrado com sucesso.", "sucesso")
            except sqlite3.IntegrityError:
                flash("Esse nome de usuário já está em uso.", "erro")
        return redirect(url_for("usuarios_admin"))
    with conectar_banco() as db:
        usuarios = [dict(row) for row in db.execute(
            "SELECT id, usuario, papel, ativo, criado_em FROM usuarios ORDER BY usuario"
        ).fetchall()]
    return render_template("usuarios.html", usuarios=usuarios)


@app.route("/admin/usuarios/<int:usuario_id>/estado", methods=["POST"])
@exigir_admin
def alterar_estado_usuario(usuario_id):
    if not hmac.compare_digest(request.form.get("csrf_token", ""), session.get("csrf_token", "")):
        return "Requisição inválida.", 400
    if usuario_id == session.get("usuario_id"):
        flash("Não é possível desativar a própria conta.", "erro")
        return redirect(url_for("usuarios_admin"))
    with conectar_banco() as db:
        alvo = db.execute("SELECT papel, ativo FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        if not alvo:
            flash("Usuário não encontrado.", "erro")
        elif alvo["papel"] == "admin" and alvo["ativo"]:
            quantidade_admins = db.execute(
                "SELECT COUNT(*) FROM usuarios WHERE papel='admin' AND ativo=1"
            ).fetchone()[0]
            if quantidade_admins <= 1:
                flash("Mantenha pelo menos um administrador ativo.", "erro")
            else:
                db.execute("UPDATE usuarios SET ativo=0 WHERE id=?", (usuario_id,))
                flash("Conta desativada.", "sucesso")
        else:
            novo_estado = 0 if alvo["ativo"] else 1
            db.execute("UPDATE usuarios SET ativo=? WHERE id=?", (novo_estado, usuario_id))
            flash("Conta atualizada.", "sucesso")
    return redirect(url_for("usuarios_admin"))


@app.route("/api/admin/metricas")
@exigir_admin
def api_metricas():
    return jsonify(gerar_metricas())


@app.errorhandler(404)
def nao_encontrado(_erro):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, erro="Recurso não encontrado."), 404
    return "Página não encontrada.", 404


@app.errorhandler(500)
def erro_interno(_erro):
    app.logger.exception("Erro interno no servidor")
    if request.path.startswith("/api/"):
        return jsonify(ok=False, erro="Ocorreu um erro interno. Tente novamente."), 500
    return "Ocorreu um erro interno.", 500


@socketio.on("connect")
def handle_connect():
    perfil = session.get("papel")
    if perfil in ("admin", "secretaria", "portaria"):
        from flask_socketio import join_room
        join_room("operadores")
        emit("atualizar_lista_senhas", listar_senhas())


@socketio.on("emitir_senha")
def handle_emitir_senha(dados):
    if session.get("papel") not in ("admin", "portaria"):
        return {"ok": False, "erro": "Entre com uma conta autorizada para emitir senhas."}
    try:
        if not isinstance(dados, dict):
            raise ErroValidacao("Dados de atendimento inválidos.")
        codigo = dados.get("tipo")
        if not isinstance(codigo, str) or codigo not in TIPOS:
            raise ErroValidacao("Selecione um assunto válido.")
        responsavel = validar_texto(dados.get("responsavel"), "nome do responsável")
        aluno = validar_texto(dados.get("aluno"), "nome do aluno")
        especificacao = dados.get("especificacao", "")
        if not isinstance(especificacao, str):
            raise ErroValidacao("A descrição do assunto é inválida.")
        especificacao = " ".join(especificacao.split())
        if codigo == "O":
            especificacao = validar_texto(especificacao, "assunto", minimo=3, maximo=DETALHE_MAXIMO)
        elif especificacao:
            raise ErroValidacao("A descrição só deve ser informada para Outros Assuntos.")
    except ErroValidacao as erro:
        return {"ok": False, "erro": str(erro)}

    momento = agora_local()
    data_hora = momento.strftime("%d/%m/%Y - %H:%M")
    try:
        with conectar_banco() as db:
            db.execute("BEGIN IMMEDIATE")
            anterior = db.execute(
                "SELECT MAX(CAST(substr(senha, 3) AS INTEGER)) FROM atendimentos WHERE senha LIKE ?",
                (f"{codigo}-%",),
            ).fetchone()[0] or 0
            numero = anterior + 1
            senha = f"{codigo}-{numero:03d}"
            db.execute(
                """INSERT INTO atendimentos
                   (senha, tipo, especificacao, responsavel, aluno, dataHora, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'aguardando', ?)""",
                (senha, TIPOS[codigo], especificacao, responsavel, aluno, data_hora, momento.isoformat(timespec="seconds")),
            )
    except sqlite3.Error:
        app.logger.exception("Falha ao salvar novo atendimento")
        return {"ok": False, "erro": "Não foi possível salvar a senha. Tente novamente."}
    emitir_lista()
    return {"ok": True, "senha": senha}


@socketio.on("chamar_senha")
def handle_chamar_senha(dados):
    if session.get("papel") != "admin":
        return {"ok": False, "erro": "Somente um administrador pode chamar senhas."}
    try:
        if not isinstance(dados, dict):
            raise ErroValidacao("Dados inválidos.")
        senha_id = validar_id(dados.get("id"))
        guiche = validar_texto(dados.get("guiche", "Guichê 01"), "guichê", minimo=1, maximo=40)
    except ErroValidacao as erro:
        return {"ok": False, "erro": str(erro)}
    with conectar_banco() as db:
        db.execute("BEGIN IMMEDIATE")
        registro = db.execute("SELECT * FROM atendimentos WHERE id = ?", (senha_id,)).fetchone()
        if not registro:
            return {"ok": False, "erro": "Senha não encontrada."}
        if registro["status"] != "aguardando":
            return {"ok": False, "erro": "Só é possível chamar uma senha que está aguardando."}
        db.execute("UPDATE atendimentos SET status = 'chamada', guiche = ? WHERE id = ?", (guiche, senha_id))
        chamada = dict(db.execute("SELECT * FROM atendimentos WHERE id = ?", (senha_id,)).fetchone())
    emit("senha_chamada_tv", chamada, broadcast=True)
    emitir_lista()
    return {"ok": True}


@socketio.on("finalizar_senha")
def handle_finalizar_senha(dados):
    if session.get("papel") != "admin":
        return {"ok": False, "erro": "Somente um administrador pode finalizar atendimentos."}
    try:
        if not isinstance(dados, dict):
            raise ErroValidacao("Dados inválidos.")
        senha_id = validar_id(dados.get("id"))
    except ErroValidacao as erro:
        return {"ok": False, "erro": str(erro)}
    with conectar_banco() as db:
        db.execute("BEGIN IMMEDIATE")
        registro = db.execute("SELECT status FROM atendimentos WHERE id = ?", (senha_id,)).fetchone()
        if not registro:
            return {"ok": False, "erro": "Senha não encontrada."}
        if registro["status"] != "chamada":
            return {"ok": False, "erro": "Só é possível finalizar uma senha em atendimento."}
        db.execute("UPDATE atendimentos SET status = 'finalizada' WHERE id = ?", (senha_id,))
    emitir_lista()
    return {"ok": True}


if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=False)
