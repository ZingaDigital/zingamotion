"""Normaliza o material bruto: taxa de quadros fixa, rotação aplicada, mesma resolução, tomadas emendadas na ordem.

  python ingerir.py bruto/take1.mp4 [bruto/take2.mp4 ...] --filme cliente [--fps 30]

Saída: films/<filme>/midia/fonte.mp4, midia/voz16k.wav (para o WhisperX) e dados/meta.json.
Por que: celular grava em taxa variável; sem isso o índice de quadro de todo JSON escorrega em relação ao vídeo.
"""
import argparse
from pathlib import Path

from comum import codificador_rapido, erro, ffprobe, passo, pasta_filme, roda, salvar_json

PADROES = [24, 25, 30, 50, 60]

ap = argparse.ArgumentParser()
ap.add_argument("entradas", nargs="+")
ap.add_argument("--filme", required=True)
ap.add_argument("--fps", type=float, help="padrão: o da 1ª tomada arredondado, no máximo 30 (60 só se pedir)")
ap.add_argument("--max-altura", type=int, default=1920, help="lado maior máximo do intermediário (4K vira 1080p)")
a = ap.parse_args()

filme = pasta_filme(a.filme)
infos = []
for e in a.entradas:
    if not Path(e).exists():
        erro(f"não achei {e}")
    i = ffprobe(e)
    infos.append(i)
    print(f"  {e}: {i['largura']}x{i['altura']} {i['fps_nominal']:.3f} fps{' (VARIÁVEL)' if i['vfr'] else ''} "
          f"{i['duracao']:.1f}s{'' if i['audio'] else ' SEM ÁUDIO'}")

p0 = infos[0]
fps = a.fps or min(PADROES, key=lambda f: abs(f - p0["fps_nominal"]))
if not a.fps and fps > 30:
    fps = 30 if fps == 60 else 25
w, h = p0["largura"], p0["altura"]
escala = min(1.0, a.max_altura / max(w, h))
w, h = int(round(w * escala / 2)) * 2, int(round(h * escala / 2)) * 2

passo(f"normalizando {len(infos)} tomada(s) para {w}x{h} a {fps:g} fps fixos")
args = ["ffmpeg", "-hide_banner", "-v", "error", "-y"]
for e in a.entradas:
    args += ["-i", e]
filtros, rotulos = [], []
for k, i in enumerate(infos):
    filtros.append(f"[{k}:v]fps={fps:g},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                   f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{k}]")
    if i["audio"]:
        filtros.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo[a{k}]")
    else:
        filtros.append(f"aevalsrc=0|0:s=48000:d={i['duracao']:.3f}[a{k}]")
    rotulos.append(f"[v{k}][a{k}]")
filtros.append(f"{''.join(rotulos)}concat=n={len(infos)}:v=1:a=1[v][a]")
fonte = filme / "midia" / "fonte.mp4"
roda(args + ["-filter_complex", ";".join(filtros), "-map", "[v]", "-map", "[a]", *codificador_rapido(),
             "-g", str(int(fps)), "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", fonte])

passo("áudio 16 kHz mono para a transcrição")
roda(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", fonte, "-ac", "1", "-ar", "16000", filme / "midia" / "voz16k.wav"])

final = ffprobe(fonte)
tomadas, t = [], 0.0
for e, i in zip(a.entradas, infos):
    tomadas.append({"arquivo": str(e), "inicio": round(t, 3), "fim": round(t + i["duracao"], 3)})
    t += i["duracao"]
m = {"fps": fps, "largura": w, "altura": h, "duracao": round(final["duracao"], 3),
     "quadros": int(round(final["duracao"] * fps)), "tomadas": tomadas, "fonte": "midia/fonte.mp4"}
salvar_json(filme / "dados" / "meta.json", m)
print(f"Pronto: {fonte} ({m['duracao']:.1f}s, {m['quadros']} quadros a {fps:g} fps)")
