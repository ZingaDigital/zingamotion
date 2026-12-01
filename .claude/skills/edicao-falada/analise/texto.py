"""Lógica pura sobre a lista de palavras (sem modelo nenhum): limpeza, recado falado, proposta de decupagem,
reajuste de tempos depois dos cortes. Cada palavra: {"p": texto, "i": início s, "f": fim s, "c": confiança}."""
from __future__ import annotations

import re
import unicodedata

# comparadas COM acento: "hã" é hesitação, "há" é verbo. Nada de "é", "e", "a", "um": são palavras de verdade.
HESITACOES = {"hã", "ãh", "ãã", "éé", "ééé", "hum", "humm", "hm", "hmm", "ahn", "ãhn", "uh", "uhm"}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def limpa(palavras: list[dict], duracao: float | None = None) -> list[dict]:
    """Preenche palavra sem tempo (o alinhador falha em número, sigla, símbolo) interpolando entre as vizinhas,
    marca com "sem_tempo" para revisão e garante ordem e fim > início."""
    out = [dict(p) for p in palavras if (p.get("p") or "").strip()]
    n = len(out)
    for k, p in enumerate(out):
        if p.get("i") is None or p.get("f") is None:
            p["sem_tempo"] = True
            ant = next((out[j]["f"] for j in range(k - 1, -1, -1) if out[j].get("f") is not None), 0.0)
            j2 = next((j for j in range(k + 1, n) if out[j].get("i") is not None), None)
            prox = out[j2]["i"] if j2 is not None else (duracao or ant + 0.4 * (n - k))
            vazios = (j2 if j2 is not None else n) - k
            passo = max(0.05, (prox - ant) / (vazios + 1))
            p["i"] = round(ant + passo * 0.1, 3) if p.get("i") is None else p["i"]
            p["f"] = round(min(prox, p["i"] + passo), 3) if p.get("f") is None else p["f"]
        p["i"], p["f"] = round(float(p["i"]), 3), round(max(float(p["f"]), float(p["i"]) + 0.03), 3)
        p["c"] = round(float(p.get("c", 0.0) or 0.0), 3)
    out.sort(key=lambda p: p["i"])
    return out


def recados(palavras: list[dict], chave: str = "zinga anota", pausa_fim: float = 0.8) -> list[dict]:
    """Trecho falado para o editor, não para o vídeo: começa na palavra-chave e vai até a próxima pausa longa.
    Marca as palavras com "recado": True e devolve [{i, f, texto}]."""
    alvo = norm(chave).split()
    if not alvo:
        return []
    achados, k = [], 0
    toks = [norm(p["p"]) for p in palavras]
    while k < len(palavras):
        if toks[k:k + len(alvo)] == alvo:
            j = k + len(alvo)
            while j < len(palavras) and palavras[j]["i"] - palavras[j - 1]["f"] < pausa_fim:
                j += 1
            trecho = palavras[k:j]
            for p in trecho:
                p["recado"] = True
            achados.append({"i": trecho[0]["i"], "f": trecho[-1]["f"],
                            "texto": " ".join(p["p"] for p in trecho[len(alvo):]).strip()})
            k = j
        else:
            k += 1
    return achados


def frases(palavras: list[dict], pausa: float = 0.6) -> list[list[int]]:
    """Agrupa índices de palavras em frases separadas por pausa ou pontuação final."""
    grupos, atual = [], []
    for k, p in enumerate(palavras):
        if atual and (p["i"] - palavras[atual[-1]]["f"] >= pausa or palavras[atual[-1]]["p"].rstrip()[-1:] in ".?!"):
            grupos.append(atual)
            atual = []
        atual.append(k)
    if atual:
        grupos.append(atual)
    return grupos


