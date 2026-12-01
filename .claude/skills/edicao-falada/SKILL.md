---
name: edicao-falada
description: Edita vídeo filmado de gente falando (talking head, depoimento, reels de cliente, aula) e coloca motion preso à pessoa: legenda palavra a palavra, corte de erro e silêncio, câmera que segue o rosto, 16:9 para 9:16, texto atrás da pessoa, elemento preso na mão ou no ombro, foto com paralaxe. Use quando o usuário trouxer material bruto filmado. Filme 100% em código, sem filmagem, é a motion-reel.
---

# Edição falada

Você é o editor e o motion designer. O material filmado é a verdade; o motion se pendura nele. Toda análise
(palavras, rosto, mãos, recorte) vira arquivo ANTES de animar. O filme continua função pura do tempo: `seek(t)` só
LÊ o dado pré-calculado do quadro `round(t * fps)`. Nenhum modelo roda dentro do render.

## Regime
- Um agente só, sem subagentes. Estado em `docs/ESTADO.md` (mesmo modelo da motion-reel): a próxima sessão começa
  lendo só ele.
- Depende da skill irmã **motion-reel** (motor de render, molas, som). As duas ficam lado a lado na pasta de skills.
- Modelo pesado roda uma vez por vídeo e fica em cache (arquivo `.selo.json` ao lado). Mudou o vídeo, roda de novo
  sozinho; não mudou, o script diz "já está em dia".
- Rode o que demora (transcrição, BEN2) em segundo plano e espere com um laço `until`.
- `<skill>` abaixo é a pasta deste SKILL.md. No Windows use `python`; no Mac/Linux, `python3`.

## Ambiente (uma vez por máquina)
```
py -3.12 -m venv .venv-edicao
.venv-edicao\Scripts\activate
python <skill>/analise/checar.py --instalar
python <skill>/analise/checar.py
```
Windows: o FFmpeg tem que ser a versão **shared** (`winget install Gyan.FFmpeg.Shared`), senão o WhisperX não
importa. PyTorch é instalado ANTES do WhisperX e do índice CUDA certo (o checar já monta o comando). Python 3.14
não serve (WhisperX vai até 3.13). Placa de 4 GB (RTX 2050): os scripts já usam modelos e lotes que cabem, um modelo
por vez na memória. Rede bloqueando huggingface.co, storage.googleapis.com ou media.githubusercontent.com: diga
qual host e pare; não troque de modelo por conta própria.

## Ferramentas (todas locais e de licença comercial)
| Etapa | Ferramenta | Licença | Script |
|---|---|---|---|
| Palavra com tempo exato | WhisperX + wav2vec2 português | BSD-2 / Apache-2.0 | `transcrever.py` |
| Corte, montagem, codificação | FFmpeg | LGPL/GPL | todos |
| Rosto por quadro | YuNet (OpenCV) | MIT | `rosto.py` |
| Mãos, corpo, rosto detalhado | MediaPipe Tasks | Apache-2.0 | `pontos.py` |
| Recorte da pessoa | BEN2 Base (final) / segmentador MediaPipe (rascunho) | MIT / Apache-2.0 | `recorte.py` |
| Profundidade de foto | Depth Anything V2 **Small** | Apache-2.0 | `profundidade.py` |
| Motion | motor seek(t) da motion-reel | próprio | `render.mjs --alfa` |

PROIBIDO em trabalho de cliente: Depth Anything Base/Large/Giant (V2 e DA3, CC-BY-NC) e SAM 3 (licença própria
com restrições). O `profundidade.py` recusa os grandes. HyperFrames e Remotion não entram: o motor próprio faz o
mesmo papel.

## Pipeline (na pasta do projeto, com o venv ativo)
1. **Ingestão.** `python <skill>/analise/ingerir.py bruto/take1.mp4 [bruto/take2.mp4] --filme <f>`
   Celular grava em taxa variável; aqui vira taxa fixa (padrão: a do material, no máximo 30), rotação aplicada,
   tomadas emendadas. Sem isso todo índice de quadro escorrega.
2. **Transcrição** (na fonte, ANTES de cortar):
   `python <skill>/analise/transcrever.py --filme <f> --vocabulario "marca, produto, nome do cliente"`
   O vocabulário faz o Whisper escrever certo os nomes. Leia a lista "conferir": número, sigla e símbolo alinham mal.
   **Recado falado:** na gravação, quem fala diz "Zinga, anota" e o recado até a próxima pausa. Sai em
   `dados/recados.json`, não entra no vídeo. LEIA os recados antes de planejar e cumpra o que pedem.
3. **Decupagem.** `decupar.py --filme <f> --propor` gera `docs/decupagem.md` (o que sai: tomada repetida, recado,
   hesitação "hã/hum", silêncio acima de 0,4 s, sobra sem fala; e o texto que fica). Mostre e espere o OK. Ajuste
   `dados/decupagem.json` se o usuário pedir. `decupar.py --filme <f> --aplicar` corta num passe só, com 12 ms de
   fade no áudio de cada emenda, e leva as palavras para a linha editada.
