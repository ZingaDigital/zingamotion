"""Confere se a máquina roda a edição falada e diz o comando exato de cada coisa que falta.

  python checar.py              só confere
  python checar.py --instalar   instala os pacotes Python que faltam no ambiente ATUAL (use um venv próprio)

Alvo principal: Windows + NVIDIA. Funciona também em Mac e Linux (sem GPU NVIDIA, tudo vai para a CPU).
"""
import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
import urllib.request

sys.path.insert(0, __import__("os").path.dirname(__file__))
from comum import WIN  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--instalar", action="store_true")
a = ap.parse_args()

faltas, avisos = [], []


def ok(m):
    print(f"  ok     {m}")


def falta(m, cmd):
    faltas.append((m, cmd))
    print(f"  FALTA  {m}\n         -> {cmd}")


def aviso(m):
    avisos.append(m)
    print(f"  AVISO  {m}")


def saida(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=False)
        return (r.stdout + r.stderr) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def tem_pacote(nome):
    return importlib.util.find_spec(nome) is not None


PY = "python" if WIN else "python3"
print("Sistema")
v = sys.version_info
if (3, 10) <= v[:2] <= (3, 13):
    ok(f"Python {v.major}.{v.minor}")
else:
    falta(f"Python {v.major}.{v.minor} (WhisperX exige 3.10 a 3.13)",
          "py -3.12 -m venv .venv-edicao  &&  .venv-edicao\\Scripts\\activate" if WIN
          else "python3.12 -m venv .venv-edicao && source .venv-edicao/bin/activate")
if sys.prefix == sys.base_prefix:
    aviso("fora de um venv: PyTorch e WhisperX puxam versões fixas de muita coisa; crie .venv-edicao para não quebrar o Python do sistema")

ff = saida(["ffmpeg", "-hide_banner", "-encoders"])
if ff:
    ok("ffmpeg")
    from comum import codificador_rapido

    if "h264_nvenc" in codificador_rapido():
        ok("ffmpeg com NVENC funcionando (intermediários codificados na placa)")
    if "prores_ks" not in ff:
        falta("ffmpeg sem prores_ks (camadas com transparência)", "winget install Gyan.FFmpeg.Shared" if WIN else "instale uma build completa do ffmpeg")
    if WIN and not list(__import__("pathlib").Path(shutil.which("ffmpeg")).parent.glob("avcodec-*.dll")):
        falta("ffmpeg não é a versão 'shared' (o WhisperX no Windows precisa das DLLs dele)",
              "winget uninstall Gyan.FFmpeg ; winget install Gyan.FFmpeg.Shared  (feche e abra o terminal depois)")
else:
    falta("ffmpeg", "winget install Gyan.FFmpeg.Shared" if WIN else "brew install ffmpeg / sudo apt install ffmpeg")
node = saida(["node", "--version"])
if node and int(re.findall(r"\d+", node)[0]) >= 20:
    ok(f"Node {node.strip()}")
else:
    falta("Node 20+", "winget install OpenJS.NodeJS.LTS" if WIN else "https://nodejs.org")

