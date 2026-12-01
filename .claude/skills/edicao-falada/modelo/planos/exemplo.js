// Exemplo de gramática da edição falada. Tudo ancorado em PALAVRA (Z.ti), nunca em segundo solto: se a
// decupagem mudar, o motion acompanha. Troque as palavras ('produto', 'custa') pelas do seu roteiro.
Z.roteiro = Z.roteiro || [];
Z.cena = Z.cena || ((fn) => Z.roteiro.push(fn));

// 1. Legenda palavra a palavra (frente, o filme inteiro)
Z.cena(() => {
  let L;
  Z.plano({
    id: 'legenda', camada: 'frente', inicio: 0, fim: 1e9, z: 50,
    montar(el) { L = Z.legendaFalada(); el.append(L.host); },
    seek(t) { Z.legendaFaladaSeek(L, t); },
  });
});

// 2. Palavra-chave ATRÁS da pessoa: assentada no alto da cabeça, o cabelo cobre só a base das letras no miolo
//    (é isso que vende o "atrás"). Na altura dos olhos a cabeça esconde a palavra inteira: ilegível.
//    Entra letra a letra subindo quando a palavra é dita; sai descendo. Uma linha, ajustada à área segura.
Z.cena(() => {
  const t0 = Z.ti('produto'), t1 = t0 + 2.4;
  let box, letras, tam;
  Z.plano({
    id: 'atras', camada: 'atras', inicio: t0 - 0.05, fim: t1 + 0.6, z: 10,
    montar(el) {
      const larg = Z.SEGURO.x1 - Z.SEGURO.x0;
      box = Z.div(el, { left: Z.SEGURO.x0 + 'px', width: larg + 'px', textAlign: 'center', whiteSpace: 'nowrap',
        fontFamily: 'var(--titulo)', fontWeight: '800', lineHeight: '1', letterSpacing: '-0.02em',
        color: Z.COR.destaque, textTransform: 'uppercase', fontSize: '100px' });
      box.textContent = 'produto novo';
      tam = Math.floor(100 * (larg * 0.96) / box.scrollWidth);     // cabe na largura segura, sem quebrar
      box.style.fontSize = tam + 'px';
      letras = M.splitChars(box);
      letras.forEach((s) => { if (s.textContent === ' ') s.style.width = '0.28em'; });
    },
    seek(t) {
      const r = Z.segura(Z.rosto, t, 1) || { y: Z.H * 0.33, h: Z.H * 0.2 };
      const topoCabeca = r.y - r.h * 0.85;                         // caixa do rosto vai da testa ao queixo; o cabelo sobe mais
      box.style.top = Math.max(Z.SEGURO.y0, topoCabeca - tam * 0.6) + 'px';
      letras.forEach((s, i) => {
        const e = M.spring(t - t0 - i * 0.025, 3.2, 0.62);
        const sai = M.E.sai(M.prog(t, t1 + i * 0.012, t1 + 0.35 + i * 0.012));
        s.style.transform = `translateY(${((1 - e) * 0.6 + sai * 0.5) * tam}px)`;
        s.style.opacity = e > 0.01 && sai < 0.99 ? 1 : 0;
      });
    },
  });
});

// 3. Preço preso ao ombro: uma linha sai do ombro e abre a placa. Acompanha o corpo quadro a quadro.
Z.cena(() => {
  const t0 = Z.ti('custa'), t1 = Z.tf_('mês') + 0.5;
  let linha, placa;
  Z.plano({
    id: 'preco', camada: 'frente', inicio: t0, fim: t1 + 0.4, z: 30,
    montar(el) {
      linha = Z.div(el, { height: '4px', background: '#fff', transformOrigin: '0 50%' });
      placa = Z.div(el, { padding: '14px 22px', background: '#fff', color: '#111', borderRadius: '14px',
        fontFamily: 'var(--titulo)', fontWeight: '750', fontSize: Math.round(Z.W * 0.052) + 'px', whiteSpace: 'nowrap',
        transformOrigin: '0% 50%' });
      placa.textContent = 'R$ 1.500/mês';
    },
    seek(t) {
      const om = Z.segura((x) => Z.pose(x, 12) || Z.pose(x, 11), t, 0.5);   // ombro (o que estiver visível)
      if (!om) { linha.style.display = placa.style.display = 'none'; return; }
      linha.style.display = placa.style.display = '';
      const abre = M.spring(t - t0, 3.0, 0.7), fecha = M.E.sai(M.prog(t, t1, t1 + 0.3));
      const comp = Z.W * 0.12 * abre * (1 - fecha);
      const ang = -28 * Math.PI / 180;
      Object.assign(linha.style, { left: om.x + 'px', top: om.y + 'px', width: comp + 'px', transform: `rotate(-28deg)` });
      const px = om.x + Math.cos(ang) * comp, py = om.y + Math.sin(ang) * comp;
      const s = M.spring(t - t0 - 0.12, 3.4, 0.6) * (1 - fecha);
      Object.assign(placa.style, { left: Math.min(px, Z.SEGURO.x1 - Z.W * 0.42) + 'px', top: (py - Z.W * 0.05) + 'px',
        transform: `scale(${Math.max(0.001, s)})` });
    },
    som(S) { S.pop?.(t0 + 0.12); },
  });
});

// 4. Ponto preso na ponta do indicador (só aparece quando a mão está visível). Base para "desenhar no ar".
Z.cena(() => {
  let dot;
  Z.plano({
    id: 'dedo', camada: 'frente', inicio: 0, fim: 1e9, z: 40,
    montar(el) { dot = Z.div(el, { width: '26px', height: '26px', borderRadius: '50%', background: Z.COR.destaque }); },
    seek(t) {
      const p = Z.mao(t, 'dir', 'indicador') || Z.mao(t, 'esq', 'indicador');
      dot.style.display = p ? '' : 'none';
      if (p) dot.style.transform = `translate(${p.x - 13}px, ${p.y - 13}px)`;
    },
  });
});