4. **Enquadramento.** `enquadrar.py --filme <f> --formato 9x16 --zooms dados/zooms.json`
   Zooms ancorados em palavra de ênfase (`{"de": <início da palavra>, "ate": ..., "escala": 1.2..1.35}`); tipo
   "corte" (seco, padrão) ou "mola". Câmera com zona morta e mola: pula junto em todo corte de montagem.
   Material já no formato certo: `--formato igual`. Saída: `midia/base.mp4`, o vídeo que fica embaixo do motion.
5. **Análise da base** (só o que o roteiro usa): `rosto.py`, `pontos.py [--expressoes]`,
   `recorte.py --motor mediapipe` (rascunho, rápido) e, no fechamento, `recorte.py` (BEN2). Fotos:
   `profundidade.py --filme <f> fotos/*.jpg`.
6. **Conferir.** `conferir.py --filme <f>` desenha rosto, pontos e recorte sobre 12 quadros. OLHE. Ponto fora do
   lugar vira motion fora do lugar. Com duas pessoas em cena, o pontos.py segue a mesma pessoa do rosto.json.
7. **Motion.** `montar.py --filme <f>` monta `films/<f>/` (index.html, lib, planos) e o motor na raiz
   (`npm install` na primeira vez). Escreva os planos em `planos/*.js` com `Z.cena(() => Z.plano({...}))`:
   - tempo SEMPRE ancorado em palavra: `Z.ti('produto')`, `Z.tf_('mês')`, `Z.acha('custa', 2)`;
   - corpo em px do filme: `Z.rosto(t)`, `Z.mao(t, 'dir', 'indicador')`, `Z.pose(t, 12)`, `Z.rostoPonto(t, 'nariz')`;
     `Z.segura(fn, t, 0.25)` segura o último ponto quando o rastreio pisca;
   - `camada: 'atras'` (entre o fundo e a pessoa recortada) ou `'frente'` (padrão);
   - legenda: `Z.legendaFalada()` + `Z.legendaFaladaSeek(L, t)`.
   Prévia: sirva a pasta do filme e abra o index.html (o vídeo filmado roda embaixo; clique pausa).
8. **Rascunho e revisão.** `compor.py --filme <f> --render --rascunho` → `python revisao.py out/<f>-rascunho.mp4
   --saida out/revisao-rN` (folha, tira da ação mais rápida, teste a 360 px). Notas de 1 a 10 do CLAUDE.md e
   ainda: legenda batendo com a boca (±1 quadro), elemento preso sem tremer, borda do recorte sem halo no cabelo,
   texto atrás legível (a cabeça cobre no máximo um terço das letras). Corrige os 3 piores, repete até tudo 8+.
   Ignore o teste de loop do revisao.py: vídeo falado não emenda o fim no começo.
9. **Final.** `compor.py --filme <f> --render [--sfx] [--trilha musica.wav]` → `out/<f>.mp4`
   (H.264 CRF 16, -14 LUFS, pico -1 dBTP, trilha abaixando sozinha sob a voz). O compor avisa se o loudness não
   bater: voz baixa demais ou efeito estourando.

## Texto na tela (padrões do componente de legenda)
- Corpo pequeno e proporcional (~4,6% da largura), palavras e linhas próximas, no máximo 2 linhas curtas.
- Dentro de `Z.SEGURO`: abaixo da faixa de topo do Reels/TikTok e fora da coluna de botões à direita.
- Sem contorno no texto: contorno em fonte variável mostra as costuras internas das letras. Leitura vem de uma
  placa escura discreta atrás de cada palavra.
- Tela de legenda nunca encavala na próxima e não deixa a última palavra da frase sozinha.
- Regras do estúdio continuam valendo: sem glow, sem tudo entrando com fade, sem explosão de partículas, sem
  etiqueta nos cantos (elemento preso à pessoa não é etiqueta de canto).

## Arquivos
`analise/`: comum.py (pastas, ffmpeg, cache, One Euro), checar.py, ingerir.py, transcrever.py, texto.py (recado,
decupagem, remapeio: lógica pura, testável), decupar.py, rosto.py, pontos.py, enquadrar.py, recorte.py,
profundidade.py, conferir.py, montar.py, compor.py.
`modelo/`: index.html (carrega os dados, monta as cenas depois deles, camadas por `?camada=`), lib/filmado.js
(Z.ti, Z.rosto, Z.mao, Z.pose, legenda falada), planos/exemplo.js (legenda, título atrás da pessoa, preço preso
ao ombro, ponto no indicador).
`PRIMEIRO-TESTE.md`: o que ainda não rodou numa máquina real e como testar.
