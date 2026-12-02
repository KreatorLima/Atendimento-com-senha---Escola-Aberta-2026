# Sistema de Senhas para Escola Aberta 2026

Aplicação Flask com SQLite para emissão, chamada e acompanhamento de senhas.

## Perfis e entrada no sistema

A página inicial \`/\` abre o login. O botão **Abrir painel da TV** leva diretamente à rota pública \`/tv\`.

- **Admin**: dashboard, cadastro/desativação de usuários e painel de atendimento.
- **Secretaria**: emissão de senhas.
- **Portaria**: emissão de senhas.

O administrador cadastra as contas em **Usuários**, dentro da dashboard. Usuários e senhas não podem ser cadastrados publicamente. As senhas são armazenadas com hash e precisam ter pelo menos 8 caracteres.

## Primeiro acesso administrativo

Defina as credenciais do administrador antes da primeira execução, no PowerShell:
\`\`\`powershell
$env:ADMIN_USER = "admin"
$env:ADMIN_PASSWORD = "defina-uma-senha-forte"
$env:FLASK_SECRET_KEY = "defina-uma-chave-aleatoria-longa"
.\.venv\Scripts\python.exe app.py
\`\`\`

Se essas variáveis não estiverem definidas, o sistema não cria automaticamente uma conta administrativa. A chave da sessão será gerada aleatoriamente e mudará ao reiniciar o servidor.

## Backend

- Validação server-side dos campos e das transições de estado.
- SQLite com transações, índices, migração dos registros antigos e horários de Brasília.
- Endpoint de métricas protegido: \`/api/admin/metricas\`.
- Somente usuários autenticados recebem a fila completa. A tela pública da TV recebe os eventos de chamada.

## Iniciar no Windows

\`\`\`powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
\`\`\`

Acesse \`http://localhost:5000\`. Banco em \`atendimentos.db\`.
