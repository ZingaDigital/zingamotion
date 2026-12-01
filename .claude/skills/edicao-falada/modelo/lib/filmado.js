// Ponte entre a análise (dados/*.json) e o filme seek(t). Carrega uma vez em ready; depois só consulta por quadro.
// Nada aqui guarda estado entre quadros: rosto, mão e palavra do instante t saem de tabelas pré-calculadas.
(function () {
  const Z = window.Z;
  const q = new URLSearchParams(location.search);
  Z.CAMADA = q.get('camada');          // 'atras' | 'frente' | null (prévia: tudo)
  Z.ALFA = q.has('alfa');
  Z.D = {};
  // Roteiro: cada arquivo de planos/ registra uma cena; ela roda depois dos dados carregados,
  // para os planos poderem se ancorar em palavras (Z.ti('produto')).
  Z.roteiro = [];
  Z.cena = (fn) => Z.roteiro.push(fn);

  const carrega = (nome) => fetch(`dados/${nome}.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null);

  // Lê os dados da análise e ajusta o tamanho do filme ao da base filmada.
  Z.carregaDados = async () => {
    const [palavras, rosto, pontos, meta, enquadre, fotos] = await Promise.all(
      ['palavras', 'rosto', 'pontos', 'meta', 'enquadre', 'fotos'].map(carrega));
    Object.assign(Z.D, { palavras, rosto, pontos, meta, enquadre, fotos });
    const ref = rosto || pontos;
    if (!ref) throw new Error('dados/rosto.json não existe: rode rosto.py na base antes de animar');
    Z.FPS = ref.fps;
    Z.QUADROS = (rosto ? rosto.quadros.length : pontos.quadros);
    if (ref.largura !== Z.W || ref.altura !== Z.H) {       // a base manda no tamanho, não o ?formato=
      Z.W = ref.largura; Z.H = ref.altura;
      Z.SEGURO = Z.H > Z.W ? { x0: 64, x1: Z.W - 140, y0: 220, y1: Z.H - 420 } : { x0: 80, x1: Z.W - 80, y0: 60, y1: Z.H - 60 };
    }
    Z.PAL = palavras ? palavras.palavras : [];
    return Z.QUADROS / Z.FPS;
  };

  // ---------- tempo ----------
  Z.quadro = (t) => Math.max(0, Math.min(Z.QUADROS - 1, Math.round(t * Z.FPS)));
  const norm = (s) => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '');
  // índice da n-ésima palavra que bate com o texto (sem acento, sem pontuação). Ancore os planos em palavra, não em segundo.
  Z.acha = (texto, n = 1) => {
    const alvo = norm(texto);
    let k = 0;
    for (let i = 0; i < Z.PAL.length; i++) if (norm(Z.PAL[i].p) === alvo && ++k === n) return i;
    throw new Error(`palavra "${texto}" (${n}ª) não está em dados/palavras.json`);
  };
  Z.ti = (texto, n = 1) => Z.PAL[Z.acha(texto, n)].i;   // instante em que a palavra começa
  Z.tf_ = (texto, n = 1) => Z.PAL[Z.acha(texto, n)].f;  // instante em que termina
  Z.palavraEm = (t) => { for (let i = 0; i < Z.PAL.length; i++) if (t >= Z.PAL[i].i && t < Z.PAL[i].f) return i; return -1; };

  // ---------- corpo (px do filme, ou null quando não foi visto) ----------
  Z.rosto = (t) => {
    const r = Z.D.rosto && Z.D.rosto.quadros[Z.quadro(t)];
    return r ? { x: r[0] * Z.W, y: r[1] * Z.H, w: r[2] * Z.W, h: r[3] * Z.H, olhos: r[4] * Z.H } : null;
  };
  Z.DEDO = { pulso: 0, polegar: 4, indicador: 8, medio: 12, anelar: 16, minimo: 20 };
  // lado = 'esq'|'dir' (lado da TELA em que a mão apareceu); ponto = número 0..20 ou nome de Z.DEDO
  Z.mao = (t, lado = 'dir', ponto = 'indicador') => {
    const m = Z.D.pontos && Z.D.pontos.maos && Z.D.pontos.maos[lado] && Z.D.pontos.maos[lado][Z.quadro(t)];
    if (!m) return null;
    const k = typeof ponto === 'number' ? ponto : Z.DEDO[ponto];
    return { x: m[k * 2] * Z.W, y: m[k * 2 + 1] * Z.H };
  };
  // pose: 0 nariz, 11/12 ombros (esq/dir da PESSOA), 13/14 cotovelos, 15/16 pulsos, 23/24 quadris
  Z.pose = (t, k) => {
    const p = Z.D.pontos && Z.D.pontos.pose && Z.D.pontos.pose[Z.quadro(t)];
    return p && p[k * 3 + 2] > 0.5 ? { x: p[k * 3] * Z.W, y: p[k * 3 + 1] * Z.H } : null;
  };
  // ponto do rosto pelo nome de rosto_indices (nariz, testa, queixo, iris_tela_esq, labio_sup...)
  Z.rostoPonto = (t, nome) => {
    const P = Z.D.pontos;
    const r = P && P.rosto && P.rosto[Z.quadro(t)];
    if (!r) return null;
    const idx = Array.isArray(P.rosto_indices) ? P.rosto_indices.indexOf(nome) : Object.keys(P.rosto_indices).indexOf(nome);
    return idx < 0 ? null : { x: r[idx * 2] * Z.W, y: r[idx * 2 + 1] * Z.H };
  };
  // segura o último ponto conhecido por até `max` s quando o rastreio some (mão sai do quadro por 3 quadros)
  Z.segura = (fn, t, max = 0.25) => {
    for (let d = 0; d <= max; d += 1 / Z.FPS) { const p = fn(t - d); if (p) return p; }
    return null;
  };

  // ---------- camadas ----------
  // Um plano diz em que camada mora: 'atras' (entre o fundo e a pessoa recortada) ou 'frente' (padrão).
  Z.naCamada = (p) => !Z.CAMADA || (p.camada || 'frente') === Z.CAMADA;

  // ---------- legenda palavra a palavra ----------
  // Regras fixas: corpo pequeno e proporcional; palavras e linhas próximas; dentro da área segura do Reels
  // (abaixo da faixa de topo, longe da coluna de botões); linhas curtas; sem contorno (contorno em fonte
  // variável mostra as costuras internas das letras): leitura vem de uma placa escura discreta atrás da linha.
  Z.legendaFalada = ({ tam, maxCar = 22, linhas = 2, pausa = 0.35, y, cor = '#fff', corAtiva, placa = 'rgba(10,10,12,.62)' } = {}) => {
    tam = tam || Math.round(Z.W * 0.046);           // ~50 px em 1080 de largura
    const grupos = [];                                // telas de legenda: quebram em pausa, pontuação ou espaço
    let atual = [], car = 0;
    Z.PAL.forEach((p, i) => {
      const ant = Z.PAL[i - 1];
      // não deixa a última palavra da frase órfã numa tela sozinha: tolera até 8 caracteres a mais
      const cabe = car + p.p.length + 1 <= maxCar * linhas || (/[.?!]$/.test(p.p) && car + p.p.length + 1 <= maxCar * linhas + 8);
      const quebra = atual.length && (p.i - ant.f > pausa || /[.?!]$/.test(ant.p) || !cabe);
      if (quebra) { grupos.push(atual); atual = []; car = 0; }
      atual.push(i); car += p.p.length + 1;
    });
    if (atual.length) grupos.push(atual);
    const host = Z.div(null, { left: '0px', top: '0px', width: Z.W + 'px', height: Z.H + 'px', pointerEvents: 'none' });
    const L = { host, grupos, tam, els: [] };
    for (const g of grupos) {
      const box = Z.div(host, { left: Z.SEGURO.x0 + 'px', width: (Z.SEGURO.x1 - Z.SEGURO.x0) + 'px',
        bottom: (Z.H - (y ?? Z.SEGURO.y1)) + 'px', textAlign: 'left', lineHeight: '1.16', display: 'none' });
      const spans = g.map((i) => {
        const s = document.createElement('span');
        s.textContent = Z.PAL[i].p;
        Object.assign(s.style, { display: 'inline-block', marginRight: '0.22em', fontFamily: 'var(--interface)',
          fontWeight: '650', fontSize: tam + 'px', letterSpacing: '-0.01em', color: cor, padding: '0.04em 0.16em',
          background: placa, borderRadius: '0.18em', transformOrigin: '50% 70%' });
        box.append(s);
        return s;
      });
      L.els.push({ box, spans, ini: Z.PAL[g[0]].i, fim: Z.PAL[g[g.length - 1]].f });
    }
    L.corAtiva = corAtiva || Z.COR.destaque;
    return L;
  };
  Z.legendaFaladaSeek = (L, t, { segura = 0.45 } = {}) => {
    L.els.forEach((e, k) => {
      const prox = L.els[k + 1];
      const fim = Math.min(e.fim + segura, prox ? prox.ini - 0.04 : 1e9);   // some antes da próxima entrar: nunca duas telas
      const vis = t >= e.ini - 0.04 && t < fim;
      e.box.style.display = vis ? '' : 'none';
      if (!vis) return;
      e.spans.forEach((s, j) => {
        const p = Z.PAL[L.grupos[k][j]];
        const ent = M.prog(t, p.i - 0.04, p.i + 0.1);             // a palavra entra quando é dita
        const mola = M.spring(Math.max(0, t - p.i + 0.04), 5.5, 0.55);
        s.style.visibility = ent > 0 ? 'visible' : 'hidden';
        s.style.transform = `translateY(${(1 - mola) * 0.18 * L.tam}px) scale(${0.94 + 0.06 * mola})`;
        s.style.color = t >= p.i && t < p.f + 0.08 ? L.corAtiva : '#fff';
      });
    });
  };
})();
