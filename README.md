# Sistema de Senhas para Escola Aberta 2026

Aplicação Flask com banco SQLite para emissão, chamada e acompanhamento de senhas.

## Perfis e entrada

A página inicial (`/`) abre o login. O botão **Abrir painel da TV** leva à rota pública `/tv`.

- **Admin**: dashboard, indicadores, cadastro e gerenciamento de usuários e painel de atendimento.
- **Secretaria**: painel de atendimentos.
- **Portaria**: emissão de senhas.

O administrador cadastra as contas em **Usuários**, dentro da dashboard. As senhas são armazenadas com hash e precisam ter pelo menos 8 caracteres.

## Primeiro acesso administrativo

Defina as credenciais do administrador antes da primeira execução, no PowerShell:

```powershell
$env:ADMIN_USER = "admin"
$env:ADMIN_PASSWORD = "defina-uma-senha-forte"
$env:FLASK_SECRET_KEY = "defina-uma-chave-aleatoria-longa"
.\.venv\Scripts\python.exe app.py
```

Sem essas variáveis, o sistema não cria automaticamente uma conta administrativa. A chave da sessão é gerada aleatoriamente e muda ao reiniciar o servidor.

## Backend

- Validação server-side dos campos e das transições de estado.
- SQLite com transações, índices, migração dos registros antigos e horários de Brasília.
- Endpoint de métricas protegido: `/api/admin/metricas`.
- Somente usuários autenticados recebem a fila completa. A tela pública da TV recebe os eventos de chamada.

## Iniciar no Windows

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Acesse `http://localhost:5000`. O banco fica em `atendimentos.db`.

## Testes de qualidade

Com o sistema em execução, rode a suíte completa contra o servidor local:

```powershell
python scripts/teste_qualidade.py --suite completo --relatorio relatorios/qualidade.json
```

A suíte cobre verificações básicas de desempenho, carga, estresse, pico, resistência, segurança, usabilidade, compatibilidade, confiabilidade, recuperação e acessibilidade. Os cenários de carga fazem consultas GET e usam limites moderados. Para conferir opções, rode `python scripts/teste_qualidade.py --help`.

Por padrão, o script aceita somente endereços locais ou de rede privada. Para outro endereço, use `--allow-remote` apenas em um servidor sob sua responsabilidade. Verificações de perfil podem usar credenciais de teste definidas nas variáveis `QA_ADMIN_USER`/`QA_ADMIN_PASSWORD`, `QA_SECRETARIA_USER`/`QA_SECRETARIA_PASSWORD` e `QA_PORTARIA_USER`/`QA_PORTARIA_PASSWORD`.