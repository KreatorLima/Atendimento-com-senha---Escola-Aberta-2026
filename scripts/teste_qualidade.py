#!/usr/bin/env python3
"""Verificações automatizadas do sistema SESI Atendimento.

Uso:
  python scripts/teste_qualidade.py
  python scripts/teste_qualidade.py --suite basico
  python scripts/teste_qualidade.py --suite carga --duracao-soak 30

Por segurança, o alvo padrão é local. Os cenários de carga fazem somente GETs.
Para testar um servidor remoto sob sua responsabilidade, passe --allow-remote.
Credenciais opcionais de teste: QA_ADMIN_USER/QA_ADMIN_PASSWORD,
QA_SECRETARIA_USER/QA_SECRETARIA_PASSWORD e QA_PORTARIA_USER/QA_PORTARIA_PASSWORD.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import http.cookiejar
import ipaddress
import json
import os
import re
import statistics
import sys
import threading
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener


class ClienteHTTP:
    def __init__(self, base: str, timeout: float = 5.0):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.cookies = http.cookiejar.CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))

    def requisitar(self, caminho: str, metodo: str = "GET", dados: dict | None = None):
        url = self.base + caminho
        corpo = urlencode(dados).encode("utf-8") if dados is not None else None
        cabecalhos = {"User-Agent": "SESI-QualityCheck/1.0", "Accept": "text/html,application/json,*/*"}
        if corpo is not None:
            cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
        pedido = Request(url, data=corpo, headers=cabecalhos, method=metodo)
        inicio = time.perf_counter()
        try:
            with self.opener.open(pedido, timeout=self.timeout) as resposta:
                corpo_resposta = resposta.read(2_000_000).decode("utf-8", errors="replace")
                return resposta.status, resposta.headers, corpo_resposta, resposta.geturl(), time.perf_counter() - inicio, None
        except HTTPError as erro:
            corpo_resposta = erro.read(2_000_000).decode("utf-8", errors="replace")
            return erro.code, erro.headers, corpo_resposta, erro.geturl(), time.perf_counter() - inicio, None
        except (URLError, TimeoutError, OSError) as erro:
            return 0, {}, "", url, time.perf_counter() - inicio, str(erro)


class AuditorHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = ""
        self.viewport = False
        self.title = False
        self.headings = 0
        self.images_sem_alt = 0
        self.controls_sem_nome = []
        self.labels_for = set()
        self.label_depth = 0
        self.assets = []
        self.inputs = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang", "")
        elif tag == "meta" and a.get("name", "").lower() == "viewport":
            self.viewport = True
        elif tag == "title":
            self.title = True
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings += 1
        elif tag == "img" and "alt" not in a:
            self.images_sem_alt += 1
        elif tag == "label":
            self.label_depth += 1
            if a.get("for"):
                self.labels_for.add(a["for"])
        elif tag in ("input", "select", "textarea"):
            if tag == "input" and a.get("type", "").lower() in ("hidden", "submit", "button", "reset"):
                return
            self.inputs += 1
            tem_nome = self.label_depth > 0 or a.get("id") in self.labels_for or bool(a.get("aria-label") or a.get("aria-labelledby"))
            if not tem_nome:
                self.controls_sem_nome.append(a.get("name") or a.get("id") or tag)
        elif tag == "link" and a.get("href"):
            self.assets.append(a["href"])
        elif tag == "script" and a.get("src"):
            self.assets.append(a["src"])

    def handle_endtag(self, tag):
        if tag == "label" and self.label_depth:
            self.label_depth -= 1


def registrar(resultados, categoria, nome, status, detalhe):
    resultados.append({"categoria": categoria, "teste": nome, "resultado": status, "detalhe": detalhe})
    simbolo = {"OK": "[OK]", "AVISO": "[AVISO]", "FALHA": "[FALHA]", "PULADO": "[PULADO]"}.get(status, "[-]")
    print(f"{simbolo} {categoria}: {nome} — {detalhe}")


def caminho_final(url: str) -> str:
    return urlparse(url).path


def pegar_csrf(html: str) -> str | None:
    achou = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)', html, re.I)
    if not achou:
        achou = re.search(r'value=["\']([^"\']+)["\'][^>]*name=["\']csrf_token["\']', html, re.I)
    return achou.group(1) if achou else None


def verificar_basico(cliente, resultados):
    print("\n== Funcionamento básico e usabilidade ==")
    status, _, _, final, _, erro = cliente.requisitar("/")
    ok = not erro and status == 200 and caminho_final(final) == "/login"
    registrar(resultados, "Usabilidade", "A página inicial leva ao login", "OK" if ok else "FALHA", f"HTTP {status}; destino {caminho_final(final)}" if not erro else erro)

    paginas = {}
    for rota in ("/login", "/tv"):
        st, headers, html, final, _, err = cliente.requisitar(rota)
        paginas[rota] = (st, headers, html, final)
        correto = not err and st == 200
        registrar(resultados, "Confiabilidade", f"Carregar {rota}", "OK" if correto else "FALHA", f"HTTP {st}" if not err else err)

    html_login = paginas["/login"][2]
    usable = all(x in html_login for x in ('name="usuario"', 'name="senha"', 'href="/tv"'))
    registrar(resultados, "Usabilidade", "Login oferece usuário, senha e acesso à TV", "OK" if usable else "FALHA", "Campos e atalho da TV encontrados" if usable else "Confira os campos e o atalho da TV")

    print("\n== Compatibilidade e acessibilidade básica ==")
    assets_vistos = set()
    for rota, (_, _, html, _) in paginas.items():
        auditor = AuditorHTML()
        auditor.feed(html)
        acessivel = bool(auditor.lang) and auditor.viewport and auditor.title and auditor.headings > 0 and auditor.images_sem_alt == 0 and not auditor.controls_sem_nome
        detalhe = f"idioma={'sim' if auditor.lang else 'não'}, viewport={'sim' if auditor.viewport else 'não'}, títulos={auditor.headings}, imagens sem alt={auditor.images_sem_alt}, campos sem rótulo={len(auditor.controls_sem_nome)}"
        registrar(resultados, "Acessibilidade", f"Estrutura HTML de {rota}", "OK" if acessivel else "AVISO", detalhe)
        compat = auditor.viewport and bool(auditor.lang)
        registrar(resultados, "Compatibilidade", f"Idioma e layout adaptável em {rota}", "OK" if compat else "AVISO", "lang e viewport presentes" if compat else "Verifique lang e meta viewport")
        for asset in auditor.assets:
            parsed = urlparse(asset)
            if not parsed.scheme and not parsed.netloc and asset not in assets_vistos:
                assets_vistos.add(asset)
                asset_path = parsed.path
                asset_status, _, _, _, _, asset_error = cliente.requisitar(asset_path)
                asset_ok = not asset_error and asset_status == 200
                registrar(resultados, "Compatibilidade", f"Recurso {asset_path}", "OK" if asset_ok else "AVISO", f"HTTP {asset_status}" if not asset_error else asset_error)

    print("\n== Segurança básica ==")
    for rota in ("/admin", "/admin/usuarios", "/emissao", "/atendimento"):
        st, _, _, final, _, err = cliente.requisitar(rota)
        bloqueado = not err and caminho_final(final) == "/login"
        registrar(resultados, "Segurança", f"Acesso sem login a {rota}", "OK" if bloqueado else "FALHA", f"bloqueado; HTTP final {st}" if bloqueado else (err or f"destino inesperado: {final}"))
    st, _, corpo, _, _, err = cliente.requisitar("/api/admin/metricas")
    api_ok = not err and st == 401 and '"ok":false' in re.sub(r"\s+", "", corpo).lower()
    registrar(resultados, "Segurança", "API de métricas sem login", "OK" if api_ok else "FALHA", f"HTTP {st}" if not err else err)

    sem_csrf = ClienteHTTP(cliente.base, cliente.timeout)
    st, _, _, _, _, err = sem_csrf.requisitar("/login", "POST", {"usuario": "teste", "senha": "senha-invalida"})
    csrf_ok = not err and st == 400
    registrar(resultados, "Segurança", "Login rejeita POST sem token CSRF", "OK" if csrf_ok else "FALHA", f"HTTP {st}; esperado 400" if not err else err)

    csrf = pegar_csrf(html_login)
    if csrf:
        st, _, corpo, _, _, err = cliente.requisitar("/login", "POST", {"csrf_token": csrf, "usuario": "' OR '1'='1", "senha": "senha-invalida"})
        injeção_ok = not err and st == 200 and "' OR '1'='1" not in corpo
        registrar(resultados, "Segurança", "Tentativa de injeção não autentica nem reflete o conteúdo", "OK" if injeção_ok else "FALHA", f"HTTP {st}; tentativa única com credencial inválida" if not err else err)
    else:
        registrar(resultados, "Segurança", "Tentativa de injeção no login", "PULADO", "não foi possível localizar o token CSRF")

    cookies = " ".join(c.value + str(getattr(c, "_rest", {})) for c in cliente.cookies) + " " + str(paginas["/login"][1].get("Set-Cookie", ""))
    cookie_seguro = "httponly" in cookies.lower() and "samesite" in cookies.lower()
    registrar(resultados, "Segurança", "Cookie de sessão com atributos de proteção", "OK" if cookie_seguro else "AVISO", "HttpOnly e SameSite identificados" if cookie_seguro else "atributos não apareceram no cookie recebido")

    print("\n== Perfis e autorização (credenciais de teste opcionais) ==")
    perfis = [("admin", "/admin"), ("secretaria", "/atendimento"), ("portaria", "/emissao")]
    for perfil, esperado in perfis:
        usuario = os.getenv(f"QA_{perfil.upper()}_USER")
        senha = os.getenv(f"QA_{perfil.upper()}_PASSWORD")
        if not usuario or not senha:
            registrar(resultados, "Segurança", f"Redirecionamento do perfil {perfil}", "PULADO", f"defina QA_{perfil.upper()}_USER e QA_{perfil.upper()}_PASSWORD para executar")
            continue
        sessao = ClienteHTTP(cliente.base, cliente.timeout)
        login_status, _, login_html, _, _, login_error = sessao.requisitar("/login")
        token = pegar_csrf(login_html)
        if login_error or not token:
            registrar(resultados, "Segurança", f"Login do perfil {perfil}", "FALHA", login_error or f"token ausente; HTTP {login_status}")
            continue
        st, _, _, final, _, err = sessao.requisitar("/login", "POST", {"csrf_token": token, "usuario": usuario, "senha": senha})
        certo = not err and st == 200 and caminho_final(final) == esperado
        registrar(resultados, "Segurança", f"Login do perfil {perfil} direciona corretamente", "OK" if certo else "FALHA", f"HTTP {st}; destino {caminho_final(final)}" if not err else err)


def benchmark(cliente, resultados, nome, requisicoes, trabalhadores):
    lock = threading.Lock()
    latencias = []
    erros = []
    def executar(_):
        c = ClienteHTTP(cliente.base, cliente.timeout)
        st, _, _, _, duracao, erro = c.requisitar("/login")
        with lock:
            latencias.append(duracao)
            if erro or st != 200:
                erros.append(erro or f"HTTP {st}")
    inicio = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=trabalhadores) as pool:
        list(pool.map(executar, range(requisicoes)))
    total = time.perf_counter() - inicio
    ordenadas = sorted(latencias)
    p95 = ordenadas[min(len(ordenadas) - 1, int(len(ordenadas) * .95))] if ordenadas else 0
    p50 = statistics.median(ordenadas) if ordenadas else 0
    vazao = len(latencias) / total if total else 0
    ok = len(erros) == 0
    registrar(resultados, nome, f"{requisicoes} GETs; {trabalhadores} simultâneos", "OK" if ok else "AVISO", f"erros={len(erros)}, p50={p50:.3f}s, p95={p95:.3f}s, vazão={vazao:.1f} req/s" + (f"; exemplo: {erros[0]}" if erros else ""))
    return len(erros), total


def verificar_carga(cliente, resultados, args):
    print("\n== Desempenho, carga, estresse, pico e resistência ==")
    benchmark(cliente, resultados, "Desempenho", 15, 1)
    benchmark(cliente, resultados, "Carga", args.requests_load, min(args.workers, 6))
    benchmark(cliente, resultados, "Estresse", args.requests_stress, min(args.workers, 10))
    benchmark(cliente, resultados, "Pico (spike)", args.requests_spike, min(args.workers, 20))

    fim = time.monotonic() + args.soak_seconds
    feitos = 0
    erros = 0
    lock = threading.Lock()
    def trabalhador():
        nonlocal feitos, erros
        c = ClienteHTTP(cliente.base, cliente.timeout)
        while time.monotonic() < fim:
            st, _, _, _, _, err = c.requisitar("/login")
            with lock:
                feitos += 1
                if err or st != 200:
                    erros += 1
            time.sleep(.15)
    antes = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(args.workers, 4)) as pool:
        futures = [pool.submit(trabalhador) for _ in range(min(args.workers, 4))]
        for future in futures:
            future.result()
    registrar(resultados, "Resistência (soak)", f"Execução por {time.monotonic() - antes:.1f}s", "OK" if erros == 0 else "AVISO", f"requisições={feitos}, erros={erros}, trabalhadores={min(args.workers, 4)}")


def verificar_recuperacao(cliente, resultados):
    print("\n== Confiabilidade e recuperação ==")
    status_lista = []
    for _ in range(5):
        st, _, _, _, _, err = cliente.requisitar("/login")
        status_lista.append(st if not err else 0)
    ok = all(s == 200 for s in status_lista)
    registrar(resultados, "Confiabilidade", "Cinco consultas consecutivas ao login", "OK" if ok else "FALHA", f"respostas HTTP: {status_lista}")
    st, _, _, _, _, err = cliente.requisitar("/tv")
    ok = not err and st == 200
    registrar(resultados, "Recuperação", "Aplicação continua respondendo após os cenários", "OK" if ok else "FALHA", f"HTTP {st}" if not err else err)


def alvo_seguro(base: str, permitir_remoto: bool) -> bool:
    host = urlparse(base).hostname
    if not host:
        return False
    if host.lower() in ("localhost", "localhost.localdomain"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        local = ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        local = host.lower().endswith(".localhost")
    return local or permitir_remoto


def main():
    parser = argparse.ArgumentParser(description="Verificações de qualidade do sistema de atendimento SESI.")
    parser.add_argument("--alvo", default="http://127.0.0.1:5000", help="URL base; padrão: http://127.0.0.1:5000")
    parser.add_argument("--suite", choices=("completo", "basico", "carga"), default="completo", help="cenários completos, básicos ou somente de carga")
    parser.add_argument("--allow-remote", action="store_true", help="permite alvo fora da máquina/rede local; use somente em sistema seu")
    parser.add_argument("--timeout", type=float, default=5.0, help="timeout de cada requisição em segundos")
    parser.add_argument("--workers", type=int, default=20, help="limite de trabalhadores simultâneos; máximo 20")
    parser.add_argument("--requests-load", type=int, default=40, help="quantidade de GETs no cenário de carga; máximo 500")
    parser.add_argument("--requests-stress", type=int, default=60, help="quantidade de GETs no cenário de estresse; máximo 500")
    parser.add_argument("--requests-spike", type=int, default=20, help="quantidade de GETs no pico; máximo 100")
    parser.add_argument("--duracao-soak", dest="soak_seconds", type=int, default=20, help="duração do soak em segundos; máximo 600")
    parser.add_argument("--relatorio", help="caminho opcional para salvar relatório JSON")
    args = parser.parse_args()

    alvo = args.alvo.rstrip("/")
    parsed = urlparse(alvo)
    if parsed.scheme not in ("http", "https") or not alvo_seguro(alvo, args.allow_remote):
        print("Alvo recusado. Use localhost/rede privada ou --allow-remote para um servidor sob sua responsabilidade.", file=sys.stderr)
        return 2
    if not (1 <= args.workers <= 20 and 1 <= args.timeout <= 60 and 1 <= args.requests_load <= 500 and 1 <= args.requests_stress <= 500 and 1 <= args.requests_spike <= 100 and 1 <= args.soak_seconds <= 600):
        parser.error("Limites ultrapassados; consulte --help.")

    print(f"Alvo: {alvo} | suíte: {args.suite} | somente consultas GET nos cenários de carga")
    cliente = ClienteHTTP(alvo, args.timeout)
    resultados = []
    if args.suite != "carga":
        verificar_basico(cliente, resultados)
    if args.suite in ("completo", "carga"):
        verificar_carga(cliente, resultados, args)
    if args.suite != "basico":
        verificar_recuperacao(cliente, resultados)

    contagem = {s: sum(1 for r in resultados if r["resultado"] == s) for s in ("OK", "AVISO", "FALHA", "PULADO")}
    print("\n== Resumo ==")
    print(" | ".join(f"{chave}: {valor}" for chave, valor in contagem.items()))
    if args.relatorio:
        relatorio = {"alvo": alvo, "suite": args.suite, "gerado_em_utc": datetime.now(timezone.utc).isoformat(), "resumo": contagem, "resultados": resultados}
        destino = Path(args.relatorio)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Relatório JSON salvo em: {destino.resolve()}")
    return 1 if contagem["FALHA"] else 0


if __name__ == "__main__":
    raise SystemExit(main())