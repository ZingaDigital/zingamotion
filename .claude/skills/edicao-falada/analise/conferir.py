"""Folha de conferência da análise: desenha rosto, pontos e recorte por cima de quadros do vídeo analisado.
Abra a imagem e OLHE antes de animar em cima dos dados: ponto fora do lugar vira motion fora do lugar.

  python conferir.py --filme cliente [--n 12] [--video midia/base.mp4]

Saída: out/<filme>-analise.png
"""
import argparse
from pathlib import Path

import numpy as np

from comum import ffprobe, ler_json, pasta_filme, quadros
from rosto import video_padrao

ap = argparse.ArgumentParser()
ap.add_argument("--filme", required=True)
ap.add_argument("--video")
ap.add_argument("--n", type=int, default=12)
ap.add_argument("--largura", type=int, default=480)
a = ap.parse_args()

import cv2  # noqa: E402

filme = pasta_filme(a.filme)
video = Path(a.video) if a.video else video_padrao(filme)
if not video.exists():
    video = filme / video
info = ffprobe(video)
n_total = int(round(info["duracao"] * info["fps_nominal"]))
alvo = set(int(k * (n_total - 1) / max(1, a.n - 1)) for k in range(a.n))
rosto = ler_json(filme / "dados" / "rosto.json")
pontos = ler_json(filme / "dados" / "pontos.json")
for nome, d in (("rosto.json", rosto), ("pontos.json", pontos)):
    if d and d.get("video") != video.name:
        print(f"AVISO: {nome} foi feito em {d.get('video')}, não em {video.name}: os pontos não vão bater")
matte_cap = None
matte = filme / "midia" / "matte.mkv"
if matte.exists():
    matte_cap = cv2.VideoCapture(str(matte))

LIG_MAO = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12), (9, 13),
           (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]
LIG_POSE = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24)]
tiles = []
for i, q in quadros(video):
    if i not in alvo:
        continue
    H, W = q.shape[:2]
    P = lambda x, y: (int(x * W), int(y * H))
    esp = max(1, W // 400)
    if matte_cap is not None:
        matte_cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, m = matte_cap.read()
        if ok:  # fundo escurecido e tingido onde o recorte diz que não é pessoa
            alfa = cv2.cvtColor(m, cv2.COLOR_BGR2GRAY).astype(np.float32)[..., None] / 255
            q = (q * (0.25 + 0.75 * alfa) + np.array([90, 0, 90]) * (1 - alfa) * 0.4).astype(np.uint8)
    if rosto and i < len(rosto["quadros"]) and rosto["quadros"][i]:
        cx, cy, w, h, oy, _ = rosto["quadros"][i]
        cv2.rectangle(q, P(cx - w / 2, cy - h / 2), P(cx + w / 2, cy + h / 2), (0, 220, 255), esp)
        cv2.line(q, P(cx - w / 2, oy), P(cx + w / 2, oy), (0, 220, 255), esp)
    if pontos:
        pose = (pontos.get("pose") or [None] * (i + 1))[i] if i < pontos["quadros"] else None
        if pose:
            for u, v in LIG_POSE:
                if pose[u * 3 + 2] > 0.5 and pose[v * 3 + 2] > 0.5:
                    cv2.line(q, P(pose[u * 3], pose[u * 3 + 1]), P(pose[v * 3], pose[v * 3 + 1]), (255, 160, 40), esp)
        for lado, cor in (("esq", (60, 255, 60)), ("dir", (60, 60, 255))):
            m = ((pontos.get("maos") or {}).get(lado) or [None] * (i + 1))[i] if i < pontos["quadros"] else None
            if m:
                for u, v in LIG_MAO:
                    cv2.line(q, P(m[u * 2], m[u * 2 + 1]), P(m[v * 2], m[v * 2 + 1]), cor, esp)
        r = (pontos.get("rosto") or [None] * (i + 1))[i] if i < pontos["quadros"] else None
        if r:
            for k in range(0, len(r), 2):
                cv2.circle(q, P(r[k], r[k + 1]), esp + 1, (255, 255, 255), -1)
    q = cv2.resize(q, (a.largura, int(a.largura * H / W)))
    cv2.putText(q, f"{i}  {i / info['fps_nominal']:.2f}s", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    tiles.append(q)

cols = 4
while len(tiles) % cols:
    tiles.append(np.zeros_like(tiles[0]))
folha = np.vstack([np.hstack(tiles[r * cols:(r + 1) * cols]) for r in range(len(tiles) // cols)])
Path("out").mkdir(exist_ok=True)
saida = Path("out") / f"{a.filme}-analise.png"
cv2.imwrite(str(saida), folha)
print(f"Folha: {saida} ({len(alvo)} quadros). Amarelo: rosto e linha dos olhos. Laranja: corpo. "
      "Verde/vermelho: mão esq/dir da tela. Branco: pontos do rosto. Roxo escuro: fora do recorte.")
