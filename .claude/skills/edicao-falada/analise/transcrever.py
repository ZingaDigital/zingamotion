"""Transcrição com tempo de cada palavra (WhisperX: Whisper + alinhamento wav2vec2 em português).

  python transcrever.py --filme cliente [--video midia/fonte.mp4] [--vocabulario "Zinga, Simplás, LOQ"]
                        [--chave "zinga anota"] [--modelo large-v3-turbo]

Saída: dados/palavras-<vídeo>.json, dados/palavras.json (cópia) e dados/recados.json.
Padrões pensados para placa de 4 GB (RTX 2050): large-v3-turbo em int8_float16, lote 4, um modelo por vez
na memória. Faltou memória: cai sozinho para lote 1 e depois para o modelo medium, e avisa.
--vocabulario: nomes próprios e marcas do cliente; o Whisper passa a escrever do jeito certo.
"""
import argparse
import gc
import os
import shutil
import sys
from pathlib import Path

from comum import WIN, dispositivo, em_cache, erro, passo, pasta_filme, salvar_json, sela, vram_gb
from texto import limpa, recados


def prepara_dlls_windows():
    """No Windows o Python não acha DLL pelo PATH. Duas que o WhisperX precisa: as do FFmpeg "shared" (torchcodec)
    e as do cuDNN/cuBLAS (CTranslate2), que o PyTorch com CUDA já traz em torch/lib."""
    if not WIN:
        return
    # o torchcodec (puxado pelo pyannote, dentro do WhisperX) carrega as DLLs do FFmpeg "shared"
    ff = shutil.which("ffmpeg")
    if ff and list(Path(ff).parent.glob("avcodec-*.dll")):
        os.add_dll_directory(str(Path(ff).parent))
    elif ff:
        print("  AVISO: o ffmpeg do PATH não é a versão 'shared'. Se o whisperx não importar: winget install Gyan.FFmpeg.Shared")
    try:
        import torch

        lib = Path(torch.__file__).parent / "lib"
        if lib.exists():
            os.add_dll_directory(str(lib))
            os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    except ImportError:
        pass


def sem_memoria(e: Exception) -> bool:
    t = str(e).lower()
    return "out of memory" in t or "cuda_error_out_of_memory" in t or "cublas_status_alloc_failed" in t


def libera():
    gc.collect()
    try:
        import torch

        torch.cuda.empty_cache()
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--video", help="padrão: midia/fonte.mp4 (transcreva ANTES de cortar)")
    ap.add_argument("--modelo", default="large-v3-turbo")
    ap.add_argument("--lote", type=int, help="padrão: 4 em placa de até 6 GB, 16 acima")
    ap.add_argument("--vocabulario", default="", help="nomes e marcas, separados por vírgula")
    ap.add_argument("--chave", default="zinga anota", help="palavra-chave do recado falado")
    ap.add_argument("--idioma", default="pt")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    video = Path(a.video) if a.video else filme / "midia" / "fonte.mp4"
    if not video.exists():
        video = filme / video
    if not video.exists():
        erro(f"não achei {video} (rode ingerir.py)")
    wav = filme / "midia" / "voz16k.wav" if video.name == "fonte.mp4" else None
    audio_arq = wav if wav and wav.exists() else video
    saida = filme / "dados" / f"palavras-{video.stem}.json"
    params = {"modelo": a.modelo, "voc": a.vocabulario, "chave": a.chave, "idioma": a.idioma, "v": 1}
    if em_cache(saida, video, params):
        print(f"{saida.name} já está em dia")
        shutil.copyfile(saida, filme / "dados" / "palavras.json")
        return

    prepara_dlls_windows()
    try:
        import whisperx
    except Exception as e:
        erro(f"whisperx não importa: {e}\nRode checar.py: ele diz o que falta.")

    disp = dispositivo()
    if disp == "mps":
        disp = "cpu"  # o CTranslate2 não usa a GPU da Apple
    vram = vram_gb()
    tipo = ("float16" if vram > 7 else "int8_float16") if disp == "cuda" else "int8"
    lote = a.lote or (16 if vram > 7 else 4 if disp == "cuda" else 8)
    audio = whisperx.load_audio(str(audio_arq))
    duracao = len(audio) / 16000
    opcoes = {"initial_prompt": a.vocabulario} if a.vocabulario else {}

    tentativas = [(a.modelo, lote), (a.modelo, 1), ("medium", 1)] if disp == "cuda" else [(a.modelo, lote)]
    resultado = None
    for modelo, lt in tentativas:
        try:
            passo(f"transcrevendo {duracao:.0f}s com {modelo} ({disp}, {tipo}, lote {lt})")
            m = whisperx.load_model(modelo, disp, compute_type=tipo, language=a.idioma, asr_options=opcoes)
            resultado = m.transcribe(audio, batch_size=lt, language=a.idioma)
            del m
            libera()
            if modelo != a.modelo:
                print(f"  AVISO: faltou memória de vídeo; usei {modelo}. Revise nomes e números com mais cuidado.")
            break
        except Exception as e:
            libera()
            if not sem_memoria(e):
                raise
            print(f"  faltou memória com {modelo}/lote {lt}, tentando menor")
    if resultado is None:
        erro("não coube na placa nem com o modelo medium. Rode com --modelo small ou feche outros programas que usam a GPU.")

    passo("alinhando cada palavra ao áudio (wav2vec2 português)")
    try:
        m_al, meta_al = whisperx.load_align_model(language_code=a.idioma, device=disp)
        al = whisperx.align(resultado["segments"], m_al, meta_al, audio, disp, return_char_alignments=False)
    except Exception as e:
        if disp != "cuda" or not sem_memoria(e):
            raise
        libera()
        print("  alinhamento sem memória na placa: refazendo na CPU (mais lento)")
        m_al, meta_al = whisperx.load_align_model(language_code=a.idioma, device="cpu")
        al = whisperx.align(resultado["segments"], m_al, meta_al, audio, "cpu", return_char_alignments=False)
    del m_al
    libera()

    palavras = limpa([{"p": w.get("word", ""), "i": w.get("start"), "f": w.get("end"), "c": w.get("score")}
                      for w in al.get("word_segments", [])], duracao)
    recs = recados(palavras, a.chave)
    duvidosas = [p for p in palavras if p.get("sem_tempo") or p["c"] < 0.4]
    segmentos = [{"i": round(s["start"], 3), "f": round(s["end"], 3), "texto": s["text"].strip()} for s in al["segments"]]
    salvar_json(saida, {"video": video.name, "idioma": a.idioma, "modelo": a.modelo, "duracao": round(duracao, 3),
                        "palavras": palavras, "segmentos": segmentos})
    sela(saida, video, params)
    shutil.copyfile(saida, filme / "dados" / "palavras.json")
    salvar_json(filme / "dados" / "recados.json", recs)
    print(f"Pronto: {saida} ({len(palavras)} palavras, {len(recs)} recado(s), {len(duvidosas)} para conferir)")
    for r in recs:
        print(f"  RECADO {r['i']:.1f}s: {r['texto']}")
    if duvidosas:
        print("  conferir (sem tempo ou baixa confiança): " + ", ".join(f"{p['p']}@{p['i']:.1f}s" for p in duvidosas[:20]))


if __name__ == "__main__":
    sys.exit(main())
