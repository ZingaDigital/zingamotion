"""Decupagem em duas etapas, com o OK do usuário no meio.

  python decupar.py --filme cliente --propor [--silencio 0.4]
      lê dados/palavras-fonte.json e escreve dados/decupagem.json (máquina) + docs/decupagem.md (para ler).
      Edite decupagem.json se precisar (é só a lista "manter" de [início, fim] em segundos da fonte).
  python decupar.py --filme cliente --aplicar
      corta a fonte num passe só -> midia/editado.mp4; palavras na linha editada -> dados/palavras.json;
      instantes dos cortes -> dados/cortes.json (o enquadrar.py pula a câmera neles).
"""
import argparse
import re
import tempfile
from pathlib import Path

from comum import codificador_rapido, erro, ffprobe, ler_json, passo, pasta_filme, roda, salvar_json
from texto import propoe_decupagem, remapeia


def mmss(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def ffmpeg_filtro_arquivo():
    """O Windows corta linha de comando em 8191 caracteres: filtro grande vai em arquivo.
    ffmpeg 7+ usa -/filter_complex; o antigo usa -filter_complex_script."""
    v = roda(["ffmpeg", "-hide_banner", "-version"]).split()[2]
    maior = int(re.match(r"n?(\d+)", v).group(1)) if re.match(r"n?(\d+)", v) else 7
    return "-/filter_complex" if maior >= 7 else "-filter_complex_script"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filme", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--propor", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    ap.add_argument("--silencio", type=float, default=0.4, help="pausa maior que isso vira corte")
    ap.add_argument("--respiro", type=float, default=0.12, help="ar que fica antes e depois da fala no corte")
    a = ap.parse_args()

    filme = pasta_filme(a.filme)
    fonte = filme / "midia" / "fonte.mp4"
    pal = ler_json(filme / "dados" / "palavras-fonte.json")
    if not pal:
        erro("dados/palavras-fonte.json não existe: rode transcrever.py na fonte (antes de cortar)")
    arq = filme / "dados" / "decupagem.json"

    if a.propor:
        prop = propoe_decupagem(pal["palavras"], pal["duracao"], a.silencio, a.respiro)
        salvar_json(arq, prop)
        recs = ler_json(filme / "dados" / "recados.json", [])
        fica = sum(b - x for x, b in prop["manter"])
        linhas = [f"# Decupagem: {a.filme}", "",
                  f"Bruto {mmss(pal['duracao'])} -> editado {mmss(fica)} ({len(prop['manter'])} trechos, "
                  f"{len(prop['removidos'])} cortes). Para mudar: edite dados/decupagem.json e rode --aplicar.", ""]
        if recs:
            linhas += ["## Recados falados durante a gravação (leia antes de editar)", ""]
            linhas += [f"- {mmss(r['i'])}: {r['texto']}" for r in recs] + [""]
        linhas += ["## O que sai", "", "| de | até | motivo | texto |", "|---|---|---|---|"]
        linhas += [f"| {mmss(r['i'])} | {mmss(r['f'])} | {r['motivo']} | {r['texto'][:90]} |" for r in prop["removidos"]]
        linhas += ["", "## Texto que fica", ""]
        for x, b in prop["manter"]:
            txt = " ".join(p["p"] for p in pal["palavras"] if x <= (p["i"] + p["f"]) / 2 < b and not p.get("recado"))
            linhas.append(f"- **{mmss(x)}** {txt}")
        duv = [p for p in pal["palavras"] if p.get("sem_tempo") or p["c"] < 0.4]
        if duv:
            linhas += ["", "## Palavras para conferir (sem tempo ou baixa confiança)", "",
                       ", ".join(f"{p['p']} ({mmss(p['i'])})" for p in duv)]
        docs = Path("docs")
        docs.mkdir(exist_ok=True)
        (docs / "decupagem.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        print(f"Proposta: docs/decupagem.md e {arq}. Mostre ao usuário e espere o OK antes de --aplicar.")
        return

    dec = ler_json(arq)
    if not dec:
        erro("rode --propor primeiro")
    manter = [[float(x), float(b)] for x, b in dec["manter"] if b - x > 0.04]
    info = ffprobe(fonte)
    fps = ler_json(filme / "dados" / "meta.json")["fps"]
    # corta em quadro inteiro: senão vídeo e áudio de cada trecho ficam com durações diferentes e dessincronizam
    manter = [[round(x * fps) / fps, round(b * fps) / fps] for x, b in manter]
    manter = [[x, b] for x, b in manter if b > x]
    partes, rot = [], []
    for k, (x, b) in enumerate(manter):
        fade = min(0.012, (b - x) / 4)  # 12 ms nas bordas: corte de áudio sem estalo
        partes.append(f"[0:v]trim=start={x:.4f}:end={b:.4f},setpts=PTS-STARTPTS[v{k}]")
        partes.append(f"[0:a]atrim=start={x:.4f}:end={b:.4f},asetpts=PTS-STARTPTS,"
                      f"afade=t=in:d={fade:.3f},afade=t=out:st={b - x - fade:.4f}:d={fade:.3f}[a{k}]")
        rot.append(f"[v{k}][a{k}]")
    partes.append(f"{''.join(rot)}concat=n={len(manter)}:v=1:a=1[v][a]")
    editado = filme / "midia" / "editado.mp4"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(";\n".join(partes))
        script = f.name
    passo(f"cortando {len(manter)} trechos de {fonte.name} num passe só")
    roda(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", fonte, ffmpeg_filtro_arquivo(), script,
          "-map", "[v]", "-map", "[a]", *codificador_rapido(), "-g", str(int(fps)), "-c:a", "aac", "-b:a", "320k",
          "-movflags", "+faststart", editado])
    Path(script).unlink(missing_ok=True)

    novas, cortes = remapeia(pal["palavras"], manter)
    dur = sum(b - x for x, b in manter)
    salvar_json(filme / "dados" / "palavras-editado.json", {**pal, "video": "editado.mp4", "duracao": round(dur, 3),
                                                             "palavras": novas, "segmentos": []})
    salvar_json(filme / "dados" / "palavras.json", {**pal, "video": "editado.mp4", "duracao": round(dur, 3),
                                                     "palavras": novas, "segmentos": []})
    salvar_json(filme / "dados" / "cortes.json", {"video": "editado.mp4", "cortes": cortes, "manter_fonte": manter})
    real = ffprobe(editado)["duracao"]
    print(f"Pronto: {editado} ({mmss(real)}, esperado {mmss(dur)}; {len(cortes)} cortes; {len(novas)} palavras)")
    if abs(real - dur) > 2 / fps:
        print(f"  AVISO: duração diverge {real - dur:+.3f}s do planejado: confira a sincronia da legenda no fim")


if __name__ == "__main__":
    main()
