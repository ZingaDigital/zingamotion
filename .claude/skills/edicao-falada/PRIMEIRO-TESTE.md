# Primeiro teste numa máquina real (Windows + NVIDIA)

A skill foi escrita e testada num container Linux sem GPU, sem acesso ao huggingface.co e sem vídeo com fala.
O que já rodou de ponta a ponta lá, num vídeo de teste com duas tomadas:

| Etapa | Estado |
|---|---|
| ingerir.py (2 tomadas a 12 fps, taxa fixa, emenda) | testado |
| rosto.py (YuNet e MediaPipe; 478/480 e 480/480 quadros) | testado |
| pontos.py (rosto, corpo, mãos; segue a mesma pessoa com duas em cena) | testado |
| enquadrar.py (16:9 para 9:16, zoom seco e com mola, câmera pula no corte de tomada) | testado |
| decupar.py (com palavras sintéticas: tomada repetida, recado, hesitação, silêncio) | testado |
| recorte.py --motor mediapipe | testado |
| profundidade.py: separação em camadas e inpaint (com profundidade sintética) | testado |
| render.mjs --alfa, montar.py, compor.py (camada atrás + pessoa + frente + som em -14 LUFS) | testado |
| render.mjs da motion-reel depois da mudança (regressão) | testado |
| **transcrever.py (WhisperX)** | NÃO testado: pesos no huggingface.co |
| **recorte.py com BEN2** | NÃO testado: pesos no huggingface.co (API conferida no código do pacote) |
| **profundidade.py: chamada do Depth Anything** | NÃO testado: pesos no huggingface.co |
| **checar.py no Windows, NVENC, DLLs do FFmpeg shared e do cuDNN** | NÃO testado |

## Roteiro (uns 30 minutos)
1. `winget install Gyan.FFmpeg.Shared` e `winget install OpenJS.NodeJS.LTS` se faltarem. Feche e abra o terminal.
2. Numa pasta de projeto nova: `py -3.12 -m venv .venv-edicao`, `.venv-edicao\Scripts\activate`,
   `python <skill>\analise\checar.py --instalar`, depois `checar.py` até dar "Pronto.".
3. Grave 30 a 60 s no celular falando, com UMA tomada repetida, um "Zinga, anota ..." no meio e a mão aparecendo.
4. Rode o pipeline da SKILL.md de 1 a 9 com esse vídeo. Pontos de atenção:
   - transcrever: o WhisperX importa? Escolheu `int8_float16` e lote 4 na RTX 2050? Quanto tempo levou?
   - recorte com BEN2: quantos quadros por segundo? A borda do cabelo ficou melhor que no rascunho?
   - a legenda bate com a boca no fim do vídeo (é onde erro de tempo acumula)?
5. Anote tempos e erros em `docs/ESTADO.md`. Erro de DLL no Windows: copie a mensagem inteira.
