"""Junta tudo no filme final: base filmada + motion atrás da pessoa + pessoa recortada + motion na frente + som.

  python compor.py --filme cliente --render [--trilha musica.wav] [--ganho-trilha -16] [--rascunho]

--render     renderiza antes as duas camadas com transparência (render.mjs --alfa --camada atras|frente)
--trilha     música por baixo da voz, com ducking automático (abaixa quando a pessoa fala)
--rascunho   metade da resolução e x264 rápido, para revisão de ritmo
Saída: out/<filme>.mp4, H.264 yuv420p CRF 16 (regra do estúdio), áudio em -14 LUFS e pico até -1 dBTP.
Sem matte.mkv, a camada "atras" vai por cima da pessoa (avisa). Sem camada nenhuma, sai só a base com o som tratado.
"""
import argparse
import json
import subprocess
from pathlib import Path

from comum import erro, ffprobe, passo, pasta_filme, roda


def acha_render() -> Path:
    for p in (Path("render.mjs"), Path(__file__).resolve().parent.parent.parent / "motion-reel" / "motor" / "render.mjs"):
        if p.exists():
            return p
    erro("não achei render.mjs (rode montar.py)")


def loudnorm(entrada_args: list, filtro_audio: str, alvo=-14.0, pico=-1.0) -> str:
    """1ª passada do loudnorm: mede. Devolve o filtro da 2ª passada (linear, exato)."""
    medir = f"{filtro_audio},loudnorm=I={alvo}:TP={pico}:LRA=11:print_format=json"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *entrada_args, "-filter_complex", medir, "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = r.stderr
    j = json.loads(txt[txt.rfind("{"):txt.rfind("}") + 1])
    return (f"{filtro_audio},loudnorm=I={alvo}:TP={pico}:LRA=11:measured_I={j['input_i']}:measured_TP={j['input_tp']}:"
            f"measured_LRA={j['input_lra']}:measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true,"
            "aresample=48000")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--trilha")
    ap.add_argument("--ganho-trilha", type=float, default=-16.0, help="dB da trilha antes do ducking")
    ap.add_argument("--sfx", action="store_true", help="mistura os efeitos sintetizados pela página (renderAudio)")
    ap.add_argument("--rascunho", action="store_true")
    ap.add_argument("--crf", default="16")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    base = filme / "midia" / "base.mp4"
    if not base.exists():
        erro("sem midia/base.mp4 (rode enquadrar.py; para não reenquadrar: enquadrar.py --formato igual)")
    info = ffprobe(base)
    out = Path("out")
    out.mkdir(exist_ok=True)
    nome = filme.name
    render = acha_render()
    if a.render:
        for camada in ("atras", "frente"):
            passo(f"render da camada {camada} (transparente)")
            r = subprocess.run(["node", str(render), str(filme), "--alfa", "--camada", camada, "--no-audio"])
            if r.returncode:
                erro(f"render da camada {camada} falhou")
    atras, frente = out / f"{nome}-atras.mov", out / f"{nome}-frente.mov"
    matte = filme / "midia" / "matte.mkv"
    sfx = out / f"{nome}-sfx.wav"
    if a.sfx:
        sfx_mjs = render.with_name("sfx.mjs")
        passo("efeitos sonoros da página")
        r = subprocess.run(["node", str(sfx_mjs), str(filme), "--wav", str(sfx)])
        if r.returncode or not sfx.exists():
            print("  AVISO: a página não gerou efeitos (renderAudio vazio); sigo só com a voz")
            a.sfx = False

    entradas, v = ["-i", str(base)], {"base": 0}
    for chave, arq in (("atras", atras), ("matte", matte), ("frente", frente)):
        if arq.exists():
            v[chave] = len(entradas) // 2
            entradas += ["-i", str(arq)]
    for chave, arq in (("trilha", Path(a.trilha) if a.trilha else None), ("sfx", sfx if a.sfx else None)):
        if arq:
            if not arq.exists():
                erro(f"não achei {arq}")
            v[chave] = len(entradas) // 2
            entradas += ["-i", str(arq)]
    if "atras" in v and "matte" not in v:
        print("  AVISO: sem matte.mkv: o que está na camada 'atras' vai cobrir a pessoa. Rode recorte.py.")

    W, H = info["largura"], info["altura"]
    if a.rascunho:
        W, H = W // 2 // 2 * 2, H // 2 // 2 * 2
    esc = f",scale={W}:{H}" if a.rascunho else ""
    g = [f"[0:v]setpts=PTS-STARTPTS{esc},split=2[base][src]"]
    atual = "base"
    if "atras" in v:
        g.append(f"[{v['atras']}:v]setpts=PTS-STARTPTS{esc}[la]")
        g.append(f"[{atual}][la]overlay=eof_action=pass:format=auto[c1]")
        atual = "c1"
        if "matte" in v:
            g.append(f"[{v['matte']}:v]setpts=PTS-STARTPTS{esc},format=gray[m]")
            g.append("[src][m]alphamerge[pessoa]")
            g.append(f"[{atual}][pessoa]overlay=format=auto[c2]")
            atual = "c2"
        else:
            g.append("[src]nullsink")
    else:
        g.append("[src]nullsink")
    if "frente" in v:
        g.append(f"[{v['frente']}:v]setpts=PTS-STARTPTS{esc}[lf]")
        g.append(f"[{atual}][lf]overlay=eof_action=pass:format=auto[c3]")
        atual = "c3"
    g.append(f"[{atual}]format=yuv420p[v]")

    # som: voz da base (+ efeitos) (+ trilha abaixando sob a voz)
    a_voz = "[0:a]aresample=48000,aformat=channel_layouts=stereo"
    if "sfx" in v:
        a_voz = f"{a_voz}[voz0];[{v['sfx']}:a]aresample=48000,aformat=channel_layouts=stereo[fx];[voz0][fx]amix=inputs=2:normalize=0"
    if "trilha" in v:
        a_mix = (f"{a_voz},asplit=2[voz][chave];[{v['trilha']}:a]aresample=48000,aformat=channel_layouts=stereo,"
                 f"volume={a.ganho_trilha}dB,atrim=0:{info['duracao']:.3f}[tr];"
                 "[tr][chave]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[trd];"
                 "[voz][trd]amix=inputs=2:normalize=0:duration=first")
    else:
        a_mix = a_voz
    passo("medindo loudness")
    a_final = loudnorm(entradas, a_mix) + "[a]"

    final = out / f"{nome}{'-rascunho' if a.rascunho else ''}.mp4"
    codec = (["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"] if a.rascunho
             else ["-c:v", "libx264", "-preset", "slow", "-crf", a.crf])
    passo(f"compondo {final}")
    roda(["ffmpeg", "-hide_banner", "-v", "error", "-y", *entradas, "-filter_complex", ";".join(g) + ";" + a_final,
          "-map", "[v]", "-map", "[a]", *codec, "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
          "-colorspace", "bt709", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-t", f"{info['duracao']:.3f}", final])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(final), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    resumo = r[r.rfind("Summary:"):]
    lufs = resumo.split("I:")[1].split("LUFS")[0].strip() if "I:" in resumo else "?"
    pico = resumo.split("Peak:")[1].split("dBFS")[0].strip() if "Peak:" in resumo else "?"
    camadas = [c for c in ("atras", "matte", "frente") if c in v]
    try:
        if abs(float(lufs) + 14) > 1:
            print(f"  AVISO: {lufs} LUFS, longe de -14. Voz baixa demais ou picos altos (efeito, estouro) travando o "
                  "loudnorm no limite de -1 dBTP. Confira o volume da gravação e o ganho dos efeitos.")
    except ValueError:
        pass
    print(f"Pronto: {final} ({info['duracao']:.2f}s, camadas: {', '.join(camadas) or 'nenhuma'}, {lufs} LUFS, pico {pico} dBTP)")


if __name__ == "__main__":
    main()
