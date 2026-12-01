"""Utilidades compartilhadas da edição falada: pastas do filme, ffprobe, ffmpeg, cache de modelos, filtro One Euro.

Layout de um projeto (tudo relativo à pasta onde os comandos rodam):
  bruto/                     material filmado original (nunca é alterado)
  films/<filme>/index.html   o filme em motion (seek(t)), servido pelo render.mjs
  films/<filme>/dados/       JSON da análise (a página lê daqui)
  films/<filme>/midia/       vídeos intermediários: fonte, editado, enquadrado, matte, fotos
  out/                       renders
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # console do Windows não derruba o script por causa de acento
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

os.environ.setdefault("GLOG_minloglevel", "2")  # MediaPipe/TFLite falam demais no terminal
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
CACHE = Path(os.environ.get("ZINGA_CACHE", Path.home() / ".cache" / "zinga-edicao"))
WIN = sys.platform == "win32"


def erro(msg: str, codigo: int = 1):
    print(f"ERRO: {msg}", file=sys.stderr)
    sys.exit(codigo)


def passo(msg: str):
    print(f"> {msg}", flush=True)


# ---------- pastas ----------
def pasta_filme(nome: str) -> Path:
    p = Path("films") / nome
    (p / "dados").mkdir(parents=True, exist_ok=True)
    (p / "midia").mkdir(parents=True, exist_ok=True)
    return p


def ler_json(p, padrao=None):
    p = Path(p)
    if not p.exists():
        return padrao
    return json.loads(p.read_text(encoding="utf-8"))


def salvar_json(p, obj, compacto=False):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compacto else json.dumps(obj, ensure_ascii=False, indent=1)
    p.write_text(txt, encoding="utf-8")
    return p


def meta(filme: Path) -> dict:
    m = ler_json(filme / "dados" / "meta.json")
    if not m:
        erro(f"{filme}/dados/meta.json não existe. Rode ingerir.py primeiro.")
    return m


# ---------- ffmpeg ----------
def tem(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def roda(args: list, quieto=True) -> str:
    """Roda um comando; se falhar, mostra o fim do stderr e para."""
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        erro(f"{args[0]} saiu com {r.returncode}\n{r.stderr[-2500:]}")
    if not quieto:
        print(r.stdout)
    return r.stdout


def ffprobe(video) -> dict:
    out = roda(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", video])
    d = json.loads(out)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        erro(f"{video} não tem trilha de vídeo")
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)

    def frac(x):
        n, _, den = (x or "0/1").partition("/")
        return float(n) / float(den or 1) if float(den or 1) else 0.0

    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int(v.get("tags", {}).get("rotate", rot))
    w, h = int(v["width"]), int(v["height"])
    if abs(rot) % 180 == 90:
        w, h = h, w
    r_fps, avg_fps = frac(v.get("r_frame_rate")), frac(v.get("avg_frame_rate"))
    return {
        "largura": w, "altura": h, "rotacao": rot,
        "fps_nominal": r_fps, "fps_medio": avg_fps,
        # celular grava em taxa variável: nominal e média divergem
        "vfr": abs(r_fps - avg_fps) > 0.01 * max(r_fps, 1),
        "duracao": float(d["format"].get("duration", v.get("duration", 0))),
        "audio": a is not None,
        "quadros": int(v.get("nb_frames", 0) or 0),
    }


_nvenc = None


def codificador_rapido() -> list:
    """Codificador dos intermediários: NVENC na placa NVIDIA quando existe, x264 rápido quando não.
    O final do filme sempre sai em libx264 CRF 16 (regra do estúdio), nunca daqui."""
    global _nvenc
    if _nvenc is None:
        teste = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.2",
                                "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True)
        _nvenc = teste.returncode == 0
    if _nvenc:
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "16", "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p"]


# ---------- quadros ----------
def quadros(video, rgb=False):
    """Itera (indice, quadro) com OpenCV. Só use em vídeo com taxa fixa (saída do ingerir.py)."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        erro(f"OpenCV não abriu {video}")
    i = 0
    try:
        while True:
            ok, q = cap.read()
            if not ok:
                break
            yield i, (cv2.cvtColor(q, cv2.COLOR_BGR2RGB) if rgb else q)
            i += 1
    finally:
        cap.release()


