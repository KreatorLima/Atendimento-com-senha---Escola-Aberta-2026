async function carregarMetricas(){
  const resposta=await fetch('/api/admin/metricas',{headers:{'Accept':'application/json'}});
  if(resposta.status===401){window.location.href='/login';return;}
  const m=await resposta.json();
  if(!resposta.ok){throw new Error(m.erro||'Não foi possível carregar os indicadores.');}
  document.getElementById('hoje').textContent=m.hoje;
  document.getElementById('semana').textContent=m.semana;
  document.getElementById('mes').textContent=m.mes;
  document.getElementById('concluidos').textContent=m.concluidos_hoje;
  document.getElementById('atualizado').textContent='Atualizado às '+new Date(m.atualizado_em).toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
  const horaLabels=Array.from({length:24},(_,h)=>String(h).padStart(2,'0')+'h');
  const hMax=Math.max(...m.por_hora), picos=m.horarios_pico||[];
  document.getElementById('picoHorario').textContent=hMax?'Horário de pico: '+picos.join(', ')+' ('+m.quantidade_no_pico+' senha'+(m.quantidade_no_pico===1?'':'s')+')':'Ainda não há atendimentos registrados hoje.';
  if(window.chartHoras)window.chartHoras.destroy();
  window.chartHoras=new Chart(document.getElementById('graficoHoras'),{type:'bar',data:{labels:horaLabels,datasets:[{data:m.por_hora,backgroundColor:'#e30613',borderRadius:5}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,ticks:{precision:0}}}}});
  const paleta=['#e30613','#0a192f','#2563eb','#059669','#d97706','#7c3aed'], maior=m.assuntos[0]?.total||0;
  document.getElementById('assuntos').innerHTML=m.assuntos.map((a,i)=>'<div><div class="flex justify-between gap-3 text-sm mb-1"><span>'+escapar(a.nome)+'</span><strong>'+a.total+'</strong></div><div class="h-2 bg-slate-100 rounded-full overflow-hidden"><div class="h-full rounded-full" style="width:'+(maior?100*a.total/maior:0)+'%;background:'+paleta[i]+'"></div></div></div>').join('');
  if(window.chartDias)window.chartDias.destroy();
  window.chartDias=new Chart(document.getElementById('graficoDias'),{type:'line',data:{labels:m.ultimos_7_dias.map(d=>new Date(d.data+'T12:00:00').toLocaleDateString('pt-BR',{weekday:'short',day:'2-digit'})),datasets:[{data:m.ultimos_7_dias.map(d=>d.total),borderColor:'#e30613',backgroundColor:'rgba(227,6,19,.12)',fill:true,tension:.3}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,ticks:{precision:0}}}}});
  const estados=[['Aguardando',m.situacao_hoje.aguardando,'#d97706'],['Em atendimento',m.situacao_hoje.chamada,'#2563eb'],['Finalizadas',m.situacao_hoje.finalizada,'#059669']], total=m.hoje||1;
  document.getElementById('situacao').innerHTML=estados.map(([nome,qtd,cor])=>'<div><div class="flex justify-between text-sm mb-1"><span>'+nome+'</span><strong>'+qtd+'</strong></div><div class="h-2 bg-slate-100 rounded-full overflow-hidden"><div class="h-full rounded-full" style="width:'+100*qtd/total+'%;background:'+cor+'"></div></div></div>').join('');
  document.getElementById('totalGeral').textContent='Total de senhas no histórico: '+m.total_historico;
}
function escapar(valor){return String(valor).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
carregarMetricas().catch(e=>{document.getElementById('atualizado').textContent=e.message;});
setInterval(()=>carregarMetricas().catch(()=>{}),15000);
