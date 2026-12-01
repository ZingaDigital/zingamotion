"""Rosto principal em cada quadro (YuNet, do OpenCV). Leve e rápido: serve para zoom e reenquadre.

  python rosto.py --filme cliente [--video midia/editado.mp4] [--motor yunet|mediapipe]

Saída: films/<filme>/dados/rosto-<vídeo>.json (um por vídeo analisado) e dados/rosto.json, que é sempre o da
base (o vídeo embaixo do motion; enquanto não há base, o do vídeo mais recente)
  quadros[i] = [cx, cy, largura, altura, olhos_y, confiança] normalizados 0..1, ou null sem rosto.
Vários rostos na cena: segue o maior no começo e depois o mais próximo do anterior (não pula de pessoa).
"""
import argparse
import shutil
from pathlib import Path

from comum import baixar, em_cache, erro, ffprobe, passo, pasta_filme, quadros, salvar_json, sela, suaviza

YUNET = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
BLAZE = "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite"


def video_padrao(filme: Path) -> Path:
    for n in ("base.mp4", "editado.mp4", "fonte.mp4"):
        if (filme / "midia" / n).exists():
            return filme / "midia" / n
    erro(f"nenhum vídeo em {filme}/midia (rode ingerir.py)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--video", help="padrão: midia/base.mp4, senão editado.mp4, senão fonte.mp4")
    ap.add_argument("--motor", choices=["yunet", "mediapipe"], default="yunet")
    ap.add_argument("--analise", type=int, default=640, help="largura em que a detecção roda (mais = acha rosto menor, mais lento)")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    video = Path(a.video) if a.video else video_padrao(filme)
    if not video.is_absolute() and not video.exists():
        video = filme / video
    saida = filme / "dados" / f"rosto-{video.stem}.json"
    principal = video.name == "base.mp4" or not (filme / "midia" / "base.mp4").exists()
    params = {"motor": a.motor, "analise": a.analise, "v": 1}
    if em_cache(saida, video, params):
        print(f"{saida.name} já está em dia")
        if principal:
            shutil.copyfile(saida, filme / "dados" / "rosto.json")
        return
    info = ffprobe(video)
    W, H = info["largura"], info["altura"]
    fps = round(info["fps_nominal"], 3)
    esc = min(1.0, a.analise / W)
    w2, h2 = int(W * esc), int(H * esc)

    import cv2

    if a.motor == "yunet":
        det = cv2.FaceDetectorYN.create(str(baixar(YUNET, "face_detection_yunet_2023mar.onnx")), "", (w2, h2), 0.7, 0.3, 50)

        def detecta(q, _i):
            _, f = det.detect(cv2.resize(q, (w2, h2)) if esc < 1 else q)
            out = []
            for r in (f if f is not None else []):
                x, y, w, h = r[:4]
                olhos = (r[5] + r[7]) / 2  # y dos dois olhos
                out.append([float(v) for v in ((x + w / 2) / w2, (y + h / 2) / h2, w / w2, h / h2, olhos / h2, r[14])])
            return out
    else:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        det = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
            base_options=BaseOptions(model_asset_path=str(baixar(BLAZE, "blaze_face_short_range.tflite"))),
            running_mode=vision.RunningMode.VIDEO, min_detection_confidence=0.5))

        def detecta(q, i):
            img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(cv2.resize(q, (w2, h2)), cv2.COLOR_BGR2RGB))
            r = det.detect_for_video(img, int(i * 1000 / fps))
            out = []
            for d in r.detections:
                b = d.bounding_box
                olhos = (d.keypoints[0].y + d.keypoints[1].y) / 2
                out.append([(b.origin_x + b.width / 2) / w2, (b.origin_y + b.height / 2) / h2, b.width / w2, b.height / h2,
                            olhos, d.categories[0].score])
            return out

    passo(f"detectando rosto em {video.name} ({a.motor}, {w2}x{h2})")
    brutos, ant = [], None
    for i, q in quadros(video):
        cands = detecta(q, i)
        if not cands:
            brutos.append(None)
        else:
            if ant is None:
                esc_r = max(cands, key=lambda c: c[2] * c[3])
            else:
                esc_r = min(cands, key=lambda c: (c[0] - ant[0]) ** 2 + (c[1] - ant[1]) ** 2)
            brutos.append(esc_r)
            ant = esc_r
        if i % 200 == 0:
            print(f"\r  quadro {i}", end="", flush=True)
    print()
    if hasattr(det, "close"):
        det.close()
    n = len(brutos)
    achados = sum(b is not None for b in brutos)
    if not achados:
        erro("nenhum rosto encontrado. Rosto pequeno demais? Tente --analise 1280")

    # posição: segue rápido; tamanho e olhos: mais lisos (respiração e piscada não podem mexer a câmera)
    cols = []
    for k, (mc, beta) in enumerate([(0.8, 0.02), (0.8, 0.02), (0.3, 0.0), (0.3, 0.0), (0.5, 0.01)]):
        cols.append(suaviza([b[k] if b else None for b in brutos], fps, mc, beta))
    lisos = []
    for i in range(n):
        if cols[0][i] is None:
            lisos.append(None)
        else:
            lisos.append([round(c[i], 4) for c in cols] + [round(brutos[i][5], 2) if brutos[i] else 0.0])
    salvar_json(saida, {"video": str(video.name), "fps": fps, "largura": W, "altura": H, "motor": a.motor,
                        "campos": ["cx", "cy", "largura", "altura", "olhos_y", "confianca"], "quadros": lisos}, compacto=True)
    sela(saida, video, params)
    if principal:
        shutil.copyfile(saida, filme / "dados" / "rosto.json")
    print(f"Pronto: {saida} (rosto em {achados}/{n} quadros, {100 * achados / n:.0f}%)")


if __name__ == "__main__":
    main()