class Gravador:
    """Recebe quadros BGR (numpy) e grava com o ffmpeg, opcionalmente copiando o áudio de outro arquivo."""

    def __init__(self, saida, largura, altura, fps, audio_de=None, cinza=False, codec=None):
        self.saida = Path(saida)
        args = ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray" if cinza else "bgr24",
                "-s", f"{largura}x{altura}", "-r", str(fps), "-i", "-"]
        if audio_de:
            args += ["-i", str(audio_de), "-map", "0:v", "-map", "1:a?", "-c:a", "copy"]  # sem -shortest: ele come os últimos quadros do pipe
        if cinza:  # máscara: sem perda, 8 bits, tons de cinza
            args += ["-c:v", "ffv1", "-pix_fmt", "gray"]
        else:
            args += codec or codificador_rapido()
        self.p = subprocess.Popen(args + [str(self.saida)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def escreve(self, quadro):
        self.p.stdin.write(quadro.tobytes())

    def fecha(self):
        self.p.stdin.close()
        err = self.p.stderr.read().decode("utf-8", "replace")
        if self.p.wait() != 0:
            erro(f"ffmpeg falhou gravando {self.saida}\n{err[-2000:]}")


# ---------- cache e modelos ----------
def impressao(arquivo) -> str:
    """Identidade rápida de um arquivo (tamanho + data + 1 MB do começo e do fim) para saber se a análise vale."""
    p = Path(arquivo)
    h = hashlib.sha1(f"{p.stat().st_size}:{int(p.stat().st_mtime)}".encode())
    with open(p, "rb") as f:
        h.update(f.read(1 << 20))
        f.seek(max(0, p.stat().st_size - (1 << 20)))
        h.update(f.read(1 << 20))
    return h.hexdigest()[:16]


def em_cache(saida, entrada, params: dict) -> bool:
    """True se a saída existe e foi gerada a partir desta mesma entrada com os mesmos parâmetros."""
    sel = Path(str(saida) + ".selo.json")
    return Path(saida).exists() and ler_json(sel) == {"entrada": impressao(entrada), "params": params}


def sela(saida, entrada, params: dict):
    salvar_json(Path(str(saida) + ".selo.json"), {"entrada": impressao(entrada), "params": params})


def baixar(url: str, nome: str) -> Path:
    """Baixa um peso de modelo uma vez para o cache (~/.cache/zinga-edicao)."""
    destino = CACHE / nome
    if destino.exists() and destino.stat().st_size > 1000:
        return destino
    CACHE.mkdir(parents=True, exist_ok=True)
    passo(f"baixando {nome}")
    tmp = destino.with_suffix(destino.suffix + ".parcial")
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
    except Exception as e:
        erro(f"não consegui baixar {url}\n{e}\nSe a rede bloqueia esse endereço, libere-o; não troque de modelo por conta própria.")
    if tmp.stat().st_size < 1000:
        erro(f"{url} devolveu um arquivo de {tmp.stat().st_size} bytes (ponteiro do Git LFS ou página de erro)")
    tmp.replace(destino)
    return destino


def dispositivo() -> str:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
    except ImportError:
        pass
    return "cpu"


def vram_gb() -> float:
    try:
        import torch

        if torch.cuda.is_available():
            return torch.cuda.get_device_properties(0).total_memory / 1024**3
    except ImportError:
        pass
    return 0.0


# ---------- suavização determinística ----------
class OneEuro:
    """Filtro One Euro (Casiez et al., 2012): tira o tremor do rastreio sem atrasar movimento rápido.
    min_corte baixo = mais liso parado; beta alto = segue melhor o movimento rápido."""

    def __init__(self, fps, min_corte=1.0, beta=0.02, d_corte=1.0):
        self.fps, self.min_corte, self.beta, self.d_corte = fps, min_corte, beta, d_corte
        self.x = self.dx = None

    @staticmethod
    def _alfa(fps, corte):
        tau = 1.0 / (2 * math.pi * corte)
        return 1.0 / (1.0 + tau * fps)

    def __call__(self, x):
        if self.x is None:
            self.x, self.dx = x, 0.0
            return x
        dx = (x - self.x) * self.fps
        a_d = self._alfa(self.fps, self.d_corte)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        corte = self.min_corte + self.beta * abs(self.dx)
        a = self._alfa(self.fps, corte)
        self.x = a * x + (1 - a) * self.x
        return self.x


def suaviza(serie, fps, min_corte=1.0, beta=0.02, max_buraco=None):
    """Suaviza uma lista de números com buracos (None). Buraco curto é interpolado; longo continua None.
    Roda nos dois sentidos e tira a média: sem atraso de fase, e o resultado é sempre o mesmo."""
    n = len(serie)
    max_buraco = max_buraco if max_buraco is not None else int(fps * 0.5)
    vals = list(serie)
    i = 0
    while i < n:  # interpola buracos curtos
        if vals[i] is None:
            j = i
            while j < n and vals[j] is None:
                j += 1
            if 0 < i and j < n and (j - i) <= max_buraco:
                a, b = vals[i - 1], vals[j]
                for k in range(i, j):
                    vals[k] = a + (b - a) * (k - i + 1) / (j - i + 1)
            i = j
        else:
            i += 1

    def passada(seq):
        out, f = [], None
        for v in seq:
            if v is None:
                out.append(None)
                f = None
                continue
            f = f or OneEuro(fps, min_corte, beta)
            out.append(f(v))
        return out

    ida = passada(vals)
    volta = passada(vals[::-1])[::-1]
    return [None if a is None else round((a + b) / 2, 5) for a, b in zip(ida, volta)]
