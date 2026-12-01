"""Monta a pasta do filme para animar: copia as bibliotecas da motion-reel (motion.js, audio.js, nucleo.js), o
filmado.js e o modelo desta skill, e o motor de render para a raiz do projeto.

  python montar.py --filme cliente [--forcar]

Nunca sobrescreve index.html nem planos/ que já existem (são o seu trabalho), a não ser com --forcar.
As bibliotecas são sempre atualizadas.
"""
import argparse
import shutil
from pathlib import Path

from comum import erro, pasta_filme

AQUI = Path(__file__).resolve().parent.parent           # .../skills/edicao-falada
REEL = AQUI.parent / "motion-reel"                      # skill irmã: motor e bibliotecas de movimento

ap = argparse.ArgumentParser()
ap.add_argument("--filme", required=True)
ap.add_argument("--forcar", action="store_true")
a = ap.parse_args()

if not (REEL / "motor" / "render.mjs").exists():
    erro(f"não achei a skill motion-reel em {REEL}. As duas skills precisam estar lado a lado na mesma pasta de skills.")
filme = pasta_filme(a.filme)
(filme / "lib").mkdir(exist_ok=True)
(filme / "planos").mkdir(exist_ok=True)
for nome in ("motion.js", "audio.js", "nucleo.js"):
    shutil.copy2(REEL / "modelo" / "lib" / nome, filme / "lib" / nome)
shutil.copy2(AQUI / "modelo" / "lib" / "filmado.js", filme / "lib" / "filmado.js")
for rel in ("index.html", "planos/exemplo.js"):
    destino = filme / rel
    if a.forcar or not destino.exists():
        shutil.copy2(AQUI / "modelo" / rel, destino)
        print(f"  {destino}")
for nome in ("render.mjs", "sfx.mjs", "revisao.py", "emenda.py", "beats.py"):
    origem, destino = REEL / "motor" / nome, Path(nome)
    if not destino.exists() or origem.stat().st_mtime > destino.stat().st_mtime:
        shutil.copy2(origem, destino)
        print(f"  {destino} (motor)")
if not Path("package.json").exists():
    Path("package.json").write_text('{\n  "private": true,\n  "type": "module",\n  "devDependencies": { "playwright": "^1.56.1" }\n}\n',
                                    encoding="utf-8")
    print("  package.json: rode  npm install  &&  npx playwright install chromium")
print(f"Pronto: {filme}. Prévia: abra o index.html por um servidor local; render: compor.py --filme {a.filme} --render")
