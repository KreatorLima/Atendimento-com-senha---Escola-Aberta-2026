(() => {
  const root = document.documentElement;
  let salvo = null;
  try { salvo = localStorage.getItem('tema-sesi'); } catch (_) {}
  const preferido = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  const aplicar = tema => {
    root.dataset.theme = tema;
    try { localStorage.setItem('tema-sesi', tema); } catch (_) {}
    document.querySelectorAll('[data-theme-toggle]').forEach(botao => {
      const escuro = tema === 'dark';
      botao.setAttribute('aria-pressed', String(escuro));
      botao.setAttribute('aria-label', escuro ? 'Ativar tema claro' : 'Ativar tema escuro');
      const legenda = botao.querySelector('[data-theme-label]');
      if (legenda) legenda.textContent = escuro ? 'Tema claro' : 'Tema escuro';
      const icone = botao.querySelector('.theme-toggle__icon');
      if (icone) icone.textContent = escuro ? '☼' : '☾';
    });
  };
  aplicar(salvo === 'dark' || salvo === 'light' ? salvo : preferido);
  document.addEventListener('DOMContentLoaded', () => {
    aplicar(root.dataset.theme);
    document.querySelectorAll('[data-theme-toggle]').forEach(botao => {
      botao.addEventListener('click', () => aplicar(root.dataset.theme === 'dark' ? 'light' : 'dark'));
    });
  });
})();