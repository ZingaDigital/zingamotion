"""Pontos do corpo por quadro (MediaPipe Tasks): mãos (21 cada), corpo (33), rosto (478 ou só os principais).
É o que permite prender elemento na mão, desenhar no ar, contar nos dedos.

  python pontos.py --filme cliente [--partes maos,pose,rosto] [--rosto-completo] [--expressoes] [--pose full]

Saída: films/<filme>/dados/pontos.json, coordenadas normalizadas 0..1 do vídeo analisado.
  maos.esq / maos.dir : por quadro, [x0,y0,x1,y1,...] dos 21 pontos ou null. esq/dir = lado da TELA em que a
                        mão apareceu (não a mão da pessoa); a identidade segue a mão por continuidade.
  pose               : por quadro, [x,y,visib,...] dos 33 pontos ou null.
  rosto              : por quadro, [x,y,...] dos pontos listados em rosto_indices.
  expressoes         : por quadro, {nome: 0..1} (sorriso, boca aberta, piscada, sobrancelha), com --expressoes.
Tudo passa pelo filtro One Euro nos dois sentidos: sem tremor e sem atraso, sempre o mesmo resultado.
"""
import argparse
from pathlib import Path

from comum import baixar, em_cache, ffprobe, ler_json, passo, pasta_filme, quadros, salvar_json, sela, suaviza
from rosto import video_padrao

BASE = "https://storage.googleapis.com/mediapipe-models/"
MODELOS = {
    "maos": "hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task",
    "rosto": "face_landmarker/face_landmarker/float16/latest/face_landmarker.task",
    "pose_lite": "pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
    "pose_full": "pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task",
}
# pontos do rosto que bastam para quase todo motion: nariz, testa, queixo, olhos, íris, boca, laterais
ROSTO_CHAVE = {"nariz": 1, "testa": 10, "queixo": 152, "entre_olhos": 168, "olho_tela_esq_ext": 33, "olho_tela_esq_int": 133,
               "olho_tela_dir_int": 362, "olho_tela_dir_ext": 263, "iris_tela_esq": 468, "iris_tela_dir": 473,
               "boca_canto_tela_esq": 61, "boca_canto_tela_dir": 291, "labio_sup": 13, "labio_inf": 14,
               "lateral_tela_esq": 234, "lateral_tela_dir": 454}
