"""Reenquadra o vídeo seguindo o rosto (16:9 -> 9:16 sem cortar a cabeça) e aplica os punch-ins planejados.
Gera a "base": o vídeo que fica embaixo do motion. Depois rode rosto.py e pontos.py de novo (eles leem a base).

  python enquadrar.py --filme cliente [--formato 9x16] [--zooms dados/zooms.json] [--olhos 0.36]

zooms.json: [{"de": 3.2, "ate": 6.0, "escala": 1.25, "tipo": "corte"}, ...]  (tipo "corte" = punch-in seco,
"mola" = aproximação animada). Monte a partir das palavras: o zoom começa no início da palavra de ênfase.
Câmera: zona morta horizontal (a pessoa mexe a cabeça e o quadro não treme) + mola crítica, como operador calmo.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from comum import Gravador, erro, ffprobe, ler_json, passo, pasta_filme, quadros, roda, salvar_json

FORMATOS = {"9x16": (1080, 1920), "4x5": (1080, 1350), "1x1": (1080, 1080), "16x9": (1920, 1080)}


def mola(alvos, fps, freq, zeta=1.0, cortes=()):
    """Mola de 2ª ordem simulada quadro a quadro sobre a série inteira (offline, determinística).
    Em quadros de corte a mola é zerada no alvo: punch-in seco não desliza."""
    w = 2 * math.pi * freq
    dt = 1.0 / fps
    x, v, out = alvos[0], 0.0, []
    for i, alvo in enumerate(alvos):
        if i in cortes:
            x, v = alvo, 0.0
        else:
            for _ in range(4):  # subpassos: estável mesmo com mola dura
                a = w * w * (alvo - x) - 2 * zeta * w * v
                v += a * dt / 4
                x += v * dt / 4
        out.append(x)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--video", help="padrão: midia/editado.mp4, senão fonte.mp4")
    ap.add_argument("--formato", choices=[*FORMATOS, "igual"], default="9x16")
    ap.add_argument("--zooms", help="arquivo JSON ou a própria lista")
    ap.add_argument("--olhos", type=float, default=0.36, help="altura da linha dos olhos no quadro final (0 = topo)")
    ap.add_argument("--zona-morta", type=float, default=0.06, help="fração da largura que o rosto anda sem a câmera seguir")
    ap.add_argument("--freq", type=float, default=0.9, help="rapidez da câmera em Hz (maior = segue mais rápido)")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    if a.video:
        video = Path(a.video) if Path(a.video).exists() else filme / a.video
    else:
        video = next((filme / "midia" / n for n in ("editado.mp4", "fonte.mp4") if (filme / "midia" / n).exists()), None)
    if not video or not video.exists():
        erro("sem vídeo para enquadrar (rode ingerir.py / decupar.py)")
    base = filme / "midia" / "base.mp4"
    if a.formato == "igual":
        roda(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", video, "-c", "copy", base])
        print(f"Pronto: {base} (sem reenquadre)")
        return

    arq_rosto = filme / "dados" / f"rosto-{video.stem}.json"
    rosto = ler_json(arq_rosto)
    if not rosto or rosto.get("video") != video.name:
        subprocess.run([sys.executable, str(Path(__file__).with_name("rosto.py")), "--filme", a.filme, "--video", str(video)], check=True)
        rosto = ler_json(arq_rosto)
    info = ffprobe(video)
    W, H, fps = info["largura"], info["altura"], rosto["fps"]
    tw, th = FORMATOS[a.formato]
    A = tw / th
    cw, ch = (H * A, H) if W / H > A else (W, W / A)
    n = len(rosto["quadros"])

    zooms = []
    if a.zooms:
        zooms = json.loads(Path(a.zooms).read_text(encoding="utf-8")) if Path(a.zooms).exists() else json.loads(a.zooms)
    z_alvo, cortes = [1.0] * n, set()
    for z in zooms:
        i0, i1 = int(round(z["de"] * fps)), min(n, int(round(z["ate"] * fps)))
        for i in range(max(0, i0), i1):
            z_alvo[i] = float(z["escala"])
        if z.get("tipo", "corte") == "corte":
            cortes.update({max(0, i0), i1})
    # cortes de montagem: a câmera pula junto, nunca desliza de um plano para o outro
    emendas = []
    m = ler_json(filme / "dados" / "meta.json") or {}
    if video.name == "fonte.mp4":
        emendas += [t["inicio"] for t in m.get("tomadas", [])[1:]]
    cj = ler_json(filme / "dados" / "cortes.json")
    if cj and cj.get("video") == video.name:
        emendas += cj["cortes"]
    for i in range(1, n):  # salto do rosto de um quadro para o outro = corte que ninguém registrou
        p, q = rosto["quadros"][i - 1], rosto["quadros"][i]
        if p and q and math.hypot(q[0] - p[0], q[1] - p[1]) > 0.12:
            emendas.append(i / fps)
    cortes_montagem = {int(round(t * fps)) for t in emendas if 0 < t * fps < n}
    cortes |= cortes_montagem
    # zoom "corte" entra seco; zoom "mola" anima (as duas coisas convivem na mesma série)
    zs = mola(z_alvo, fps, 1.6, 0.85, cortes)

    # alvo do centro: x no rosto com zona morta; y põe os olhos na altura pedida
    fx, fy, ultimo = [], [], (0.5, 0.42)
    for q in rosto["quadros"]:
        if q:
            ultimo = (q[0], q[4])
        fx.append(ultimo[0] * W)
        fy.append(ultimo[1] * H)
    tx, ty, alvo_x = [], [], fx[0]
    for i in range(n):
        cwz, chz = cw / zs[i], ch / zs[i]
        dz = a.zona_morta * cwz
        if i in cortes:
            alvo_x = fx[i]
        elif abs(fx[i] - alvo_x) > dz:
            alvo_x = fx[i] - math.copysign(dz, fx[i] - alvo_x)
        tx.append(alvo_x)
        ty.append(fy[i] + chz * (0.5 - a.olhos))
    cx, cy = mola(tx, fps, a.freq, 1.0, cortes), mola(ty, fps, a.freq * 0.7, 1.0, cortes)

    janelas = []
    for i in range(n):
        cwz, chz = cw / zs[i], ch / zs[i]
        x0 = min(max(cx[i] - cwz / 2, 0), W - cwz)
        y0 = min(max(cy[i] - chz / 2, 0), H - chz)
        janelas.append([round(x0, 2), round(y0, 2), round(cwz, 2), round(chz, 2)])
    salvar_json(filme / "dados" / "enquadre.json", {"video": video.name, "formato": a.formato, "largura": tw, "altura": th,
                                                     "fonte": [W, H], "janelas": janelas}, compacto=True)
    print(f"  {len(cortes_montagem)} corte(s) de montagem, {len(zooms)} zoom(s)")
    if cw * 1.0 < tw * 0.75:
        print(f"  AVISO: o recorte tem {cw:.0f} px de largura e vai ser ampliado para {tw}: vai perder nitidez")

    import cv2
    import numpy as np

    passo(f"enquadrando {video.name} -> {a.formato} {tw}x{th}")
    g = Gravador(base, tw, th, fps, audio_de=video)
    for i, q in quadros(video):
        x0, y0, cwz, chz = janelas[min(i, n - 1)]
        s = tw / cwz
        M = np.float32([[s, 0, -x0 * s], [0, s, -y0 * s]])
        g.escreve(cv2.warpAffine(q, M, (tw, th), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
    g.fecha()
    print(f"Pronto: {base}. Agora rode rosto.py e pontos.py de novo: os dados precisam ser da base.")


if __name__ == "__main__":
    main()
