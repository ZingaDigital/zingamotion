"""Foto parada vira cena com profundidade (paralaxe / 2.5D): estima o que está perto e longe e separa em camadas.

  python profundidade.py --filme cliente fotos/loja.jpg [fotos/equipe.jpg ...] [--camadas 3]

Modelo: Depth Anything V2 SMALL (Apache-2.0). Base/Large/Giant (V2 e DA3) são CC-BY-NC: proibidos em trabalho de
cliente. Não troque por eles sem o usuário decidir.

Saída por foto, em films/<filme>/midia/fotos/<nome>/:
  profundidade.png   16 bits, branco = perto
  camada0.png        fundo inteiro, com o que estava atrás dos objetos da frente reconstruído (inpaint)
  camada1..N-1.png   RGBA, cada uma com tudo o que está mais perto que o seu limite
E dados/fotos.json com os arquivos e o quanto cada camada deve se mexer (0 = fundo parado, 1 = frente).
A página move as camadas com amplitudes diferentes; sem rotação de câmera grande (o inpaint não aguenta).
"""
import argparse
from pathlib import Path

import numpy as np

from comum import dispositivo, erro, ler_json, passo, pasta_filme, salvar_json


def limites_por_vale(prof, n):
    """Limites de camada nos VALES do histograma de profundidade (entre objetos), nunca no meio de um objeto.
    Só aceita vale de verdade (densidade bem menor que os picos ao lado); se não houver vales suficientes,
    devolve menos limites: menos camadas é melhor que uma pessoa cortada ao meio."""
    hist, bordas = np.histogram(prof, bins=100, range=(0, 1))
    h = np.convolve(hist.astype(float), np.ones(5) / 5, mode="same")
    cands = []
    for k in range(5, 95):
        if h[k] <= h[k - 1] and h[k] <= h[k + 1]:
            esq, dir_ = h[:k].max(), h[k + 1:].max()
            fundo = h[k] / max(1e-9, min(esq, dir_))
            if fundo < 0.5:
                cands.append((fundo, (bordas[k] + bordas[k + 1]) / 2))
    escolhidos = []
    for _, t in sorted(cands):
        if all(abs(t - e) >= 0.1 for e in escolhidos):
            escolhidos.append(float(t))
        if len(escolhidos) == n - 1:
            break
    return sorted(escolhidos)


def camadas(rgb, prof, n=3, folga=0.025, margem=None):
    """Separa a imagem em até n camadas por profundidade (prof 0..1, 1 = perto). Função pura: testável sem modelo.
    Limites nos vales da profundidade, borda suave de `folga`, e cada camada de baixo é reconstruída (inpaint)
    onde a de cima vai se mexer, para não aparecer buraco nem cópia fantasma do objeto."""
    import cv2

    H, W = prof.shape
    margem = margem or max(8, int(0.03 * max(H, W)))
    limites = limites_por_vale(prof, n)
    n = len(limites) + 1
    alfas = [np.ones_like(prof, dtype=np.float32)]
    for t in limites:
        alfas.append(np.clip((prof - (t - folga)) / (2 * folga), 0, 1).astype(np.float32))
    saida = []
    for k in range(n):
        cor = rgb.copy()
        if k + 1 < n:  # tudo que está acima desta camada (mais perto) vira buraco a reconstruir
            acima = (alfas[k + 1] > 0.05).astype(np.uint8) * 255
            acima = cv2.dilate(acima, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margem + 1,) * 2))
            # inpaint em resolução menor (rápido) e volta só nos pixels do buraco
            esc = min(1.0, 640 / max(H, W))
            pequeno = cv2.resize(cv2.cvtColor(cor, cv2.COLOR_RGB2BGR), (int(W * esc), int(H * esc)), interpolation=cv2.INTER_AREA)
            buraco = cv2.resize(acima, (int(W * esc), int(H * esc)), interpolation=cv2.INTER_NEAREST)
            cheio = cv2.inpaint(pequeno, buraco, max(3, int(margem * esc)), cv2.INPAINT_TELEA)
            cheio = cv2.cvtColor(cv2.resize(cheio, (W, H), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)
            m = (acima > 0)[..., None]
            cor = np.where(m, cheio, cor)
        a = (alfas[k] * 255).astype(np.uint8)
        saida.append(np.dstack([cor, a]))
    return saida, limites


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    ap.add_argument("fotos", nargs="+")
    ap.add_argument("--camadas", type=int, default=3)
    ap.add_argument("--modelo", default="depth-anything/Depth-Anything-V2-Small-hf")
    a = ap.parse_args()
    if any(x in a.modelo.lower() for x in ("base", "large", "giant")) and "small" not in a.modelo.lower():
        erro("esse tamanho do Depth Anything é CC-BY-NC (não comercial). Para trabalho de cliente use o Small.")

    import cv2

    try:
        from transformers import pipeline
    except ImportError:
        erro("falta transformers (rode checar.py)")
    filme = pasta_filme(a.filme)
    disp = dispositivo()
    passo(f"carregando {a.modelo} ({disp})")
    estima = pipeline("depth-estimation", model=a.modelo, device=0 if disp == "cuda" else -1)
    from PIL import Image

    registro = ler_json(filme / "dados" / "fotos.json", {})
    for f in a.fotos:
        p = Path(f)
        if not p.exists():
            erro(f"não achei {p}")
        nome = p.stem
        pasta = filme / "midia" / "fotos" / nome
        pasta.mkdir(parents=True, exist_ok=True)
        img = Image.open(p).convert("RGB")
        if max(img.size) > 2400:  # mais que isso só pesa no render
            img.thumbnail((2400, 2400), Image.LANCZOS)
        rgb = np.array(img)
        r = estima(img)
        d = r["predicted_depth"].squeeze().float().cpu().numpy()
        d = cv2.resize(d, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
        d = (d - d.min()) / max(1e-6, d.max() - d.min())  # Depth Anything: valor alto = perto
        cv2.imwrite(str(pasta / "profundidade.png"), (d * 65535).astype(np.uint16))
        cams, limites = camadas(rgb, d, a.camadas)
        if len(cams) < a.camadas:
            print(f"  {nome}: só {len(cams)} camada(s) separam sem cortar objeto no meio")
        arqs = []
        for k, c in enumerate(cams):
            arq = pasta / f"camada{k}.png"
            cv2.imwrite(str(arq), cv2.cvtColor(c, cv2.COLOR_RGBA2BGRA))
            arqs.append(f"midia/fotos/{nome}/camada{k}.png")
        registro[nome] = {"camadas": arqs, "mexe": [round(k / max(1, len(cams) - 1), 3) for k in range(len(cams))],
                          "largura": rgb.shape[1], "altura": rgb.shape[0], "limites": [round(x, 3) for x in limites]}
        print(f"  {nome}: {a.camadas} camadas em {pasta}")
    salvar_json(filme / "dados" / "fotos.json", registro)
    print(f"Pronto: dados/fotos.json ({len(registro)} foto(s)). Olhe as camadas antes de animar: borda ruim aparece no movimento.")


if __name__ == "__main__":
    main()