print("GPU")
smi = saida(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
cuda_driver = None
if smi:
    nome, mem, drv = [x.strip() for x in smi.strip().splitlines()[0].split(",")]
    cab = saida(["nvidia-smi"]) or ""
    m = re.search(r"CUDA Version:\s*([\d.]+)", cab)
    cuda_driver = float(m.group(1)) if m else None
    ok(f"{nome}, {int(mem) / 1024:.1f} GB, driver {drv}, CUDA até {cuda_driver}")
    if int(mem) < 6000:
        aviso(f"{int(mem) / 1024:.0f} GB de VRAM: a transcrição usa large-v3-turbo em int8 e lote pequeno; "
              "um modelo por vez (os scripts já liberam a memória entre etapas)")
else:
    aviso("sem GPU NVIDIA visível: tudo roda na CPU. BEN2 vira o gargalo (minutos por segundo de vídeo)")

indice = "cu128" if (cuda_driver or 0) >= 12.8 else "cu126"
if cuda_driver and cuda_driver < 12.6:
    falta(f"driver NVIDIA antigo (CUDA {cuda_driver})", "atualize o driver pelo Lenovo Vantage ou nvidia.com (precisa de CUDA 12.6+)")

print("Pacotes Python")
pip_torch = (f"{PY} -m pip install torch==2.8.* torchvision==0.23.* torchaudio==2.8.* "
             f"--index-url https://download.pytorch.org/whl/{indice if smi else 'cpu'}")
if tem_pacote("torch"):
    import torch

    cuda = torch.cuda.is_available()
    ok(f"torch {torch.__version__} {'com CUDA' if cuda else 'SÓ CPU'}")
    if smi and not cuda:
        falta("torch instalado sem CUDA (veio do PyPI padrão)", f"{PY} -m pip uninstall -y torch torchvision torchaudio && {pip_torch}")
    if not torch.__version__.startswith("2.8"):
        aviso(f"torch {torch.__version__}: o WhisperX 3.8 fixa torch 2.8; instalar o whisperx vai trocar a versão")
else:
    falta("torch (instale ANTES do whisperx, senão vem a versão sem CUDA)", pip_torch)

PACOTES = [
    ("whisperx", "whisperx", "transcrição com tempo por palavra"),
    ("mediapipe", "mediapipe", "pontos de rosto, mãos e corpo (traz o opencv-contrib)"),
    ("cv2", "opencv-contrib-python", "YuNet e leitura de vídeo"),
    ("ben2", "git+https://github.com/PramaLLC/BEN2.git", "recorte da pessoa (BEN2)"),
    ("transformers", "transformers", "Depth Anything"),
]
OPCIONAIS = [
    ("scenedetect", "scenedetect", "achar cortes em material com vários planos"),
    ("demucs", "demucs", "separar voz de música"),
]
instalar = []
for mod, pip, para in PACOTES:
    if tem_pacote(mod):
        ok(f"{mod} ({para})")
    else:
        falta(f"{mod} ({para})", f"{PY} -m pip install \"{pip}\"")
        instalar.append(pip)
for mod, pip, para in OPCIONAIS:
    if tem_pacote(mod):
        ok(f"{mod} (opcional: {para})")
    else:
        print(f"  --     {mod} (opcional: {para}) -> {PY} -m pip install {pip}")
if tem_pacote("cv2"):
    import cv2

    if not hasattr(cv2, "FaceDetectorYN"):
        falta("OpenCV sem FaceDetectorYN", f"{PY} -m pip install -U opencv-contrib-python")
    lista = saida([sys.executable, "-m", "pip", "list"]) or ""
    if re.search(r"^opencv-python\s", lista, re.M) and re.search(r"^opencv-contrib-python\s", lista, re.M):
        aviso("opencv-python e opencv-contrib-python instalados juntos brigam pelo mesmo cv2: "
              f"{PY} -m pip uninstall -y opencv-python opencv-contrib-python && {PY} -m pip install opencv-contrib-python")
if WIN and tem_pacote("whisperx"):
    try:
        import whisperx  # noqa: F401
    except Exception as e:
        aviso(f"whisperx não importa fora do transcrever.py ({str(e)[:160]}). Normal no Windows: o transcrever.py "
              "registra as DLLs do FFmpeg shared e do torch antes. Se ele também falhar: winget install Gyan.FFmpeg.Shared")

print("Rede (pesos dos modelos)")
for host, para in [("https://huggingface.co", "WhisperX, alinhamento em português, BEN2, Depth Anything"),
                   ("https://storage.googleapis.com/mediapipe-models/", "MediaPipe"),
                   ("https://media.githubusercontent.com", "YuNet")]:
    try:
        urllib.request.urlopen(urllib.request.Request(host, method="HEAD"), timeout=10)
        ok(host)
    except urllib.error.HTTPError:
        ok(host)  # respondeu (404/405 numa raiz é normal): o host está acessível
    except Exception:
        falta(f"sem acesso a {host} ({para})", "libere esse host na rede/proxy")

if a.instalar and instalar:
    if sys.prefix == sys.base_prefix:
        print("\nNão instalo fora de um venv. Crie e ative o .venv-edicao e rode de novo.")
        sys.exit(1)
    if not tem_pacote("torch"):
        print(f"\n> {pip_torch}")
        subprocess.run([sys.executable] + pip_torch.split()[1:], check=False)
    for p in instalar:
        print(f"\n> pip install {p}")
        subprocess.run([sys.executable, "-m", "pip", "install", p], check=False)
    print("\nInstalação terminou. Rode checar.py de novo para confirmar.")
    sys.exit(0)

print()
if faltas:
    print(f"Falta {len(faltas)} item(ns). Rode os comandos acima (ou checar.py --instalar dentro do venv).")
    sys.exit(1)
print("Pronto." + (f" ({len(avisos)} aviso(s) acima)" if avisos else ""))
