const socket = io();
const formCadastro = document.getElementById('formCadastro');
const campoOutrosContainer = document.getElementById('campoOutrosContainer');
const especificacaoOutros = document.getElementById('especificacaoOutros');
let aguardandoImpressao = false;
let senhaEmitida = null;
function verificarOutrosOpcao() {
    const outros = document.getElementById('tipoAtendimento').value === 'O';
    campoOutrosContainer.classList.toggle('hidden', !outros);
    especificacaoOutros.required = outros;
    if (!outros) especificacaoOutros.value = '';
}
function escaparHtml(valor) {
    return String(valor ?? '').replace(/[&<>"']/g, caractere => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[caractere]));
}
function mostrarErro(mensagem) {
    let aviso = document.getElementById('erroEmissao');
    if (!aviso) {
        aviso = document.createElement('p');
        aviso.id = 'erroEmissao';
        aviso.setAttribute('role', 'alert');
        aviso.className = 'text-sm font-semibold text-red-700 bg-red-50 border border-red-200 rounded-lg p-3';
        formCadastro.prepend(aviso);
    }
    aviso.textContent = mensagem;
}
formCadastro.addEventListener('submit', function(e) {
    e.preventDefault();
    const dados = {
        responsavel: document.getElementById('nomeResponsavel').value,
        aluno: document.getElementById('nomeAluno').value,
        tipo: document.getElementById('tipoAtendimento').value,
        especificacao: especificacaoOutros.value
    };
    const botao = formCadastro.querySelector('button[type="submit"]');
    botao.disabled = true;
    socket.emit('emitir_senha', dados, function(resposta) {
        botao.disabled = false;
        if (!resposta || !resposta.ok) {
            mostrarErro(resposta?.erro || 'Não foi possível emitir a senha. Verifique a conexão e tente novamente.');
            return;
        }
        document.getElementById('erroEmissao')?.remove();
        senhaEmitida = resposta.senha;
        aguardandoImpressao = true;
        formCadastro.reset();
        verificarOutrosOpcao();
    });
});
socket.on('atualizar_lista_senhas', function(senhas) {
    if (!senhas || senhas.length === 0) return;
    const lista = document.getElementById('listaHistorico');
    lista.innerHTML = '';
    senhas.slice(-5).reverse().forEach(item => {
        const li = document.createElement('li');
        li.className = 'bg-sesi-navyLight p-3 rounded-lg border border-slate-700/60 flex justify-between items-center';
        li.innerHTML = '<div class="overflow-hidden pr-2"><div class="text-xs font-bold text-slate-200 truncate">' + escaparHtml(item.responsavel) + '</div><div class="text-[10px] text-red-400 font-semibold truncate">' + escaparHtml(item.tipo) + '</div></div><span class="text-xs font-black text-red-400 bg-red-950/40 px-2 py-1 rounded border border-red-900/50">' + escaparHtml(item.senha) + '</span>';
        lista.appendChild(li);
    });
    if (!aguardandoImpressao || !senhaEmitida) return;
    const ultimo = senhas.find(item => item.senha === senhaEmitida);
    if (!ultimo) return;
    aguardandoImpressao = false;
    senhaEmitida = null;
    document.getElementById('senhaDestaque').innerText = ultimo.senha;
    document.getElementById('tipoDestaque').innerText = ultimo.tipo;
    document.getElementById('printSenha').innerText = ultimo.senha;
    document.getElementById('printTipo').innerText = ultimo.tipo;
    document.getElementById('printResponsavel').innerText = ultimo.responsavel;
    document.getElementById('printAluno').innerText = ultimo.aluno;
    document.getElementById('printDataHora').innerText = ultimo.dataHora;
    setTimeout(() => window.print(), 100);
});