def propoe_decupagem(palavras, duracao, silencio=0.4, respiro=0.12, janela_repeticao=40.0, min_igual=3):
    """Proposta inicial para o editor revisar (nunca aplicada sem olhar):
    remove recados, hesitações isoladas, silêncios longos e a tomada anterior quando a frase é repetida."""
    remover = []  # (i, f, motivo, texto)
    for r in [p for p in palavras if p.get("recado")]:
        remover.append((r["i"], r["f"], "recado", r["p"]))
    falas = [p for p in palavras if not p.get("recado")]
    for k, p in enumerate(falas):
        if re.sub(r"[^\w]+", "", p["p"].lower()) in HESITACOES:
            remover.append((p["i"], p["f"], "hesitação", p["p"]))
    # repetição: frase que começa igual a uma frase seguinte próxima = tomada errada, fica a última
    fr = frases(falas)
    for a_ in range(len(fr)):
        ini_a = [norm(falas[k]["p"]) for k in fr[a_]][:min_igual + 2]
        for b in range(a_ + 1, len(fr)):
            if falas[fr[b][0]]["i"] - falas[fr[a_][-1]]["f"] > janela_repeticao:
                break
            ini_b = [norm(falas[k]["p"]) for k in fr[b]][:min_igual + 2]
            n_ig = 0
            while n_ig < min(len(ini_a), len(ini_b)) and ini_a[n_ig] == ini_b[n_ig]:
                n_ig += 1
            if n_ig >= min(min_igual, len(ini_a)) and len(ini_a) >= 2:
                txt = " ".join(falas[k]["p"] for k in fr[a_])
                fim = max(falas[fr[a_][-1]]["f"], falas[fr[b][0]]["i"] - respiro)  # respiro antes da tomada boa
                remover.append((falas[fr[a_][0]]["i"], fim, "tomada repetida", txt))
                break
    # silêncios: entre falas, deixa um respiro de cada lado
    marcas = sorted([(p["i"], p["f"]) for p in falas])
    bordas = [(0.0, 0.0)] + marcas + [(duracao, duracao)]
    for (_, f0), (i1, _) in zip(bordas, bordas[1:]):
        if i1 - f0 > silencio + 2 * respiro:
            remover.append((f0 + respiro if f0 > 0 else 0.0, i1 - respiro if i1 < duracao else duracao, "silêncio", ""))
    # junta tudo em intervalos de manter
    remover.sort()
    juntos = []
    for i, f, m, t in remover:
        if f - i < 0.02:
            continue
        if juntos and i <= juntos[-1][1] + 0.05:
            juntos[-1] = (juntos[-1][0], max(f, juntos[-1][1]), juntos[-1][2] if m == "silêncio" else m, juntos[-1][3] or t)
        else:
            juntos.append((i, f, m, t))
    manter, t0 = [], 0.0
    for i, f, _, _ in juntos:
        if i - t0 > 0.05:
            manter.append([round(t0, 3), round(i, 3)])
        t0 = f
    if duracao - t0 > 0.05:
        manter.append([round(t0, 3), round(duracao, 3)])
    # trecho mantido sem nenhuma fala (sobra de silêncio entre dois cortes) vira flash na tela: sai também
    tem_fala = lambda x, b: any(x <= (p["i"] + p["f"]) / 2 < b for p in falas if re.sub(r"[^\w]+", "", p["p"].lower()) not in HESITACOES)
    for x, b in [m for m in manter if not tem_fala(*m)]:
        juntos.append((x, b, "sobra sem fala", ""))
    manter = [m for m in manter if tem_fala(*m)]
    juntos.sort()
    return {"manter": manter, "removidos": [{"i": round(i, 3), "f": round(f, 3), "motivo": m, "texto": t} for i, f, m, t in juntos]}


def remapeia(palavras: list[dict], manter: list[list[float]]) -> tuple[list[dict], list[float]]:
    """Leva as palavras para a linha do tempo editada. Palavra que caiu num corte some.
    Devolve (palavras novas, instantes dos cortes na linha editada)."""
    novas, cortes, acum = [], [], 0.0
    for k, (a, b) in enumerate(manter):
        if k:
            cortes.append(round(acum, 3))
        for p in palavras:
            meio = (p["i"] + p["f"]) / 2
            if a <= meio < b and not p.get("recado"):
                q = dict(p)
                q["i"] = round(max(p["i"], a) - a + acum, 3)
                q["f"] = round(min(p["f"], b) - a + acum, 3)
                novas.append(q)
        acum += b - a
    return novas, cortes
