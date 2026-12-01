"""Recorte da pessoa em todos os quadros (BEN2 Base, licença MIT): máscara em tons de cinza para pôr texto ATRÁS
da pessoa, escurecer só o fundo ou contornar a silhueta.

  python recorte.py --filme cliente [--motor ben2|mediapipe] [--video midia/base.mp4] [--encolher 1]

--motor mediapipe: segmentador de pessoa do MediaPipe. Rápido na CPU, borda de cabelo bem pior. Use para
rascunho e para testar a composição; o final sai com BEN2 (padrão).

Saída: films/<filme>/midia/matte.mkv (FFV1 cinza, sem perda; branco = pessoa), do mesmo tamanho e quadros da base.

Duas diferenças de propósito em relação ao inference() do pacote ben2:
1. usa a saída do modelo como ela é (0..1). O inference() normaliza cada quadro pelo próprio mínimo/máximo,
   o que muda a intensidade do recorte de um quadro para o outro: em vídeo, pisca.
2. mediana de 3 quadros vizinhos por pixel (offline, determinística): tira o chiado da borda sem atrasar.
Desempenho: o BEN2 roda a 1024x1024 por quadro. Na RTX 2050 conte alguns quadros por segundo; na CPU, segundos
por quadro. Rode em segundo plano e só na base final (depois de cortar e enquadrar).
"""
import argparse
from pathlib import Path

from comum import Gravador, baixar, dispositivo, em_cache, erro, ffprobe, passo, pasta_filme, quadros, sela

from rosto import video_padrao

SEGMENTADOR = ("https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/"
               "float32/latest/selfie_multiclass_256x256.tflite")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("--video")
    ap.add_argument("--encolher", type=int, default=1, help="px que a borda da máscara recua (tira halo do fundo)")
    ap.add_argument("--sem-estabilizar", action="store_true")
    ap.add_argument("--motor", choices=["ben2", "mediapipe"], default="ben2")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    video = Path(a.video) if a.video else video_padrao(filme)
    if not video.exists():
        video = filme / video
    saida = filme / "midia" / "matte.mkv"
    params = {"enc": a.encolher, "est": not a.sem_estabilizar, "motor": a.motor, "v": 1}
    if em_cache(saida, video, params):
        print("matte.mkv já está em dia")
        return

    import cv2
    import numpy as np

    info = ffprobe(video)
    W, H, fps = info["largura"], info["altura"], info["fps_nominal"]
    nucleo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * a.encolher + 1,) * 2) if a.encolher > 0 else None

    if a.motor == "ben2":
        try:
            import torch
            import torch.nn.functional as F
            from ben2 import BEN_Base
            from ben2.modeling_ben2 import img_transform, img_transform32
            from PIL import Image
        except ImportError as e:
            erro(f"falta o BEN2 ({e}). Rode checar.py, ou use --motor mediapipe para rascunho.")
        disp = dispositivo()
        if disp == "mps":
            disp = "cpu"  # o forward do BEN2 usa autocast de CUDA; na Apple fica na CPU
        passo(f"carregando BEN2 ({disp})")
        modelo = BEN_Base.from_pretrained("PramaLLC/BEN2").to(disp).eval()
        tf = img_transform if disp == "cuda" else img_transform32

        def bruto(q_bgr, _i):
            img = Image.fromarray(cv2.cvtColor(q_bgr, cv2.COLOR_BGR2RGB)).resize((1024, 1024), Image.LANCZOS)
            x = tf(img).unsqueeze(0).to(disp)
            with torch.inference_mode():
                r = modelo(x).float()
            r = F.interpolate(r, size=(H, W), mode="bilinear", align_corners=False)[0, 0].clamp(0, 1)
            return r.cpu().numpy()
    else:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        seg = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=BaseOptions(model_asset_path=str(baixar(SEGMENTADOR, "selfie_multiclass_256x256.tflite"))),
            running_mode=vision.RunningMode.VIDEO, output_confidence_masks=True))

        def bruto(q_bgr, i):
            r = seg.segment_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(q_bgr, cv2.COLOR_BGR2RGB)),
                                      int(round(i * 1000 / fps)))
            fundo = r.confidence_masks[0].numpy_view()  # categoria 0 = fundo
            return cv2.resize(1.0 - fundo, (W, H), interpolation=cv2.INTER_LINEAR)

    def alfa(q_bgr, i):
        m = (np.clip(bruto(q_bgr, i), 0, 1) * 255).astype(np.uint8)
        if nucleo is not None:
            m = cv2.erode(m, nucleo)
        return m

    passo(f"recortando a pessoa em {video.name} ({W}x{H}, {info['duracao']:.1f}s)")
    g = Gravador(saida, W, H, fps, cinza=True)
    janela, n = [], 0
    for i, q in quadros(video):
        janela.append(alfa(q, i))
        if a.sem_estabilizar:
            g.escreve(janela.pop(0))
        elif len(janela) == 3:
            g.escreve(np.median(np.stack(janela), axis=0).astype(np.uint8))
            janela.pop(0)
        elif i == 1:
            g.escreve(janela[0])  # 1º quadro: sem vizinho anterior
        n = i + 1
        if i % 30 == 0:
            print(f"\r  quadro {i}", end="", flush=True)
    if not a.sem_estabilizar and janela:
        g.escreve(janela[-1])  # último quadro
    g.fecha()
    if a.motor == "mediapipe":
        seg.close()
    print()
    sela(saida, video, params)
    print(f"Pronto: {saida} ({n} quadros). Confira com conferir.py: borda no cabelo e mãos rápidas.")


if __name__ == "__main__":
    main()