EXPRESSOES = ["jawOpen", "mouthSmileLeft", "mouthSmileRight", "eyeBlinkLeft", "eyeBlinkRight", "browInnerUp", "mouthPucker"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--video")
    ap.add_argument("--partes", default="maos,pose,rosto")
    ap.add_argument("--rosto-completo", action="store_true", help="os 478 pontos (arquivo bem maior)")
    ap.add_argument("--expressoes", action="store_true")
    ap.add_argument("--pose", choices=["lite", "full"], default="lite")
    ap.add_argument("--analise", type=int, default=960, help="largura em que a detecção roda")
    ap.add_argument("--liso", type=float, default=1.0, help="corte mínimo do One Euro (menor = mais liso, mais 'mole')")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    video = Path(a.video) if a.video else video_padrao(filme)
    if not video.exists():
        video = filme / video
    partes = [p.strip() for p in a.partes.split(",") if p.strip()]
    saida = filme / "dados" / "pontos.json"
    params = {"partes": partes, "rc": a.rosto_completo, "ex": a.expressoes, "pose": a.pose, "an": a.analise, "liso": a.liso, "v": 3}
    if em_cache(saida, video, params):
        print(f"pontos.json já está em dia para {video.name}")
        return
    info = ffprobe(video)
    fps = round(info["fps_nominal"], 3)
    W, H = info["largura"], info["altura"]
    esc = min(1.0, a.analise / W)

    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    VIDEO = vision.RunningMode.VIDEO
    opt = lambda nome: BaseOptions(model_asset_path=str(baixar(BASE + MODELOS[nome], MODELOS[nome].split("/")[-1].replace(".task", f"-{nome}.task"))))
    dets = {}
    if "maos" in partes:
        dets["maos"] = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=opt("maos"), running_mode=VIDEO, num_hands=2, min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5, min_tracking_confidence=0.5))
    if "pose" in partes:
        dets["pose"] = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=opt(f"pose_{a.pose}"), running_mode=VIDEO, num_poses=3))
    if "rosto" in partes:
        dets["rosto"] = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=opt("rosto"), running_mode=VIDEO, num_faces=3, output_face_blendshapes=a.expressoes))
    # mesma pessoa que o rosto.json segue (com várias pessoas em cena, o MediaPipe pega qualquer uma)
    guia = ler_json(filme / "dados" / "rosto.json")
    guia = guia["quadros"] if guia and guia.get("video") == video.name else None
    if not guia:
        print("  sem rosto.json deste vídeo: com várias pessoas em cena, rode rosto.py antes para fixar a pessoa")
    ultimo = [None]

    def escolhe(lista, xy, i):
        """Índice do candidato mais perto do rosto guia (ou do último escolhido). Candidato longe da pessoa é
        descartado mesmo sendo o único: quando a pessoa vira de perfil, o MediaPipe acha a pessoa ao lado."""
        if not lista:
            return None
        g = guia[i] if guia and i < len(guia) else None
        alvo = g[:2] if g else ultimo[0]
        if alvo is None:
            return 0
        dist = lambda k: ((xy(lista[k])[0] - alvo[0]) ** 2 + (xy(lista[k])[1] - alvo[1]) ** 2) ** 0.5
        k = min(range(len(lista)), key=dist)
        limite = max(0.08, (g[2] if g else 0.1) * 1.2)  # ~1 largura de rosto
        return k if dist(k) <= limite else None

    idx_rosto = list(range(478)) if a.rosto_completo else list(ROSTO_CHAVE.values())

    brutos = {"esq": [], "dir": [], "pose": [], "rosto": [], "expressoes": []}
    vagas = {"esq": None, "dir": None}  # último pulso visto em cada vaga e há quantos quadros
    perdida = {"esq": 999, "dir": 999}
    passo(f"pontos em {video.name}: {', '.join(partes)} ({int(W * esc)}x{int(H * esc)})")
    for i, q in quadros(video):
        if esc < 1:
            q = cv2.resize(q, (int(W * esc), int(H * esc)), interpolation=cv2.INTER_AREA)
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(q, cv2.COLOR_BGR2RGB))
        ts = int(round(i * 1000 / fps))
        if "maos" in dets:
            r = dets["maos"].detect_for_video(img, ts)
            maos = [[c for p in m for c in (p.x, p.y)] for m in r.hand_landmarks]
            atrib = {"esq": None, "dir": None}
            livres = list(range(len(maos)))
            # primeiro: casa cada vaga viva com a mão mais perto do último pulso dela
            for vaga in sorted(vagas, key=lambda v: perdida[v]):
                if vagas[vaga] is not None and perdida[vaga] < fps and livres:
                    k = min(livres, key=lambda k: (maos[k][0] - vagas[vaga][0]) ** 2 + (maos[k][1] - vagas[vaga][1]) ** 2)
                    atrib[vaga] = k
                    livres.remove(k)
            # sobrou mão: vai para a vaga livre pelo lado da tela
            for k in sorted(livres, key=lambda k: maos[k][0]):
                vaga = "esq" if atrib["esq"] is None and (atrib["dir"] is not None or maos[k][0] < 0.5 or len(livres) > 1) else "dir"
                if atrib[vaga] is None:
                    atrib[vaga] = k
            for vaga in ("esq", "dir"):
                k = atrib[vaga]
                if k is None:
                    brutos[vaga].append(None)
                    perdida[vaga] += 1
                else:
                    brutos[vaga].append(maos[k])
                    vagas[vaga], perdida[vaga] = maos[k][:2], 0
        if "pose" in dets:
            r = dets["pose"].detect_for_video(img, ts)
            k = escolhe(r.pose_landmarks, lambda lm: (lm[0].x, lm[0].y), i)  # ponto 0 da pose = nariz
            brutos["pose"].append([c for p in r.pose_landmarks[k] for c in (p.x, p.y, p.visibility)] if k is not None else None)
        if "rosto" in dets:
            r = dets["rosto"].detect_for_video(img, ts)
            k = escolhe(r.face_landmarks, lambda lm: (lm[1].x, lm[1].y), i)
            if k is not None:
                lm = r.face_landmarks[k]
                ultimo[0] = (lm[1].x, lm[1].y)
                brutos["rosto"].append([c for j in idx_rosto for c in (lm[j].x, lm[j].y)])
                if a.expressoes and r.face_blendshapes:
                    bs = {b.category_name: b.score for b in r.face_blendshapes[k]}
                    brutos["expressoes"].append([bs.get(n, 0.0) for n in EXPRESSOES])
                else:
                    brutos["expressoes"].append(None)
            else:
                brutos["rosto"].append(None)
                brutos["expressoes"].append(None)
        if i % 100 == 0:
            print(f"\r  quadro {i}", end="", flush=True)
    print()
    for d in dets.values():
        d.close()

    def lisa(lista, beta=0.05, sem_suavizar=()):
        """Suaviza cada coordenada ao longo do tempo; a visibilidade da pose (sem_suavizar) só é arredondada."""
        if not lista or all(x is None for x in lista):
            return None
        n_coord = len(next(x for x in lista if x is not None))
        cols = []
        for c in range(n_coord):
            serie = [x[c] if x is not None else None for x in lista]
            cols.append([None if v is None else round(v, 3) for v in serie] if c in sem_suavizar
                        else suaviza(serie, fps, a.liso, beta, max_buraco=int(fps * 0.25)))
        return [None if cols[0][k] is None else [round(col[k], 4) if col[k] is not None else 0.0 for col in cols]
                for k in range(len(lista))]

    out = {"video": video.name, "fps": fps, "largura": W, "altura": H, "quadros": len(brutos["esq"] or brutos["pose"] or brutos["rosto"])}
    resumo = []
    if "maos" in dets:
        out["maos"] = {v: lisa(brutos[v], beta=0.08) for v in ("esq", "dir")}  # mão é rápida: beta maior
        for v in ("esq", "dir"):
            resumo.append(f"mão {v} {sum(x is not None for x in brutos[v])}")
    if "pose" in dets:
        out["pose"] = lisa(brutos["pose"], sem_suavizar={c for c in range(99) if c % 3 == 2})
        resumo.append(f"corpo {sum(x is not None for x in brutos['pose'])}")
    if "rosto" in dets:
        out["rosto"] = lisa(brutos["rosto"], beta=0.03)
        out["rosto_indices"] = idx_rosto if a.rosto_completo else ROSTO_CHAVE
        resumo.append(f"rosto {sum(x is not None for x in brutos['rosto'])}")
        if a.expressoes:
            out["expressoes_nomes"] = EXPRESSOES
            out["expressoes"] = lisa(brutos["expressoes"], beta=0.2)
    salvar_json(saida, out, compacto=True)
    sela(saida, video, params)
    print(f"Pronto: {saida} ({', '.join(resumo)} de {out['quadros']} quadros; {saida.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
