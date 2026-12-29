"""Blog Autopilot - linha de comando.

Exemplos:
  python run.py check                          # testa chaves e conexoes
  python run.py analisar brasmed               # le o site e gera o perfil
  python run.py pautas brasmed                 # pesquisa palavras-chave e monta a fila
  python run.py escrever brasmed               # escreve o proximo artigo da fila (rascunho no WP)
  python run.py escrever brasmed --kw "Moringa Wirkung"
  python run.py escrever brasmed --teste       # nao envia ao WordPress, so gera o HTML local
  python run.py diario                         # 1 artigo para cada blog (use no agendador)
  python run.py atualizar brasmed [--url URL]   # reescreve um post antigo (rascunho "🔄")
  python run.py pedidos                        # escreve os pedidos feitos pelo chat (pasta pedidos/)
"""
from __future__ import annotations
import re

import html
import os
import argparse
import subprocess
import sys
import traceback

from autopilot.config import ROOT, env, load_blogs


def cmd_check(blogs) -> None:
    print("Blogs configurados:", ", ".join(blogs))
    try:
        from autopilot import llm
        llm.client().messages.create(model="claude-haiku-5-5", max_tokens=5,
                                     messages=[{"role": "user", "content": "ok"}])
        print("✔ Claude OK")
    except Exception as e:  # noqa: BLE001
        print("✘ Claude:", e)
    if env("NEURONWRITER_API_KEY", False):
        try:
            from autopilot.neuron import Neuron
            projects = Neuron().list_projects()
            print("✔ NeuronWriter OK. Projetos:")
            for p in projects:
                print(f"    {p.get('project')}  {p.get('name')}  {p.get('language')}  {p.get('engine')}")
        except Exception as e:  # noqa: BLE001
            print("✘ NeuronWriter:", e)
    if env("DIGISTORE24_API_KEY", False):
        try:
            from autopilot import digistore
            info = digistore.call("getUserInfo")
            print(f"✔ Digistore24 OK (usuario: {(info or {}).get('user_name') or (info or {}).get('user_id') or '?'})")
        except Exception as e:  # noqa: BLE001
            print("✘ Digistore24:", e)
    else:
        print("- Digistore24 nao configurado")
    try:
        from autopilot import dataforseo
        if dataforseo.enabled():
            import requests
            r = requests.get("https://api.dataforseo.com/v3/appendix/user_data", timeout=30,
                             auth=(env("DATAFORSEO_LOGIN"), env("DATAFORSEO_PASSWORD")))
            r.raise_for_status()
            bal = r.json()["tasks"][0]["result"][0]["money"]["balance"]
            print(f"✔ DataForSEO OK (saldo US$ {bal})")
        else:
            print("- DataForSEO nao configurado (opcional)")
    except Exception as e:  # noqa: BLE001
        print("✘ DataForSEO:", e)
    try:
        from autopilot import google_ads
        print("Google Ads (palavras-chave):", google_ads.testar(), "| ligado:", "sim" if google_ads.enabled() else "nao")
        print("Google Ads (cidade BH):", google_ads.testar_cidade())
    except Exception as e:  # noqa: BLE001
        print("✘ Google Ads:", e)
    try:  # so entra na caixa de e-mail de cada site para testar a senha: nao envia nada
        from autopilot import email_envio
        for _k, _b in blogs.items():
            _c = email_envio.conta(_b)
            if not email_envio.configurado(_c):
                print(f"- E-mail de {_k}: ainda nao configurado (Secret SMTP_PASSWORD_{_k.upper()})")
                continue
            try:
                email_envio.conectar(_c).quit()
                print(f"E-mail de {_k} ({_c.usuario}): login OK em {_c.host}")
            except Exception as e:  # noqa: BLE001
                print(f"✘ E-mail de {_k} ({_c.usuario}): {str(e)[:160]}")
    except Exception as e:  # noqa: BLE001
        print("✘ E-mail:", str(e)[:200])
    try:
        from autopilot import bing
        if bing.enabled():
            sites = [s.get("Url") for s in (bing._get("GetUserSites") or [])]
            print("✔ Bing Webmaster OK. Sites:", ", ".join(sites))
        else:
            print("- Bing Webmaster nao configurado (secret BING_API_KEY)")
    except Exception as e:  # noqa: BLE001
        print("✘ Bing:", e)
    for key, blog in blogs.items():
        try:
            from autopilot.wordpress import WordPress
            wp = WordPress(blog)
            plug = wp.session.get(f"{blog.url}/wp-json/autopilot/v1/ping", timeout=30)
            print(f"  {key}: plugin helper {('versao ' + plug.json().get('version', '?')) if plug.ok else 'antigo ou NAO encontrado'}")
            r = wp.session.get(f"{wp.base}/users/me", params={"context": "edit"}, timeout=30)
            if not r.ok:
                print(f"✘ WordPress {key}: HTTP {r.status_code} {r.text[:300]}")
                continue
            me = r.json()
            print(f"✔ WordPress {key}: logado como {me.get('name')} (funcao: {me.get('roles')})")
        except Exception as e:  # noqa: BLE001
            print(f"✘ WordPress {key}:", e)


def _palavra_do_produto(blog, pid: str) -> str:
    """Artigo em massa por produto: usa a pauta da fila desse produto; se nao houver, a melhor busca ja mapeada; se nao, o tema."""
    from autopilot.storage import read_json as _rj, write_json as _wj
    fila = _rj(blog.data_dir / "queue.json", [])
    for i, q in enumerate(fila):
        if q.get("product_id") == pid and q.get("keyword"):
            _wj(blog.data_dir / "queue.json", fila[:i] + fila[i + 1:])
            return q["keyword"]
    feitas = {str(h.get("keyword") or "").lower() for h in _rj(blog.data_dir / "history.json", [])}
    for q in (_rj(blog.data_dir / "buscas_por_produto.json", {}) or {}).get("pautas", []):
        if q.get("product_id") == pid and str(q.get("keyword") or "").lower() not in feitas:
            return q["keyword"]
    for p in blog.products:
        if p.id == pid:
            return (p.topics or [p.name])[0]
    raise RuntimeError(f"produto {pid} nao encontrado")


def cmd_pedidos(blogs, arquivo: str | None = None) -> None:
    """Processa pedidos/*.yaml (criados pelo Claude no chat): escreve agora e move para pedidos/feitos/."""
    from pathlib import Path
    import yaml
    from autopilot.pipeline import run_one

    pasta = Path(__file__).parent / "pedidos"
    feitos = pasta / "feitos"
    feitos.mkdir(parents=True, exist_ok=True)
    failed = False
    vistos = set()
    from autopilot.storage import read_json as _rj
    import time as _t
    inicio = _t.time()
    import subprocess
    for f in sorted(pasta.glob("*.yaml")):
        if arquivo and f.name != arquivo:
            continue
        # pega o estado mais novo do repositorio: se outra execucao ja fez este pedido, pula
        if os.getenv("GITHUB_ACTIONS"):
            subprocess.run("git add -A data pedidos && git -c user.name=bap -c user.email=bap@x commit -qm 'progresso' ; "
                           "bash tools/sync_git.sh", shell=True)
            if not f.exists():
                continue
        if _t.time() - inicio > 150 * 60:  # deixa o resto para a proxima execucao (o GitHub corta em 4h)
            print("Tempo da execucao quase no fim: o resto dos pedidos continua na proxima")
            break
        pedido = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        resultados = []
        itens = list(pedido.get("artigos", []) or [])
        parar = False
        for idx, item in enumerate(itens):
            if _t.time() - inicio > 150 * 60:
                print("Tempo da execucao quase no fim: o resto dos pedidos continua na proxima")
                parar = True
                break
            try:
                blog = blogs.get(item.get("blog"))
                if item.get("acao"):
                    # comando do painel (seo, indexar, arrumar-wp, produto-pautas, diario, aprovar...) na mesma fila
                    import subprocess as _sp
                    cmd = [sys.executable, str(Path(__file__)), str(item["acao"])] + ([item["blog"]] if item.get("blog") else [])
                    if item["acao"] == "aprovar":
                        cmd += ["--ids", str(item.get("keyword") or "")]
                    elif item["acao"] == "nicho":
                        cmd += ["--tema", str(item.get("keyword") or "")]
                    elif item["acao"] in ("trocar-link", "links", "concorrencia", "temas-decidir", "adsense-nichos", "dominios-expirados", "concorrentes-aluguel", "aluguel-cobertura", "adsense-pronto", "ativo-lote", "duplicados", "corrigir-site", "ano-novo","dor-prazer","links-quebrados", "seo-saude") and item.get("keyword"):
                        cmd += ["--kw", str(item["keyword"])]
                    rc = _sp.run(cmd).returncode
                    resultados.append({**item, "ok": rc == 0})
                    continue
                # nao faz o mesmo pedido duas vezes (cliques repetidos no painel)
                chave = (item.get("blog"), str(item.get("keyword") or "").lower().strip(), str(item.get("atualizar") or ""),
                         str(item.get("analisar") or ""), str(item.get("nicho") or ""), str(item.get("produto") or "") if not item.get("keyword") else "")
                if chave in vistos and str(item.get("atualizar")).lower() not in ("proximo", "auto"):
                    resultados.append({**item, "pulado": "pedido repetido"})
                    continue
                vistos.add(chave)
                if blog and item.get("keyword") and not item.get("analisar") and not item.get("atualizar"):
                    ja = [h for h in _rj(blog.data_dir / "history.json", [])
                          if str(h.get("keyword", "")).lower().strip() == chave[1] and not h.get("refreshed_post")]
                    if ja and not item.get("forcar"):
                        resultados.append({**item, "pulado": f"ja existe artigo para essa palavra ({ja[-1].get('url')})"})
                        print(f"[{blog.key}] pulado (ja escrito): {item['keyword']}")
                        continue
                if not blog:
                    resultados.append({**item, "erro": "blog desconhecido"})
                    continue
                try:
                    if item.get("nicho"):
                        from autopilot.keywords import niche_research
                        res = niche_research(blog, item["nicho"])
                        resultados.append({**item, "ideias": res.get("ideias", [])[:40], "termos": res.get("termos", [])})
                        continue
                    pub = item.get("publicar")
                    publicar = None if pub in (None, "") else str(pub).lower() in ("sim", "true", "1", "yes")
                    if item.get("impressum"):
                        from autopilot import legal
                        feitos_l = legal.impressum(blog, item, publicar=publicar is not False)
                        print(f"[{blog.key}] IMPRESSUM:", *feitos_l, sep="\n  - ")
                        resultados.append({"blog": item.get("blog"), "impressum": "ok", "resultado": feitos_l})
                        continue
                    if item.get("analisar"):
                        from autopilot import analise
                        a = analise.analisar(blog, item["analisar"], item.get("keyword") or "", item.get("posicao"))
                        resultados.append({**item, "pontos": len(a["pontos"]), "resumo": a["resumo"][:300]})
                        print(f"[{blog.key}] ANALISE OK -> {len(a['pontos'])} pontos")
                        continue
                    if item.get("atualizar"):
                        from autopilot.refresh import refresh_one
                        alvo = item["atualizar"]
                        rep = refresh_one(blog, post_url=None if str(alvo).lower() in ("proximo", "auto") else alvo,
                                          publicar=publicar)
                    else:
                        if not item.get("keyword") and item.get("produto"):
                            item["keyword"] = _palavra_do_produto(blog, item["produto"])
                        try:  # Planejador de Palavras-chave: anota o volume mensal da busca no resultado
                            from autopilot import planner as _pl
                            item["volume_planner"] = _pl.volume(blog, item["keyword"])
                            print(f"[{blog.key}] Planejador: '{item['keyword']}' = {item['volume_planner']} buscas/mes", flush=True)
                        except Exception:  # noqa: BLE001
                            pass
                        rep = run_one(blog, keyword=item["keyword"], product_id=item.get("produto"), publicar=publicar,
                                      layout=item.get("layout") or None)
                    resultados.append({**item, "url": rep.get("url"), "palavras": rep["words"],
                                       "nota": rep["neuron_score"]})
                    print(f"[{blog.key}] OK -> {rep.get('url')}")
                except Exception as e:  # noqa: BLE001
                    failed = True
                    from autopilot.llm import OrcamentoEsgotado
                    if isinstance(e, OrcamentoEsgotado):
                        print(f"{e}. Pedidos continuam na fila.")
                        from autopilot.storage import write_json as _wj
                        _wj(ROOT / "data" / "alerta.json", {"tipo": "orcamento", "quando": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
                                                             "mensagem": str(e)})
                        sys.exit(0)
                    if "credit balance is too low" in str(e):
                        # sem saldo na API do Claude: para tudo e deixa os pedidos na fila para quando houver credito
                        print("SEM CREDITO NA API DO CLAUDE: pedidos continuam na fila. Recarregue em console.anthropic.com > Billing.")
                        from autopilot.storage import write_json as _wj
                        _wj(ROOT / "data" / "alerta.json", {"tipo": "sem_credito", "quando": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
                                                             "mensagem": "A API do Claude ficou sem credito. Recarregue em console.anthropic.com > Billing; os pedidos esperam na fila."})
                        sys.exit(1)
                    resultados.append({**item, "erro": traceback.format_exc()[-500:]})
                    print(f"[{item.get('blog')}] ERRO:\n{traceback.format_exc()}")
            finally:
                if os.getenv("GITHUB_ACTIONS"):
                    # salva o progresso a cada pedido: o que falta fica no arquivo, o que foi feito vai para feitos/
                    resto = itens[idx:] if sys.exc_info()[0] is SystemExit else itens[idx + 1:]
                    if resto:
                        f.write_text(yaml.safe_dump({**pedido, "artigos": resto}, allow_unicode=True, sort_keys=False), encoding="utf-8")
                    (feitos / f"{f.stem}-progresso.yaml").write_text(
                        yaml.safe_dump({"resultados": resultados}, allow_unicode=True, sort_keys=False), encoding="utf-8")
                    subprocess.run("git add -A data pedidos && git -c user.name=bap -c user.email=bap@x commit -qm 'progresso' ; "
                                   "bash tools/sync_git.sh", shell=True)
        if parar:
            break
        pedido["resultados"] = resultados
        (feitos / f.name).write_text(yaml.safe_dump(pedido, allow_unicode=True, sort_keys=False), encoding="utf-8")
        f.unlink()
    sys.exit(1 if failed else 0)


def read_json_safe(p):
    try:
        import json as _j
        return _j.loads(open(p, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return {}


def main() -> None:
    ap = argparse.ArgumentParser(description="Blog Autopilot")
    ap.add_argument("acao", choices=["pins","amazon-titulos","titulos-cliques","videos","impacto","links-afiliado","pilares","resumo-semanal","youtube","amazon-links","publicar-post","apagar-post","despublicar","amazon-pautas","check", "analisar", "pautas", "escrever", "diario", "pedidos", "atualizar", "nicho", "ofertas", "catalogo", "produto-pautas", "arrumar-wp", "rascunhos", "aprovar", "seo", "indexar", "capas", "config-site", "bing", "duplicados", "confianca", "links-internos", "minutos-registrar", "minutos-ok", "idioma", "concorrencia", "links", "trocar-link", "volumes", "expandir", "backlinks", "consumo", "lead-config", "aluguel-ranking", "aluguel-estrategia", "aluguel-conectar", "aluguel-relatorio", "dominio", "aluguel-landing", "corrigir-textos", "refazer-layout", "remover-trechos", "ga4", "plugin", "home", "indexar-auto", "acoes-auto", "conteudo-auto", "gsc-diario", "plataformas", "awin", "seo-proprio", "ajustes-wp", "seo-saude", "hreflang", "logo", "configuracoes", "velocidade", "ofertas-drcash", "temas", "temas-decidir", "velocidade-auto", "adsense-nichos", "dominios-expirados", "aluguel-palavras", "aluguel-cobertura", "adsense-pronto","corrigir-site","vincular-produtos","ano-novo","dor-prazer","links-quebrados","dor-prazer","links-quebrados", "posicoes-google", "lacunas", "perguntas", "destaques", "favicon", "concorrentes-aluguel", "adulto-estrutura", "adulto-pesquisa", "adulto-serp", "mercados", "posicoes", "ativo-lote", "wp-teste", "tema", "marca", "serp", "fotos", "stats", "crm-acesso", "tendencias", "backlinks-enviar", "smartadv", "italia", "neuron-projetos", "https-teste", "funil", "mercado-funil", "catalogo-total", "video-yt", "apagar-antigos", "reforcar-indexacao", "ferramentas"])
    ap.add_argument("blog", nargs="?")
    ap.add_argument("--kw", help="palavra-chave especifica (pula a fila)")
    ap.add_argument("--n", type=int, default=30, help="quantas pautas gerar")
    ap.add_argument("--tema", help="tema amplo para pesquisa de nicho (ex.: diabetes)")
    ap.add_argument("--url", help="post especifico para atualizar")
    ap.add_argument("--arquivo", help="processa so este pedido (pedido rapido)")
    ap.add_argument("--ids", help="ids dos rascunhos a aprovar, separados por virgula")
    ap.add_argument("--teste", action="store_true", help="nao envia ao WordPress")
    args = ap.parse_args()
    os.environ["BAP_ORIGEM"] = args.acao  # o controle de gasto do DataForSEO registra de qual tarefa veio cada custo
    from autopilot import dataforseo as _dfs
    _dfs.ORIGEM = args.acao

    blogs = load_blogs()
    from autopilot.config import _segredo
    for _b in blogs.values():  # senhas de sites novos (criados pelo painel) vindas do conjunto de secrets
        _n = _b.get("wp_password_env") or ""
        if _n and not os.getenv(_n) and _segredo(_n):
            os.environ[_n] = _segredo(_n)
    if args.acao == "check":
        return cmd_check(blogs)

    if args.acao == "ofertas":
        from autopilot import digistore
        offers = digistore.sync_marketplace()
        print(f"Digistore24: {len(offers)} ofertas salvas em data/ofertas/digistore24.json")
        for o in offers[:15]:
            print(f"  {o['product_id']}  {o['name']}  lang={o['language']}  comissao={o['commission']}")
        return

    if args.acao == "refazer-layout":
        from autopilot import vitrine
        for u in (args.kw or "").split(";"):
            if u.strip():
                u0, _, pid = u.strip().partition("|")  # "url|produto_id" (produto do catalogo, ex.: otto-heizkissen)
                try:
                    print(f"[{args.blog}] LAYOUT {u0}: {vitrine.refazer_layout(blogs[args.blog], u0, pid.strip())}")
                except Exception as e:  # noqa: BLE001
                    print(f"[{args.blog}] LAYOUT {u0}: FALHOU ({type(e).__name__}: {e})")
        return

    if args.acao == "remover-trechos":
        # --kw "url do post (ou todos)||trecho 1;;trecho 2"
        from autopilot import vitrine
        alvo, _, resto = (args.kw or "").partition("||")
        tr = [t for t in resto.split(";;") if t.strip()]
        print(f"[{args.blog}] REMOVER:", *vitrine.remover_trechos(blogs[args.blog], alvo.strip() or "todos", tr), sep="\n  - ")
        return

    if args.acao == "ofertas-drcash":
        from autopilot import drcash
        d = drcash.sync()
        for g, ofs in d["paises"].items():
            boas = [o for o in ofs if not o["evitar"]]
            print(f"{g}: {len(ofs)} ofertas ({len(boas)} adequadas para site de saude)")
            for o in boas[:12]:
                print(f"   {o['id']} {o['nome']} | {o['categoria']} | {o['preco']} | aprovacao {o['aprovacao']} | {o['pagamento']} | ~${o['valor_por_pedido']}/pedido")
        return

    if args.acao == "configuracoes":
        from autopilot import configuracoes, plataformas
        r = configuracoes.run()
        for i in r["itens"]:
            print(f"{'OK ' if i['configurado'] else '-- '} {i['nome']:28} {i['grupo']:10} {i['teste'] or ''}")
        for p in r["nomes_parecidos"]:
            print(f"?? o secret {p['tem']} parece ser o {p['esperado']} com outro nome")
        print("Senhas de WordPress:", ", ".join(r["senhas_wordpress"]))
        print("Outros secrets (so os nomes):", ", ".join(r["outros"]) or "nenhum")
        for x in plataformas.run()["plataformas"]:
            print(f"plataforma {x['nome']}: {x['estado']} ({x['detalhe']})")
        return

    if args.acao == "fotos":
        # --blog <site>|todos [--kw ver]: acha fotos repetidas entre os posts e troca por fotos novas (kw=ver so lista)
        from autopilot import fotos as _fotos
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] FOTOS:", *_fotos.reparar(b, trocar=(args.kw != "ver")), sep="\n  - ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] fotos: {type(e).__name__}: {str(e)[:250]}", flush=True)
        subprocess.run(["bash", "tools/sync_git.sh"], check=False)
        return

    if args.acao == "serp":
        # --blog <site>|todos [--kw ver]: titulo/descricao da home, miniatura e icone para Google/Bing (ver = so auditar)
        from autopilot import serp as _serp
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                res = _serp.auditar(b) if (args.kw or "").strip() == "ver" else _serp.aplicar(b) + _serp.auditar(b)
                for ln in res:
                    print(f"[{key}] SERP: {ln}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] SERP erro: {str(e)[:200]}", flush=True)
        return

    if args.acao == "favicon":  # icone do site forte (vermelho/amarelo) para destacar nos resultados do Google
        from autopilot import marca as _marca
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] FAVICON:", *_marca.aplicar_favicon(b), sep="\n  - ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO favicon: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "marca":
        # --blog <site>|todos: cria a logomarca (icone + nome) e poe no topo, sem o titulo do site
        from autopilot import marca as _marca
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if key in _marca.PULAR or "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            if args.kw == "diag":
                from autopilot.wordpress import WordPress as _WP
                _w = _WP(b)
                try:
                    _t = _w.session.get(f"{b.url}/wp-json/wp/v2/template-parts", params={"context": "edit", "per_page": 100, "_fields": "id,slug,theme,content"}, timeout=60)
                    for tp in (_t.json() if _t.ok else []):
                        if tp.get("slug") in ("header", "header-large-title", "header-small"):
                            print(f"[{key}] template-part {tp['slug']} ({tp.get('theme')}): {str((tp.get('content') or {}).get('raw'))[:1200]}", flush=True)
                    _th = _w.session.get(f"{b.url}/wp-json/wp/v2/themes", params={"status": "active"}, timeout=60)
                    print(f"[{key}] tema ativo:", [x.get("stylesheet") for x in (_th.json() if _th.ok else [])], flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] diag: {e}", flush=True)
                continue
            try:
                print(f"[{key}] MARCA:", *_marca.aplicar(b), sep="\n  - ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] marca: {type(e).__name__}: {str(e)[:250]}", flush=True)
        subprocess.run(["bash", "tools/sync_git.sh"], check=False)
        return

    if args.acao == "tema":
        # --blog <site> [--kw <modelo>]: instala o tema leve + aplica um modelo de design (config/temas)
        from autopilot import tema as _tema
        if args.blog in (None, "", "todos"):
            print("modelos:", ", ".join(_tema.modelos()))
            return
        kw = args.kw if args.kw and args.kw not in ("x", "30") else None
        print(f"[{args.blog}] tema:", _tema.aplicar(blogs[args.blog], kw), flush=True)
        return

    if args.acao == "wp-teste":
        # diagnostico: tenta criar posts de teste com variantes do ultimo artigo e apaga em seguida
        import json as _j, re as _re
        from autopilot import wordpress as _w
        from autopilot.pipeline import assemble as _as
        from autopilot.storage import write_json as _wj
        b = blogs[args.blog]
        wp = _w.WordPress(b)
        arq = b.data_dir / "articles" / f"{args.kw if args.kw and args.kw != 'x' else 'aggressive-dog-training'}.json"
        art = _j.loads(arq.read_text(encoding="utf-8"))["article"]
        prod = b.products[0] if b.products else None
        cheio = _as(b, art, prod, "tdbtest", "")
        base = dict(title=art["h1"], content=cheio, slug=art["slug"], excerpt=art["excerpt"], status="draft",
                    category=None, tags=art.get("tags"), seo_title=art["seo_title"],
                    meta_description=art["meta_description"], focus_keyword="aggressive dog training")
        var = {"A tudo": base, "B sem tags": {**base, "tags": None}, "C sem seo": {**base, "seo_title": "", "meta_description": "", "focus_keyword": ""},
               "D sem excerpt": {**base, "excerpt": ""}, "E metade": {**base, "content": cheio[: len(cheio) // 2]},
               "F so 20k": {**base, "content": cheio[:20000]}, "G corpo": {**base, "content": art["html"]}}
        try:
            _m = wp.session.get(f"{wp.base}/media", params={"per_page": 3}, timeout=30).json()
            mid = _m[0]["id"] if _m else None
        except Exception:  # noqa: BLE001
            mid = None
        var = {"H publish": {**base, "status": "publish"}, "I capa": {**base, "featured_media": mid},
               "J publish+capa": {**base, "status": "publish", "featured_media": mid}}
        res = {"tamanho_total": len(cheio), "palavras": len(art["html"].split()), "tags": art.get("tags"), "slug": art["slug"],
               "excerpt_len": len(art["excerpt"]), "seo_title_len": len(art["seo_title"]), "meta_len": len(art["meta_description"])}
        for nome, kw_ in var.items():
            try:
                p = wp.create_post(**kw_)
                res[nome] = {"ok": p["id"], "capa": p.get("featured_media")}
                wp.session.delete(f"{wp.base}/posts/{p['id']}", params={"force": "true"}, timeout=60)
            except Exception as e:  # noqa: BLE001
                resp = getattr(e, "response", None)
                res[nome] = {"erro": str(e)[:120], "corpo": (resp.text[:500] if resp is not None else "")}
            print(nome, res[nome], flush=True)
        _wj(b.data_dir / "wp-teste.json", res)
        subprocess.run(["bash", "tools/sync_git.sh"], check=False)
        return

    if args.acao == "ativo-lote":
        # --blog <site ativo> [--kw 30]: liga o afiliado (ClickBank) e escreve o lote de artigos de uma vez
        from autopilot import ativo
        from autopilot.pipeline import run_one as _ro
        b = blogs[args.blog]
        try:
            sys.stdout.reconfigure(line_buffering=True)
        except Exception:  # noqa: BLE001
            pass
        import time as _time
        from autopilot.areas import area as _area
        _t0 = _time.time()
        _rj = __import__("autopilot.storage", fromlist=["read_json"]).read_json
        n = int(args.kw) if (args.kw or "").isdigit() else (100000 if (args.kw or "") in ("fila", "tudo") else 30)
        if _area(b) == "ativo":
            print(f"[{args.blog}] afiliado:", ativo.ligar(b))
            if not (b.data_dir / "marca.json").exists():   # logo e favicon automaticos: todo site afiliado sem marca recebe uma
                try:
                    from autopilot import marca as _mk
                    print(f"[{args.blog}] marca automatica:", *_mk.aplicar(b), sep="\n  - ")
                except Exception as _e:  # noqa: BLE001
                    print(f"[{args.blog}] marca automatica falhou: {str(_e)[:120]}")
            if not (b.data_dir / "legal_ok.json").exists():   # paginas legais do pais (privacidade, termos, cookies, afiliados): uma vez por site novo
                try:
                    from autopilot import adsense_pronto as _ap2
                    from autopilot.storage import write_json as _wj2
                    print(f"[{args.blog}] paginas legais:", *_ap2.criar_paginas(b), sep="\n  - ")
                    _wj2(b.data_dir / "legal_ok.json", {"ok": True})
                except Exception as _e:  # noqa: BLE001
                    print(f"[{args.blog}] paginas legais falhou: {str(_e)[:120]}")
            try:   # pesquisa por dor e prazer: 1x por semana por blog (autopilot/dor_prazer.py)
                from autopilot import dor_prazer as _dp0
                print(f"[{args.blog}] dor/prazer:", *_dp0.rodar(b), sep="\n  ")
            except Exception as _e:  # noqa: BLE001
                print(f"[{args.blog}] dor/prazer falhou: {str(_e)[:120]}")
            if len(_rj(b.data_dir / "queue.json", [])) < min(n, 5):   # fila acabou: planeja por DOR/NICHO e etapa do funil (autopilot/funil.py)
                try:
                    from autopilot import funil as _fn
                    print(f"[{args.blog}] funil:", *_fn.planejar(b), sep="\n  ")
                except Exception as _e:  # noqa: BLE001
                    print(f"[{args.blog}] funil falhou: {str(_e)[:120]}")
            if len(_rj(b.data_dir / "queue.json", [])) < min(n, 5):   # so planeja pautas novas se a fila acabou
                print(f"[{args.blog}] fila com", ativo.planejar(b, min(n, 30)), "pautas")
        from autopilot import progresso as _pg
        fila = len(_rj(b.data_dir / "queue.json", []))
        total = min(n, fila) or 1
        feitos, erros = 0, 0
        _pg.marcar(b, "lote", f"Escrevendo {total} artigos do nicho", 0, total)
        while feitos < total and erros < 6 and _time.time() - _t0 < 335 * 60:
            _prox = (__import__("autopilot.storage", fromlist=["read_json"]).read_json(b.data_dir / "queue.json", []) or [{}])[0].get("keyword", "")
            _pg.marcar(b, "lote", f"Escrevendo {total} artigos do nicho", feitos, total, _prox, erros=erros)
            subprocess.run(["bash", "tools/sync_git.sh"], check=False)
            try:
                rep = _ro(b)
                feitos += 1
                print(f"[{args.blog}] {feitos}/{total} OK -> {rep.get('url') or rep['slug']}")
            except Exception as e:  # noqa: BLE001
                if "mesma intencao de busca" in str(e):
                    # pauta repetida de um post que ja existe: descarta da fila e segue (nao e erro)
                    try:
                        _q = _rj(b.data_dir / "queue.json", [])
                        _q = [it for it in _q if it.get("keyword") != _prox]
                        __import__("autopilot.storage", fromlist=["write_json"]).write_json(b.data_dir / "queue.json", _q)
                        from autopilot.storage import log as _lg0
                        _lg0(b.data_dir, f"pauta descartada (ja existe post com a mesma intencao): {_prox}")
                    except Exception:  # noqa: BLE001
                        pass
                    total = max(feitos, min(total, feitos + len(_rj(b.data_dir / "queue.json", []))))
                    continue
                erros += 1
                _msg = f"{type(e).__name__}: {str(e)[:600]}"
                print(f"[{args.blog}] ERRO {erros}: {_msg}", flush=True)
                try:
                    from autopilot.storage import log as _lg
                    _lg(b.data_dir, f"ERRO no lote ({_prox}): {_msg}")
                    _lg(b.data_dir, traceback.format_exc()[-900:])
                except Exception:  # noqa: BLE001
                    pass
                _pg.marcar(b, "lote", f"Escrevendo {total} artigos do nicho", feitos, total, _prox,
                           estado="erro", erros=erros, erro=_msg)
                subprocess.run(["bash", "tools/sync_git.sh"], check=False)
                # nao repete o mesmo artigo: manda a pauta para o fim da fila
                try:
                    _q = __import__("autopilot.storage", fromlist=["read_json"]).read_json(b.data_dir / "queue.json", [])
                    if len(_q) > 1 and _q[0].get("keyword") == _prox:
                        _q.append(_q.pop(0))
                        __import__("autopilot.storage", fromlist=["write_json"]).write_json(b.data_dir / "queue.json", _q)
                except Exception:  # noqa: BLE001
                    pass
                if "Orcamento" in str(e) or "LimiteDataForSEO" in str(e) or erros >= 5:
                    break
        _tempo = _time.time() - _t0 >= 335 * 60
        _pg.marcar(b, "lote", f"Escrevendo {total} artigos do nicho", feitos, total, "", estado="concluido" if feitos >= total else ("rodando" if _tempo else "parou"), erros=erros)
        subprocess.run(["bash", "tools/sync_git.sh"], check=False)
        if _tempo and feitos < total and os.getenv("GH_TOKEN") and os.getenv("GITHUB_REPOSITORY"):
            # o GitHub limita cada execucao a 6 horas: continua sozinho em uma nova execucao
            subprocess.run(["gh", "api", "-X", "POST", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/diario.yml/dispatches",
                            "-f", "ref=main", "-f", "inputs[acao]=ativo-lote", "-f", f"inputs[blog]={args.blog}", "-f", "inputs[keyword]=fila"], check=False)
            print(f"[{args.blog}] continua em nova execucao", flush=True)
        return

    if args.acao == "dominios-expirados":
        # --kw "US|dog training"
        from autopilot import dominios
        pais, _, nicho = (args.kw or "US|").partition("|")
        dominios.pesquisar(pais, nicho.strip())
        return

    if args.acao == "adsense-nichos":
        # --kw "DE|nicho;nicho" (sem nichos = o Claude sugere 15 para o pais)
        from autopilot import adsense
        pais, _, lista = (args.kw or "US|").partition("|")
        if lista.strip() == "clickbank":
            adsense.com_clickbank(pais)
        elif lista.strip() == "extras":
            adsense.extras(pais)
        else:
            adsense.pesquisar(pais, [n.strip() for n in lista.split(";") if n.strip()])
        return

    if args.acao == "velocidade-auto":
        from autopilot.automacao import velocidade_auto
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or key == "brasmed_fr" or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] VELOCIDADE:", *velocidade_auto(b), sep="\n  - ")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO velocidade: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "velocidade" and (args.kw or "").startswith("set|"):
        # manual: --kw "set|cache_estatico=1,defer_js=0,sem_gravatar=1,sem_emoji=1,sem_embeds=0"
        from autopilot.wordpress import WordPress
        from autopilot.storage import read_json as _rj, write_json as _wj
        flags = {kv.split("=")[0]: kv.split("=")[1] == "1" for kv in (args.kw[4:]).split(",") if "=" in kv}
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or key == "brasmed_fr":
                continue
            try:
                wp = WordPress(b)
                r = wp.session.post(f"{b.url}/wp-json/autopilot/v1/velocidade", json=flags, timeout=60)
                ok = r.ok
                if ok:
                    h = wp.session.get(b.url + "/?z=vel", timeout=60)
                    ok = h.status_code == 200 and "</html>" in h.text.lower()
                    if not ok:
                        wp.session.post(f"{b.url}/wp-json/autopilot/v1/velocidade", json={k: False for k in flags}, timeout=60)
                        print(f"[{key}] desfeito: o site nao abriu bem com {flags}")
                        continue
                d = _rj(b.data_dir / "velocidade.json", {})
                d.setdefault("correcoes", {}).setdefault("ligadas", {}).update(flags)
                d["correcoes"]["manual"] = True
                _wj(b.data_dir / "velocidade.json", d)
                print(f"[{key}] ajustes de velocidade gravados: {flags}" if ok else f"[{key}] falhou HTTP {r.status_code}")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO {str(e)[:120]}")
        return
    if args.acao == "velocidade":
        from autopilot import saude_links
        from autopilot.wordpress import WordPress
        from autopilot.storage import write_json as _wj
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or key == "brasmed_fr":
                continue
            try:
                posts = WordPress(b, auth=False).session.get(f"{b.url}/wp-json/wp/v2/posts", params={"per_page": 2, "_fields": "link"}, timeout=60).json()
            except Exception:  # noqa: BLE001
                posts = []
            res = [saude_links.velocidade(u) for u in [b.url + "/"] + [p["link"] for p in posts if isinstance(p, dict)]]
            _wj(b.data_dir / "velocidade.json", {"atualizado": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "paginas": res})
            for v in res:
                print(f"[{key}] {v['url']}: nota {v.get('nota', v.get('erro'))} LCP {v.get('lcp')} CLS {v.get('cls')} TBT {v.get('tbt')}")
                for k2, a in (v.get("auditorias") or {}).items():
                    print(f"     - {k2}: {a['titulo']} {a.get('valor') or ''} | {'; '.join(a['itens'][:2])}")
        return

    if args.acao == "logo":
        # --kw inquilino | site | (vazio = a do inquilino se houver)
        from autopilot.aluguel import aplicar_logo
        print(f"[{args.blog}] LOGO:", *aplicar_logo(blogs[args.blog], (args.kw or "").strip()), sep="\n  - ")
        return

    if args.acao == "seo-proprio":
        from autopilot import seo_proprio
        print(f"[{args.blog}] SEO PROPRIO:", *seo_proprio.aplicar(blogs[args.blog], args.kw or "status"), sep="\n  - ")
        return

    if args.acao == "ajustes-wp":
        # kw: leitura | permalinks | pings | hello | todos (padrao). Aplica pelo plugin 1.81 e tira o item da lista "Para voce fazer no WordPress".
        from autopilot.wordpress import WordPress
        kw = (args.kw or "todos").strip().lower()
        chaves = {"leitura": "Leitura", "permalinks": "Links permanentes", "pings": "Discussao", "hello": "Hello World"}
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                wp = WordPress(b)
                feito = []
                if kw in ("leitura", "permalinks", "pings", "todos"):
                    rr = wp.session.post(f"{b.url.rstrip('/')}/wp-json/autopilot/v1/ajustes", json={"acao": kw}, timeout=90)
                    if not rr.ok:
                        print(f"[{key}] AJUSTES: precisa do plugin 1.81 ({rr.status_code})")
                        continue
                    est = rr.json().get("estado", {})
                    feito = [c for c in ("leitura", "permalinks", "pings") if est.get(c) and (kw == "todos" or kw == c)]
                    print(f"[{key}] AJUSTES: {rr.json().get('feito')} -> estado {est}")
                if kw in ("hello", "todos"):
                    nomes = ("hello world!", "hallo welt!", "bonjour tout le monde !", "¡hola, mundo!", "olá, mundo!")
                    ps = wp.session.get(f"{b.url.rstrip('/')}/wp-json/wp/v2/posts", params={"per_page": 100, "status": "any"}, timeout=60).json()
                    for p in [p for p in ps if html.unescape(p["title"].get("rendered", "")).lower() in nomes]:
                        wp.session.delete(f"{b.url.rstrip('/')}/wp-json/wp/v2/posts/{p['id']}", timeout=60)
                        print(f"[{key}] AJUSTES: post de exemplo {p['id']} -> lixeira")
                        feito.append("hello")
                arq = b.data_dir / "wp_setup.json"
                if arq.exists() and feito:
                    from autopilot.storage import read_json as _rj, write_json as _wj
                    d = _rj(arq, {})
                    d["manual"] = [m for m in d.get("manual", []) if not any(chaves[c] in m for c in set(feito))]
                    _wj(arq, d)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO ajustes-wp: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "seo-saude" and (args.kw or "") == "conteudo":
        from autopilot import auditoria_conteudo
        print("AUDITORIA DE CONTEUDO:", *auditoria_conteudo.rodar(blogs, "" if args.blog in (None, "", "todos") else args.blog), sep="\n  ")
        return

    if args.acao == "seo-saude" and (args.kw or "") == "packshots":
        from autopilot import product_media
        for _b in [x for x in blogs.values() if not args.blog or x.key == args.blog]:
            _ok = _no = 0
            for _p in _b.products:
                try:
                    _d = product_media.get_packshot(_b, _p)
                except Exception:  # noqa: BLE001
                    _d = None
                _ok += 1 if _d else 0
                _no += 0 if _d else 1
                print(f"  {_b.key}/{_p.id}: {'foto ok' if _d else 'sem foto'}", flush=True)
            print(f"PACKSHOTS {_b.key}: {_ok} com foto, {_no} sem", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "fotos-produto":
        from autopilot import fotos_produto
        for _b in [x for x in blogs.values() if not args.blog or x.key == args.blog]:
            if not os.getenv(_b.get("wp_password_env") or "", ""):
                continue
            try:
                print("FOTOS-PRODUTO:", *fotos_produto.run(_b), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"FOTOS-PRODUTO {_b.key}: falhou ({type(e).__name__}: {e})", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "awin-pets":
        from autopilot import awin
        print("AWIN-PETS:", *awin.procurar(), sep="\n  ", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "otto-individuais":
        from autopilot import otto
        print("OTTO-INDIVIDUAIS:", *otto.pautas_individuais(blogs[args.blog or "brasmed"]), sep="\n  ", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "planner-fila":
        from autopilot import planner
        for _b in [x for x in blogs.values() if not args.blog or x.key == args.blog]:
            try:
                print("PLANNER-FILA:", *planner.enfileirar(_b), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"PLANNER-FILA {_b.key}: falhou ({type(e).__name__}: {e})", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "").startswith("planner"):
        from autopilot import planner
        _sem = [s for s in (args.kw or "").partition("|")[2].split(";") if s.strip()]
        for _b in [x for x in blogs.values() if not args.blog or x.key == args.blog]:
            try:
                print("PLANNER:", *planner.pesquisar(_b, _sem), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"PLANNER {_b.key}: falhou ({type(e).__name__}: {e})", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "paises":
        from autopilot import paises
        print("PAISES:", *paises.comparar(), sep="\n  ", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "medicao":
        from autopilot import medicao
        print("MEDICAO:", *medicao.sync(blogs), sep="\n  ", flush=True)
        try:
            from autopilot import awin as _aw
            print("AWIN VENDAS:", *_aw.vendas(blogs), sep="\n  ", flush=True)
            print("MEDICAO (apos Awin):", *medicao.sync(blogs), sep="\n  ", flush=True)
        except Exception as _e:  # noqa: BLE001
            print("AWIN VENDAS falhou:", str(_e)[:120])
        return
    if args.acao == "seo-saude" and (args.kw or "") == "adcombo":
        from autopilot import adcombo
        print("ADCOMBO:", *adcombo.sync(), sep="\n  ", flush=True)
        return
    if args.acao == "seo-saude" and (args.kw or "") == "webvork":
        from autopilot import webvork
        print("WEBVORK:", *webvork.sync(), sep="\n  ", flush=True)
        return

    if args.acao == "seo-saude" and (args.kw or "").startswith("sem-cta"):
        from autopilot import artigo_reparos
        parts = (args.kw or "").split("|")
        if len(parts) > 2 and parts[1] == "desfazer":
            for key, b in blogs.items():
                if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                    continue
                print(f"[{key}] DESFAZER BOTAO:", *artigo_reparos.desfazer_botao(b, [x for x in parts[2].split(";") if x]), sep="\n  ", flush=True)
            return
        if len(parts) > 1 and parts[1] == "botao-corrigir":
            lim2 = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 25
            for key, b in blogs.items():
                if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                    continue
                try:
                    print(f"[{key}] CORRIGIR BOTAO:", *artigo_reparos.corrigir_botao(b, lim2), sep="\n  ", flush=True)
                except Exception:  # noqa: BLE001
                    print(f"[{key}] ERRO botao: {traceback.format_exc()[-400:]}")
            return
        if len(parts) > 1 and parts[1] == "rico":
            for key, b in blogs.items():
                if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                    continue
                try:
                    print(f"[{key}] RICO:", *artigo_reparos.rico(b), sep="\n  ", flush=True)
                except Exception:  # noqa: BLE001
                    print(f"[{key}] ERRO rico: {traceback.format_exc()[-400:]}")
            return
        if len(parts) > 1 and parts[1] == "botao":
            for key, b in blogs.items():
                if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                    continue
                print(f"[{key}] SEM BOTAO:", *artigo_reparos.sem_botao(b), sep="\n  ", flush=True)
            return
        corrigir = len(parts) > 1 and parts[1] == "corrigir"
        lim = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 15
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] SEM CTA:", *artigo_reparos.sem_cta(b, corrigir, lim), sep="\n  ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO sem-cta: {traceback.format_exc()[-400:]}")
        return

    if args.acao == "seo-saude" and ((args.kw or "").startswith(("cta|", "meta|")) or (args.kw or "") == "reparos"):
        from autopilot import artigo_reparos
        kw = args.kw or ""
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                if kw == "reparos":
                    res = artigo_reparos.automatico(b)
                elif kw.startswith("cta|"):
                    _, u, pid = (kw.split("|") + ["auto"])[:3]
                    res = artigo_reparos.ligar(b, u.strip(), (pid or "auto").strip())
                else:
                    res = artigo_reparos.meta(b, kw.split("|", 1)[1].strip())
                print(f"[{key}] REPAROS:", *res, sep="\n  ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO reparos: {traceback.format_exc()[-400:]}")
        return

    if args.acao == "seo-saude" and (args.kw or "") == "amazon-reviews-otimizar":
        from autopilot import amazon_reviews
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] OTIMIZAR REVIEWS:", *amazon_reviews.otimizar(b), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO otimizar reviews: {str(e)[:150]}")
        return

    if args.acao == "seo-saude" and (args.kw or "") == "amazon-reviews":
        from autopilot import amazon_reviews
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] REVIEWS AMAZON:", *(amazon_reviews.enfileirar(b) or ["nada novo"]), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO reviews amazon: {str(e)[:150]}")
        return

    if args.acao == "seo-saude" and (args.kw or "") in ("produtos", "produtos-desfazer"):
        from autopilot import produtos_em_artigos
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                f = produtos_em_artigos.desfazer if args.kw == "produtos-desfazer" else produtos_em_artigos.run
                print(*f(b), sep="\n", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO produtos em artigos: {str(e)[:150]}")
        return

    if args.acao == "seo-saude":
        from autopilot import seo_saude
        print("SEO SAUDE:", *seo_saude.rodar(blogs, args.blog or "", (args.kw or "") != "ver"), sep="\n  ")
        if (args.kw or "") != "ver":  # 404 antigos viram 301 para o artigo vivo mais parecido
            from autopilot import redirecionar_404 as _r4
            for key, b in blogs.items():
                if args.blog and key != args.blog:
                    continue
                try:
                    print(f"[{key}] 404 -> 301:", _r4.rodar(b), flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] redir404: {str(e)[:120]}")
        return

    if args.acao == "hreflang":
        from autopilot import hreflang
        print("HREFLANG:", *hreflang.aplicar(blogs, (args.kw or "") == "ver"), sep="\n  ")
        return

    if args.acao == "awin":
        from autopilot import awin
        if args.kw and ":" in args.kw:   # ex.: FR:sante,bien-etre -> programas ainda nao ingressados dessa regiao com essas palavras
            reg, pal = args.kw.split(":", 1)
            print("[awin]", *awin.procurar(regioes=tuple(x.strip().upper() for x in reg.split(",")), palavras=tuple(x.strip().lower() for x in pal.split(",") if x.strip())), sep="\n  ")
            return
        print("[awin]", awin.run(blogs))
        return

    if args.acao == "plataformas":
        from autopilot import plataformas
        for x in plataformas.run()["plataformas"]:
            print(f"{x['nome']}: {x['estado']} ({x['detalhe']}) | {x['produtos']} produtos | {x['links_quebrados']} links quebrados")
        return

    if args.acao == "gsc-diario":
        from autopilot import seo_data, bing
        from autopilot.storage import write_json as _wj
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                g = seo_data.gsc_diario(b)
                print(f"[{key}] Google dia a dia: {len(g['datas']) if g else 0} dias, {len(g['pag']) if g else 0} linhas de paginas")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] Google: {str(e)[:200]}")
            if bing.enabled():
                try:
                    bing.run(b)
                    print(f"[{key}] Bing atualizado")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] Bing: {str(e)[:200]}")
            try:
                from autopilot import novidades
                print(f"[{key}] NOVIDADES:", *(novidades.calcular(b) or ["nada novo"]), sep="\n  - ")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] novidades: {str(e)[:200]}")
        return

    if args.acao in ("indexar-auto", "acoes-auto", "conteudo-auto"):
        from autopilot import automacao
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            if args.acao == "indexar-auto":
                print(f"[{key}] INDEXACAO:", *automacao.indexar_pendentes(b, forcar_links=bool(args.blog)), sep="\n  - ")
            elif args.acao == "acoes-auto":
                qtd = int(args.kw) if (args.kw or "").isdigit() else 1
                print(f"[{key}] ACOES:", *automacao.aplicar_acoes(b, max_por_dia=max(1, min(15, qtd)), forcar=True), sep="\n  - ")
            else:
                o = (args.kw or "").strip()
                print(f"[{key}] CONTEUDO:", *automacao.encher_fila(b, palavras=o in ("", "palavras"), produtos=o in ("", "produtos")), sep="\n  - ")
        return

    if args.acao == "titulos-cliques":
        from autopilot import titulos
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            if not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] TITULOS:", *titulos.melhorar(b, refazer=(args.kw or "") == "refazer"), sep="\n  ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO titulos: {traceback.format_exc()[-400:]}")
        return

    if args.acao in ("impacto", "links-afiliado", "pilares"):
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                if args.acao == "impacto":
                    from autopilot import impacto
                    print(f"[{key}] IMPACTO:", (impacto.avaliar(b) or {}).get("resumo"), flush=True)
                elif args.acao == "links-afiliado":
                    from autopilot import links_afiliado
                    o = links_afiliado.verificar(b)
                    print(f"[{key}] LINKS AFILIADO: {o.get('ok', 0)} de {o.get('total', 0)} ok;", [(p['motivo'], p['url'][:70]) for p in o.get('problemas', [])][:6], flush=True)
                else:
                    from autopilot import pilares
                    print(f"[{key}] PILARES:", *pilares.rodar(b, 3), sep="\n  ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO {args.acao}: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "youtube":
        from autopilot import youtube
        if (args.kw or "") == "canal":
            print("YOUTUBE CANAL:", *youtube.configurar_canal(blogs), sep="\n  ")
            return
        print("YOUTUBE:", *youtube.rodar(blogs, int(args.kw) if (args.kw or "").isdigit() else 5), sep="\n  ")
        return

    if args.acao == "resumo-semanal":
        from autopilot import resumo_semanal
        _m = ROOT / "data" / "resumo_semanal.json"
        if (args.kw or "") == "agora" and _m.exists():
            _m.unlink()
        print("RESUMO:", resumo_semanal.enviar(blogs))
        return

    if args.acao == "videos":
        from autopilot import videos
        import time as _tv
        _ate = _tv.time() + 315 * 60  # o job do GitHub acaba em 355 min: para antes e deixa continuar na proxima
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] VIDEOS:", *videos.rodar(b, args.kw or "", ate=_ate), sep="\n  ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO videos: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "amazon-titulos":
        from autopilot import amazon_links
        print(f"[{args.blog}] AMAZON-TITULOS:\n  " + amazon_links.titulos(blogs[args.blog]), flush=True)
        return

    if args.acao == "amazon-links":
        from autopilot import amazon_links
        if (args.kw or "").strip() == "fotos":
            print(f"[{args.blog}] AMAZON-FOTOS: {amazon_links.fotos(blogs[args.blog])}", flush=True)
            return
        print(f"[{args.blog}] AMAZON-LINKS:\n  " + amazon_links.auditar(blogs[args.blog], corrigir=(args.kw or "").strip() != "ver"), flush=True)
        return

    if args.acao == "publicar-post":
        # --kw ID do rascunho: publica
        from autopilot import wordpress as _w
        b = blogs[args.blog]; wp = _w.WordPress(b)
        u = wp.session.post(f"{b.url}/wp-json/wp/v2/posts/{int((args.kw or '0').strip())}", json={"status": "publish"}, timeout=60)
        print(f"[{args.blog}] PUBLICAR: post {args.kw} -> HTTP {u.status_code} {u.json().get('link', '')}")
        return

    if args.acao == "apagar-antigos":
        # --kw AAAA-MM-DD: manda para a lixeira (recuperavel 30 dias) os posts publicados ANTES da data e poe os assuntos deles no inicio da fila
        from autopilot import wordpress as _w
        from autopilot.storage import read_json as _rj, write_json as _wj
        import html as _h
        b = blogs[args.blog]; wp = _w.WordPress(b); corte = (args.kw or "").strip()
        ids, pg = [], 1
        while True:
            r = wp.session.get(f"{b.url}/wp-json/wp/v2/posts", params={"per_page": 50, "page": pg, "status": "publish", "before": corte + "T00:00:00", "_fields": "id,title,slug"}, timeout=60)
            if not r.ok or not r.json():
                break
            ids += r.json(); pg += 1
        from pathlib import Path as _P; fila_p = _P("data") / args.blog / "reescrever.json"
        fila = _rj(fila_p, [])
        novos = []
        for x in ids:
            t = _h.unescape(x["title"]["rendered"])
            u = wp.session.delete(f"{b.url}/wp-json/wp/v2/posts/{x['id']}", timeout=60)
            print(f"[{args.blog}] ANTIGO -> lixeira: {x['id']} {x['slug']} HTTP {u.status_code} | {t}")
            if u.ok:
                novos.append({"keyword": t, "secondary": [], "intent": "informational", "article_type": "guia", "origem": "reescrita"})
        _wj(fila_p, novos + fila)
        print(f"[{args.blog}] {len(novos)} posts antigos na lixeira; {len(novos)} assuntos guardados em reescrever.json (entram na fila quando o lote termina)")
        return

    if args.acao == "apagar-post":
        # --kw slug: manda o post para a lixeira do WordPress (recuperavel por 30 dias)
        from autopilot import wordpress as _w
        b = blogs[args.blog]; wp = _w.WordPress(b); slug = (args.kw or "").strip().strip("/").split("/")[-1]
        r = wp.session.get(f"{b.url}/wp-json/wp/v2/posts", params={"slug": slug, "status": "any"}, timeout=60).json()
        if not r:
            print(f"[{args.blog}] APAGAR: nenhum post com o endereco '{slug}'"); return
        u = wp.session.delete(f"{b.url}/wp-json/wp/v2/posts/{r[0]['id']}", timeout=60)
        print(f"[{args.blog}] APAGAR: post {r[0]['id']} ({slug}) -> lixeira, HTTP {u.status_code}")
        return

    if args.acao == "despublicar":
        # --kw slug-do-post: volta o post para rascunho (reversivel) e tira da lista de publicados
        from autopilot import wordpress as _w
        from autopilot.storage import read_json as _rj, write_json as _wj
        b = blogs[args.blog]; wp = _w.WordPress(b); slug = (args.kw or "").strip().strip("/").split("/")[-1]
        r = wp.session.get(f"{b.url}/wp-json/wp/v2/posts", params={"slug": slug, "status": "publish"}, timeout=60).json()
        if not r:
            print(f"[{args.blog}] DESPUBLICAR: nenhum post publicado com o endereco '{slug}'"); return
        u = wp.session.post(f"{b.url}/wp-json/wp/v2/posts/{r[0]['id']}", json={"status": "draft"}, timeout=60)
        h = _rj(b.data_dir / "history.json", [])
        if isinstance(h, list):
            _wj(b.data_dir / "history.json", [x for x in h if slug not in str(x.get("url", ""))])
        print(f"[{args.blog}] DESPUBLICAR: post {r[0]['id']} ({slug}) -> rascunho, HTTP {u.status_code}")
        return

    if args.acao == "amazon-pautas":
        from autopilot import amazon_pautas
        kw = (args.kw or "").strip()
        geral = kw.startswith("geral")
        unico = kw.startswith("produto")
        n = int("".join(c for c in kw if c.isdigit()) or 30)
        print(f"[{args.blog}] AMAZON:", amazon_pautas.pesquisar(blogs[args.blog], n, geral, unico), flush=True)
        return

    if args.acao == "home":
        # --kw modelo da home (portal | vitrine | landing); vazio = o padrao da area do site
        from autopilot import homes
        print(f"[{args.blog}] HOME:", homes.criar_home(blogs[args.blog], (args.kw or "").strip()))
        return

    if args.acao == "plugin":
        # so atualiza o plugin dos sites (rapido, fora da fila)
        from autopilot import plugin_update
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            print(f"[{key}]", plugin_update.atualizar(b))
        return

    if args.acao in ("stats", "crm-acesso"):
        from autopilot import stats_sync
        from autopilot.storage import read_json
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if not (read_json(b.data_dir / "preferencias.json", {}).get("lead") or {}).get("ativo"):
                continue
            try:
                res = stats_sync.definir_acesso(b, args.kw or "") if args.acao == "crm-acesso" else stats_sync.sincronizar(b)
                if args.acao == "stats":
                    try:
                        from autopilot import ga4 as _g4
                        if _g4.dados(b).get("property_id"):
                            _g4.resumo(b)
                    except Exception as e:  # noqa: BLE001
                        print(f"[{key}] ga4 resumo: {str(e)[:200]}")
                print(f"[{key}] {args.acao.upper()}:", *res, sep="\n  - ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] {args.acao.upper()} erro: {str(e)[:200]}", flush=True)
        return

    if args.acao == "ga4":
        # --kw "G-XXXX|123456789" (id de medicao | id da propriedade) ou vazio para criar sozinho pela conta de servico
        from autopilot import ga4
        print(f"[{args.blog}] GA4:", *ga4.configurar(blogs[args.blog], args.kw or ""), sep="\n  - ")
        try:
            rs = ga4.resumo(blogs[args.blog])
            print(f"[{args.blog}] GA4 resumo:", {k: rs.get(k) for k in ("d7", "tempo_real", "erro")})
        except Exception as e:  # noqa: BLE001
            print(f"[{args.blog}] GA4 resumo: {str(e)[:200]}")
        return

    if args.acao == "corrigir-textos":
        # conserta textos fixos em posts ja publicados (rotulos em ingles, FAQ repetido, link para post de exemplo)
        import re as _re
        from autopilot.pipeline import T as _T, tira_faq_repetido
        from autopilot.wordpress import WordPress
        b = blogs[args.blog]
        lang = b.language_code
        wp = WordPress(b)
        n = 0
        for p in wp.all_posts():
            raw = wp.get_post(p["id"])["content"]["raw"]
            novo = raw
            if lang != "en":
                for chave in ("faq", "sources"):
                    novo = novo.replace(">" + _T[chave]["en"], ">" + _T[chave].get(lang, _T[chave]["en"]))
                novo = novo.replace(_T["updated"]["en"] + " ", _T["updated"].get(lang, "") + " ")
                from autopilot.design import LBL as _LBL
                novo = novo.replace("📑 Contents<", "📑 " + _LBL["toc"].get(lang, "Contents") + "<")
                novo = novo.replace(" · Photo: ", " · " + _T["photo"].get(lang, "Photo") + ": ")
            novo = _re.sub(r"Precisa resolver ([^<?]+?) agora\?", r"Precisa de \1 agora?", novo)
            novo = _re.sub(r'<a\s[^>]*href=["\'][^"\']*(?:hello-world|ola-mundo|[?&]p=1)["\'/][^>]*>(.*?)</a>', r"\1", novo, flags=_re.S)
            for _tag in ("p", "li"):  # bloco "leia tambem" que apontava para o post de exemplo
                novo = _re.sub(r"<%s[^>]*>(?:(?!</%s>).)*?(?:Hello world!|Olá, mundo!)(?:(?!</%s>).)*</%s>" % (_tag, _tag, _tag, _tag), "", novo, flags=_re.S)
            novo = novo.replace("Hello world!", "").replace("Olá, mundo!", "")
            from autopilot.pipeline import FAQ_H2 as _FQ, _faq_html
            from autopilot.design import _slug as _sl
            if len(_FQ.findall(novo)) > 1:  # conta so titulos de secao (o link do sumario nao conta)
                novo = tira_faq_repetido(novo)
            if not _FQ.search(novo):  # FAQ sumiu (correcao antiga): volta a partir do artigo salvo
                from autopilot.storage import read_json as _rjf
                _slug_p = p["link"].rstrip("/").split("/")[-1]
                _faq = ((_rjf(b.data_dir / "articles" / f"{_slug_p}.json", {}) or {}).get("article") or {}).get("faq") or []
                if _faq:
                    _bloco = _faq_html(_faq, lang)
                    _conc = _re.search(r'<h2[^>]*>\s*(?:Conclus|Fazit|Conclusion|Fontes|Quellen|Sources|Fuentes)', novo)
                    novo = novo[:_conc.start()] + _bloco + novo[_conc.start():] if _conc else novo + _bloco
            _mf = _FQ.search(novo)  # titulo do FAQ sem ancora: o link do sumario nao funcionava
            if _mf and "id=" not in _mf.group(0):
                _tx = _re.sub(r"<[^>]+>", "", _mf.group(0))
                novo = novo[:_mf.start()] + _mf.group(0).replace("<h2", f'<h2 id="{_sl(_tx)}"', 1) + novo[_mf.end():]
            # sumario: ancoras antigas cortadas no meio da palavra -> refaz pelo titulo da secao
            for _m in list(_re.finditer(r'<h2 id="([a-z0-9-]{60})"([^>]*)>(.*?)</h2>', novo, flags=_re.S)):
                _velho, _novo_id = _m.group(1), _sl(_m.group(3))
                if _novo_id != _velho and f'id="{_novo_id}"' not in novo:
                    novo = novo.replace(f'id="{_velho}"', f'id="{_novo_id}"').replace(f'href="#{_velho}"', f'href="#{_novo_id}"')
            if novo != raw:
                wp.update_post(p["id"], {"content": novo})
                n += 1
                print(f"[{args.blog}] corrigido: {p['link']}")
        try:
            wp.session.post(f"{b.url}/wp-json/autopilot/v1/purge", timeout=60)
        except Exception:  # noqa: BLE001
            pass
        print(f"[{args.blog}] {n} posts corrigidos")
        return

    if args.acao == "aluguel-landing":
        from autopilot import aluguel
        for key, b in blogs.items():
            if key != (args.blog or args.kw):
                continue
            o = aluguel.criar_landing(b)
            print(f"[{key}] LANDING: {o['url']} | pagina inicial: {'sim' if o['pagina_inicial'] else 'nao (ajuste em Configuracoes > Leitura)'}")
            for f in aluguel.preparar_site(b):
                print(f"[{key}] SITE: {f}")
        return

    if args.acao == "dominio":
        from autopilot import aluguel
        import json as _js
        for d in (args.kw or "").replace(",", ";").split(";"):
            if d.strip():
                print("DOMINIO", _js.dumps(aluguel.verificar_dominio(d), ensure_ascii=False))
        return

    if args.acao == "concorrentes-aluguel":  # --kw "desentupidora de pia;desentupidora de vaso" (usa a cidade do site)
        from autopilot import modelos_aluguel
        from autopilot.pipeline import preferencias as _pf
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or (not args.blog and _pf(b).get("tipo_site") != "aluguel"):
                continue
            lead = _pf(b).get("lead") or {}
            cidade = f"{lead.get('cidade', '')}, {lead.get('uf', '')}"
            for kw in [k.strip() for k in (args.kw or lead.get("servico") or "").split(";") if k.strip()]:
                try:
                    a = modelos_aluguel.analisar(b, kw, cidade)
                    print(f"[{key}] {kw}: minha posicao {a['minha_posicao'] or 'fora do top 10'} | "
                          f"{len(a['concorrentes'])} concorrentes lidos | termos: {', '.join(a['termos'][:8])}")
                    for m in modelos_aluguel.evolucao(b, kw).get("mudancas", [])[:10]:
                        print(f"   mudanca: {m}")
                except Exception:  # noqa: BLE001
                    print(f"[{key}] ERRO concorrentes {kw}: {traceback.format_exc()[-400:]}")
        return

    if args.acao == "ferramentas":  # calculadoras gratuitas (ima de links naturais): kw = so uma ferramenta (cal, bmi, dogage, dogfood, sleep)
        from autopilot import ferramentas
        for key, b in blogs.items():
            if args.blog and args.blog != "todos" and key != args.blog:
                continue
            try:
                print(f"[{key}]", *ferramentas.publicar(b, args.kw or ""), sep="\n  - ")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO ferramentas: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "destaques":  # o que cada artigo tem de destaque no Google (logo, imagem, FAQ, video, estrelas)
        from autopilot import destaques
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                print(f"[{key}]", destaques.rodar(b))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO destaques: {traceback.format_exc()[-300:]}")
        return

    if args.acao in ("lacunas", "perguntas"):  # buscas sem pagina (viram pautas) e perguntas longas (viram H2 + resposta)
        from autopilot import lacunas
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            try:
                ap_ = "plano" not in (args.kw or "")
                print(f"[{key}]", (lacunas.pautas_volume(b, aplicar=ap_) if args.acao == "lacunas" and "volumes" in (args.kw or "") else lacunas.lacunas(b, aplicar=ap_) if args.acao == "lacunas" else lacunas.desfazer(b) if "desfazer" in (args.kw or "") else lacunas.perguntas(b, aplicar=ap_, forcar="reforcar" in (args.kw or ""))))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO {args.acao}: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "posicoes-google":  # posicao real por palavra, direto do Search Console (gratis)
        from autopilot import posicoes_gsc
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                print(f"[{key}]", posicoes_gsc.rodar(b))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO posicoes-google: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "posicoes":  # posicao de cada artigo no Google (DataForSEO)
        from autopilot import posicoes
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                print(f"[{key}]", *posicoes.rodar(b, max_por_dia=int(args.n) if args.n != 30 else 60))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO posicoes: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "video-yt":
        from autopilot import video_youtube as _vy
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] VIDEO-YT:", *_vy.rodar(b, int(args.kw) if (args.kw or "").isdigit() else 30), sep="\n  ", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] video-yt: {type(e).__name__}: {str(e)[:200]}", flush=True)
        subprocess.run(["bash", "tools/sync_git.sh"], check=False)
        return

    if args.acao == "catalogo-total":
        from autopilot import catalogo_total as _ct
        print(*_ct.rodar(blogs, args.blog or ""), sep="\n", flush=True)
        return

    if args.acao == "mercado-funil":
        from autopilot import mercado_funil as _mf
        print(*_mf.rodar([x for x in (args.kw or "").split(",") if x] or None), sep="\n", flush=True)
        return

    if args.acao == "funil":
        from autopilot import funil as _funil
        from autopilot.areas import area as _ar
        alvo = [blogs[args.blog]] if args.blog else [b for b in blogs.values() if _ar(b) == "ativo"]
        for b in alvo:
            print(f"[{b.key}]", *_funil.planejar(b), sep="\n  ", flush=True)
        return

    if args.acao == "https-teste" and (args.kw or "").startswith(("limpar", "religar")):  # tira dos artigos os botoes de ofertas AdCombo fora do ar ("limpar-plano" so conta)
        from autopilot import ofertas_mortas
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            try:
                print(f"[{key}] LIMPAR:", ofertas_mortas.religar(b) if "religar" in args.kw else ofertas_mortas.rodar(b, aplicar="plano" not in args.kw))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO limpar: {traceback.format_exc()[-300:]}")
        return

    if args.acao == "https-teste" and (args.kw or "") == "gsc":  # diagnostico do Search Console: sitemaps com erro + inspecao de uma amostra de URLs
        from autopilot import seo_data as _sd
        from autopilot.wordpress import WordPress as _WP
        import collections as _co
        import sys as _sys; _sys.stdout.reconfigure(line_buffering=True)
        _svc = _sd._gsc()
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            try:
                prop = b.gsc_property
                print(f"[{key}] propriedade: {prop}")
                for sm in (_svc.sitemaps().list(siteUrl=prop).execute().get("sitemap") or []):
                    print(f"[{key}] sitemap {sm.get('path')} erros={sm.get('errors')} avisos={sm.get('warnings')} pendente={sm.get('isPending')} enviado={sm.get('lastSubmitted','')[:10]} lido={sm.get('lastDownloaded','')[:10]}")
                    for c in sm.get("contents") or []:
                        print(f"[{key}]   {c.get('type')}: enviados={c.get('submitted')} indexados={c.get('indexed')}")
                posts = _WP(b).all_posts()
                urls = [b.url.rstrip("/") + "/"] + [p["link"] for p in posts[:12]]
                cont = _co.Counter(); ex = {}
                for u in urls:
                    try:
                        r_ = _svc.urlInspection().index().inspect(body={"inspectionUrl": u, "siteUrl": prop}).execute()["inspectionResult"]
                        st = r_.get("indexStatusResult", {})
                        k = f"{st.get('verdict')} | {st.get('coverageState')}"
                        extra = [x for x in (st.get("robotsTxtState"), st.get("indexingState"), st.get("pageFetchState")) if x and not x.endswith("ALLOWED") and x not in ("PASS", "SUCCESSFUL", "INDEXING_ALLOWED")]
                        if extra: k += " | " + ",".join(extra)
                        for nm in ("mobileUsabilityResult", "richResultsResult"):
                            v = r_.get(nm, {})
                            if v.get("verdict") not in (None, "PASS", "VERDICT_UNSPECIFIED"):
                                k += f" | {nm[:6]}:{v.get('verdict')}" + "".join(" " + (i.get("issueType") or i.get("rating", "")) for i in (v.get("issues") or [])[:2])
                        cont[k] += 1; ex.setdefault(k, u)
                    except Exception as e:  # noqa: BLE001
                        cont["ERRO API: " + str(e)[:90]] += 1
                for k, n in cont.most_common():
                    print(f"[{key}] {n}x {k}  ex: {ex.get(k, '')}")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro: {str(e)[:200]}")
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") in ("redir404", "redir404-plano"):  # 404 antigos viram 301 para o artigo mais parecido
        from autopilot import redirecionar_404 as _r4
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            try:
                print(f"[{key}] 404:", _r4.rodar(b, aplicar=args.kw == "redir404"), flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro redir404: {str(e)[:200]}")
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "").startswith("adsense-ligar:"):  # liga o codigo do AdSense (id publico pub-...) no blog escolhido
        from autopilot.wordpress import WordPress as _WP3
        _pub = (args.kw or "").split(":", 1)[1].strip()
        for key, b in blogs.items():
            if key == "desentupebh" or (args.blog not in (None, "", "todos") and key != args.blog):
                continue
            try:
                rr = _WP3(b).session.post(f"{b.url.rstrip('/')}/wp-json/autopilot/v1/config", json={"adsense_pub": _pub}, timeout=60)
                print(f"[{key}] adsense-ligar: {rr.status_code}", flush=True)
                import requests as _rq3
                for _u in (b.url.rstrip("/") + "/?x=" + _pub[-4:], b.url.rstrip("/") + "/ads.txt"):
                    _t = _rq3.get(_u, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
                    print(f"[{key}] {_u} -> {_t.status_code} adsbygoogle={'adsbygoogle.js' in _t.text} pub={_pub in _t.text}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro adsense-ligar: {str(e)[:150]}")
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "").startswith("rascunho-claims:"):  # mostra as frases de promessa proibida de um rascunho
        from autopilot.wordpress import WordPress as _WP4
        from autopilot import compliance as _cp
        _pid = (args.kw or "").split(":", 1)[1].strip()
        for key, b in blogs.items():
            if key != args.blog:
                continue
            _wp = _WP4(b)
            _p = _wp.session.get(f"{b.url.rstrip('/')}/wp-json/wp/v2/posts/{_pid}", params={"context": "edit"}, timeout=60).json()
            _html = (_p.get("content") or {}).get("raw") or (_p.get("content") or {}).get("rendered", "")
            for _h in _cp.banned_claims(_html, getattr(b, "language", None) or "en"):
                print(f"[{key}] CLAIM: {_h}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "").startswith("rascunho-publicar:"):  # troca a expressao sinalizada, reconfere e publica o rascunho
        from autopilot.wordpress import WordPress as _WP5
        from autopilot import compliance as _cp2
        _pid = (args.kw or "").split(":", 1)[1].strip()
        for key, b in blogs.items():
            if key != args.blog:
                continue
            _wp = _WP5(b)
            _u = f"{b.url.rstrip('/')}/wp-json/wp/v2/posts/{_pid}"
            _p = _wp.session.get(_u, params={"context": "edit"}, timeout=60).json()
            _html = (_p.get("content") or {}).get("raw") or ""
            _html = re.sub(r"breakthrough cures?", "dramatic new treatment claims", _html, flags=re.I)
            _left = _cp2.banned_claims(_html, getattr(b, "language", None) or "en")
            print(f"[{key}] restantes: {len(_left)}", flush=True)
            if not _left:
                _r = _wp.session.post(_u, json={"content": _html, "status": "publish"}, timeout=90)
                print(f"[{key}] publicado: {_r.status_code} {_r.json().get('link', '')}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "").startswith("trocar-slug:"):  # trocar-slug:<id_novo>:<slug_antigo> -> manda o antigo para a lixeira e o novo assume o endereco
        from autopilot.wordpress import WordPress as _WP6
        _, _pid, _slug = (args.kw or "").split(":", 2)
        for key, b in blogs.items():
            if key != args.blog:
                continue
            _wp = _WP6(b)
            _base = f"{b.url.rstrip('/')}/wp-json/wp/v2/posts"
            _old = _wp.session.get(_base, params={"slug": _slug, "status": "publish", "_fields": "id,slug"}, timeout=60).json()
            for _o in _old:
                if str(_o["id"]) != _pid:
                    print(f"[{key}] lixeira {_o['id']}: {_wp.session.delete(f'{_base}/{_o['id']}', timeout=60).status_code}", flush=True)
            _r = _wp.session.post(f"{_base}/{_pid}", json={"slug": _slug}, timeout=60)
            print(f"[{key}] slug novo: {_r.status_code} {_r.json().get('link', '')}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") == "rascunhos-claims":  # lista rascunhos de posts e as frases de promessa proibida de cada um
        from autopilot.wordpress import WordPress as _WP7
        from autopilot import compliance as _cp3
        for key, b in blogs.items():
            if key == "desentupebh" or (args.blog not in (None, "", "todos") and key != args.blog):
                continue
            try:
                _wp = _WP7(b)
                _l = _wp.session.get(f"{b.url.rstrip('/')}/wp-json/wp/v2/posts", params={"status": "draft,pending,future,private", "per_page": 50, "context": "edit", "orderby": "date", "order": "desc"}, timeout=90).json()
                print(f"[{key}] RASCUNHOS: {len(_l) if isinstance(_l, list) else _l}", flush=True)
                for _p in (_l if isinstance(_l, list) else []):
                    _html = (_p.get("content") or {}).get("raw") or ""
                    _t = re.sub(r"<[^>]+>", "", (_p.get("title") or {}).get("raw") or "")[:70]
                    for _h in _cp3.banned_claims(_html, getattr(b, "language", None) or "en")[:3]:
                        print(f"[{key}] #{_p['id']} {_p['date'][:10]} {_t} | CLAIM: {_h[:150]}", flush=True)
                    print(f"[{key}] #{_p['id']} {_p['date'][:10]} {_t} | palavras={len(_html.split())}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro rascunhos: {str(e)[:150]}")
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") in ("idioma-checar", "sitemap-dup"):  # posts em idioma errado e sitemaps duplicados no Search Console
        from autopilot import seo_data as _sd2
        from autopilot.wordpress import WordPress as _WP8
        import sys as _sys2; _sys2.stdout.reconfigure(line_buffering=True)
        _SW = {"en": "the and of to in is for with that your you are this", "de": "der die und das ist nicht mit für von den ein eine zu auf",
               "fr": "le la les des et est pour une dans que qui pas sur avec", "es": "el la los las y es para una con que por del en",
               "pl": "i w nie na to jest się z do jak dla lub przez oraz", "pt": "o a os as e é para uma com que por do da em não"}
        _lg = {"brasmed": "de", "brasmed_fr": "fr", "brasmed_es": "es", "brasmed_pl": "pl", "brasmed_mx": "es", "mywebsite_en": "en", "thedogbehaviorexpert": "en"}
        for key, b in blogs.items():
            if key == "desentupebh" or (args.blog not in (None, "", "todos") and key != args.blog):
                continue
            try:
                if args.kw == "sitemap-dup":
                    _svc = _sd2._gsc()
                    _prop = b.gsc_property
                    _sms = [x.get("path") for x in (_svc.sitemaps().list(siteUrl=_prop).execute().get("sitemap") or [])]
                    print(f"[{key}] sitemaps: {_sms}", flush=True)
                    if len(_sms) > 1 and any("wp-sitemap" in x for x in _sms) and any("wp-sitemap" not in x for x in _sms):
                        for x in _sms:
                            if "wp-sitemap" in x:
                                try:
                                    _svc.sitemaps().delete(siteUrl=_prop, feedpath=x).execute()
                                    print(f"[{key}] removido do GSC: {x}", flush=True)
                                except Exception as e:  # noqa: BLE001
                                    print(f"[{key}] nao removi {x}: {str(e)[:120]}", flush=True)
                    continue
                _lang = _lg.get(key, "en")
                for p_ in _WP8(b).all_posts():
                    _txt = re.sub(r"<[^>]+>", " ", ((p_.get("title") or {}).get("rendered", "") + " " + (p_.get("content") or {}).get("rendered", ""))[:6000]).lower()
                    _w = re.findall(r"[a-zà-ž]+", _txt)
                    if len(_w) < 40:
                        continue
                    _sc = {l: sum(1 for x in _w if x in set(sw.split())) for l, sw in _SW.items()}
                    _best = max(_sc, key=_sc.get)
                    if _best != _lang and _sc[_best] > _sc[_lang] * 1.5:
                        print(f"[{key}] IDIOMA {_best} (esperado {_lang}) id={p_['id']} {p_['link']}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro: {str(e)[:150]}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") in ("alt-corrigir", "alt-plano"):  # poe texto alternativo nas imagens dos artigos que estao sem alt
        from autopilot.wordpress import WordPress as _WPA
        import html as _hA, sys as _sysA; _sysA.stdout.reconfigure(line_buffering=True)
        _IMG = re.compile(r"<img\b[^>]*>", re.I)
        def _alt_ok(tag):
            m = re.search(r'\balt\s*=\s*"([^"]*)"', tag, re.I) or re.search(r"\balt\s*=\s*'([^']*)'", tag, re.I)
            return bool(m and m.group(1).strip())
        def _alt_de(tag, titulo):
            t = re.search(r'\btitle\s*=\s*"([^"]+)"', tag, re.I)
            if t and t.group(1).strip():
                return t.group(1).strip()
            s = re.search(r'\bsrc\s*=\s*"[^"]*/([^/"?]+)\.(?:jpe?g|png|webp|gif)', tag, re.I)
            if s:
                nome = re.sub(r"-\d+x\d+$", "", s.group(1)); nome = re.sub(r"[-_]+", " ", nome).strip()
                if len(nome) > 6 and not re.fullmatch(r"[\d\s]+", nome):
                    return nome.capitalize()
            return titulo
        _tot = 0
        for key, b in blogs.items():
            if key == "desentupebh" or (args.blog not in (None, "", "todos") and key != args.blog):
                continue
            try:
                _wpA = _WPA(b); _n = 0; _p_n = 0
                for p_ in _wpA.all_posts():
                    _raw = (p_.get("content") or {}).get("rendered", "")
                    if not any(not _alt_ok(t) for t in _IMG.findall(_raw)):
                        continue
                    _p_n += 1
                    if args.kw == "alt-plano":
                        continue
                    _post = _wpA.get_post(p_["id"])
                    _cont = (_post.get("content") or {}).get("raw") or ""
                    _tit = _hA.unescape(re.sub(r"<[^>]+>", "", (p_.get("title") or {}).get("rendered", "")))
                    def _fix(m):
                        tag = m.group(0)
                        if _alt_ok(tag):
                            return tag
                        a = _hA.escape(_alt_de(tag, _tit), quote=True)
                        tag = re.sub(r'\salt\s*=\s*(""|\'\')', "", tag, flags=re.I)
                        return re.sub(r"<img\b", f'<img alt="{a}"', tag, count=1, flags=re.I)
                    _novo = _IMG.sub(_fix, _cont)
                    if _novo != _cont:
                        _wpA.update_post(p_["id"], {"content": _novo}); _n += 1
                print(f"[{key}] posts com imagem sem alt: {_p_n}; corrigidos: {_n}", flush=True)
                _tot += _n
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro: {str(e)[:150]}", flush=True)
        print(f"total corrigido: {_tot}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "").startswith("idioma-remover:"):  # idioma-remover:slug=URL_destino,slug=URL_destino -> lixeira + 301
        from autopilot.wordpress import WordPress as _WP9
        _pares = [x.split("=", 1) for x in (args.kw or "").split(":", 1)[1].split(",") if "=" in x]
        for key, b in blogs.items():
            if key != args.blog:
                continue
            _wp = _WP9(b)
            _base = b.url.rstrip("/")
            for _slug, _dest in _pares:
                _l = _wp.session.get(f"{_base}/wp-json/wp/v2/posts", params={"slug": _slug, "status": "publish", "_fields": "id,link"}, timeout=60).json()
                for _o in _l:
                    _red = _wp.session.post(f"{_base}/wp-json/autopilot/v1/redirects", json={"add": {_o["link"]: _dest}}, timeout=60)
                    _del = _wp.session.delete(f"{_base}/wp-json/wp/v2/posts/{_o['id']}", timeout=60)
                    print(f"[{key}] {_slug}: redirect {_red.status_code}, lixeira {_del.status_code} -> {_dest}", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") == "seo-checklist":  # checklist de SEO numa amostra de paginas ao vivo de cada site
        from autopilot import seo_checklist as _sc
        print(*_sc.rodar(blogs, "" if args.blog in (None, "", "todos") else args.blog), sep="\n", flush=True)
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") == "dedup-paginas":  # manda para a lixeira copias -2/-3 de paginas criadas hoje por engano
        from autopilot.wordpress import WordPress as _WP2
        from datetime import date as _d
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            try:
                wp = _WP2(b)
                pgs = wp.session.get(f"{b.url}/wp-json/wp/v2/pages", params={"per_page": 100, "status": "publish,draft", "_fields": "id,slug,title,date"}, timeout=60).json()
                por = {}
                for p_ in pgs:
                    por.setdefault(re.sub(r"<[^>]+>", "", p_["title"]["rendered"]).strip().lower(), []).append(p_)
                for t, l in por.items():
                    if len(l) < 2:
                        continue
                    l.sort(key=lambda x: x["id"])
                    for d_ in l[1:]:
                        if re.search(r"-\d+$", d_["slug"]) and d_["date"].startswith(str(_d.today())):
                            rr = wp.session.delete(f"{b.url}/wp-json/wp/v2/pages/{d_['id']}", timeout=60)
                            print(f"[{key}] lixeira: {d_['slug']} ({rr.status_code})", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] erro dedup: {str(e)[:150]}")
        raise SystemExit(0)
    if args.acao == "https-teste" and (args.kw or "") == "robots":  # mostra o robots.txt de cada site
        import requests as _rq2
        for key, b in blogs.items():
            try:
                _r = _rq2.get(b.url.rstrip("/") + "/robots.txt", timeout=25, headers={"User-Agent": "Mozilla/5.0"})
                print(f"ROBOTS [{key}] {_r.status_code}: " + " ¦ ".join(_r.text.strip().splitlines())[:900], flush=True)
            except Exception as _e:  # noqa: BLE001
                print(f"ROBOTS [{key}] FALHOU {str(_e)[:100]}", flush=True)
        return

    if args.acao == "https-teste" and (args.kw or "") == "landings":  # quais ofertas AdCombo estao com a pagina de destino fora do ar (dominio nao resolve)
        import socket as _sk
        from urllib.parse import urlparse as _up2
        from autopilot.storage import write_json as _wj
        from autopilot.config import DATA_DIR
        _of = read_json_safe(DATA_DIR / "ofertas" / "adcombo.json") or {}
        _cache: dict = {}
        _mortas = {}
        for _o in _of.get("ofertas", []):
            _ok = False
            for _l in _o.get("landing_urls") or []:
                _h = _up2(_l).netloc
                if _h not in _cache:
                    try:
                        _sk.gethostbyname(_h); _cache[_h] = True
                    except Exception:  # noqa: BLE001
                        _cache[_h] = False
                _ok = _ok or _cache[_h]
            if not _ok:
                _mortas[str(_o["id"])] = _o["name"]
        _wj(DATA_DIR / "ofertas" / "landings_mortas.json", {"ofertas": _mortas, "hosts_testados": len(_cache)})
        print(f"LANDINGS: {len(_mortas)} de {len(_of.get('ofertas', []))} ofertas com destino fora do ar ({len(_cache)} dominios testados)", flush=True)
        return

    if args.acao == "https-teste":
        import requests as _rq0
        _t = args.kw or ""
        if _t.startswith("http"):  # teste de uma URL: --kw "https://..."
            for _u in (_t, _t.replace("https://", "http://", 1)):
                try:
                    _r = _rq0.get(_u, timeout=25, allow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"})
                    print(f"TESTE {_u[:60]}: {_r.status_code} -> {_r.url[:140]} | historico {[x.status_code for x in _r.history]}", flush=True)
                except Exception as _e:  # noqa: BLE001
                    print(f"TESTE {_u[:60]}: FALHOU {type(_e).__name__} {str(_e)[:140]}", flush=True)
            return
        import re as _re
        import requests as _rq
        from urllib.parse import urlparse as _up
        vistos = set()
        for key, b in blogs.items():
            for pr in b.products:
                if pr.network != "adcombo" and "http://" not in (pr.hoplink or ""):
                    continue
                u = pr.hoplink
                if not u.startswith("http://"):
                    continue
                for alvo in (u.replace("http://", "https://", 1),):
                    h = _up(alvo).netloc
                    if h in vistos:
                        continue
                    vistos.add(h)
                    try:
                        r_ = _rq.get(alvo, timeout=20, allow_redirects=True)
                        print(f"HTTPS {h}: {r_.status_code} -> {r_.url[:90]}", flush=True)
                    except Exception as e_:  # noqa: BLE001
                        print(f"HTTPS {h}: FALHOU {type(e_).__name__} {str(e_)[:80]}", flush=True)
        return

    if args.acao == "neuron-projetos":
        from autopilot.neuron import Neuron
        for p in Neuron().list_projects():
            print("NEURON PROJETO:", p.get("project"), "|", p.get("name"), "|", p.get("language"), "|", p.get("engine"), flush=True)
        return

    if args.acao == "italia":
        from autopilot import italia
        print("ITALIA:", *italia.rodar(), sep="\n  ")
        return

    if args.acao == "smartadv":
        from autopilot import smartadv
        print("SMARTADV:", *smartadv.testar(), sep="\n  ")
        try:
            print(*smartadv.ofertas(), *smartadv.relatorio(), *smartadv.todas(), sep="\n  ")
        except Exception as e:  # noqa: BLE001
            print("  erro:", str(e)[:150])
        return

    if args.acao == "corrigir-site":
        # --blog <site>|todos [--kw sem-finos|renomear:Nome]: categorias certas, fora-do-nicho/finos em rascunho, rodape sem link da ferramenta
        from autopilot import corrigir_site as _cs
        NICHO = {"thedogbehaviorexpert": "comportamento e adestramento de caes (guias e reviews de produtos para pets)"}
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            kw = args.kw or ""
            if kw == "autor":
                print(f"[{key}]", _cs.autor(b))
                continue
            if kw.startswith("renomear:"):
                print(f"[{key}]", _cs.renomear(b, kw.split(":", 1)[1]))
                continue
            print(f"[{key}] rodape:", *_cs.rodape(b), sep="\n  ")
            print(f"[{key}] categorias:", *_cs.categorias_e_nicho(b, NICHO.get(key, "saude e bem-estar para adultos 40+: suplementos, aparelhos e condicoes de saude (reviews e guias)")), sep="\n  ")
            if kw != "sem-finos":
                print(f"[{key}] artigos finos:", *_cs.finos(b), sep="\n  ")
        return

    if args.acao == "vincular-produtos":
        # --blog <site>|todos [--kw limite]: artigos sem produto ganham o produto que combina do catalogo (CTAs meio e final)
        from autopilot import vincular_produtos as _vp
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            print(f"[{key}] produtos vinculados:", *_vp.rodar(b, int(args.kw) if (args.kw or "").isdigit() else 40), sep="\n  ")
        return

    if args.acao == "links-quebrados":
        from autopilot import links_quebrados as _lq
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            print(f"[{key}] links quebrados:", *_lq.rodar(b), sep="\n  ")
        return

    if args.acao == "dor-prazer":
        from autopilot import dor_prazer as _dp
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            print(f"[{key}] dor/prazer:", *_dp.rodar(b, forcar=bool(args.blog and args.blog != "todos")), sep="\n  ")
        return

    if args.acao == "ano-novo":
        # --blog <site>|todos: titulos do ano anterior viram o ano novo e pautas do ano novo entram na fila
        from autopilot import ano_novo as _an
        for key, b in blogs.items():
            if args.blog not in (None, "", "todos") and key != args.blog:
                continue
            if args.kw == "publicar-pilar":
                print(f"[{key}]", *_an.publicar_pilar(b), sep="\n  ")
                continue
            if args.kw == "remover-pilar":
                print(f"[{key}]", *_an.remover_pilar(b))
                continue
            if args.kw != "pilar":
                print(f"[{key}] ano novo:", *_an.rodar(b), sep="\n  ")
            print(f"[{key}] pilar:", *_an.pilar_ano(b), sep="\n  ")
        return

    if args.acao == "mercados":  # compara paises para novos sites de afiliado
        from autopilot import mercados
        for pais in mercados.PAISES:
            try:
                p = mercados.pesquisar(pais)
                print(f"[{pais}] buscas/mes ({p['temas_feitos']} de {p['temas_total']} temas): {p['buscas_mes']} | sites grandes no topo (medio): {p['grandes_pct_medio']}%")
                if p.get("parou"):
                    break  # limite de gasto do dia: o resto continua amanha
            except Exception:  # noqa: BLE001
                print(f"[{pais}] ERRO: {traceback.format_exc()[-300:]}")
        mercados.resumo()
        from autopilot import oportunidades
        o = oportunidades.cruzar()
        print("OPORTUNIDADES (pais: nota | ofertas):", *[f"{k}: {v['nota']} | {v['ofertas']}" for k, v in o["por_pais"].items()], sep="\n  ")
        from autopilot import pautas_demanda
        print("PAUTAS:", *pautas_demanda.gerar(blogs), sep="\n  ")
        print("TOP combinacoes pais x tema:", *[f"{x['pais']} {x['tema']}{'*' if x['sensivel'] else ''}: {x['buscas']} buscas, cpc {x['cpc']}, {x['ofertas']} ofertas {x['redes']}" for x in o["melhores"][:25]], sep="\n  ")
        return

    if args.acao == "adulto-serp":  # le o topo do Google para os temas mais buscados (dificuldade de verdade)
        from autopilot import adulto
        for site in adulto.SEMENTES:
            for pais in adulto.MERCADOS:
                try:
                    r = adulto.verificar_serp(site, pais)
                    print(f"[{site} {pais}] sites grandes no topo: {r.get('grandes_pct_top10')}%")
                except Exception:  # noqa: BLE001
                    print(f"[{site} {pais}] ERRO serp: {traceback.format_exc()[-300:]}")
        adulto.resumo()
        return

    if args.acao in ("adulto-estrutura", "adulto-pesquisa"):  # modulo de saude por afiliacao (separado): 2 sites, 4 mercados
        from autopilot import adulto
        if args.acao == "adulto-estrutura":
            print("ADULTO", adulto.estrutura()["sites"])
        else:
            for site in adulto.SEMENTES:
                for pais in adulto.MERCADOS:
                    try:
                        p = adulto.pesquisar(site, pais)
                        print(f"[{site} {pais}] buscas/mes (top 60): {p['buscas_mes_top60']} | dificuldade media: {p['dificuldade_media']} | oportunidades faceis: {p['oportunidades_facil']}")
                    except Exception:  # noqa: BLE001
                        print(f"[{site} {pais}] ERRO: {traceback.format_exc()[-300:]}")
            adulto.resumo()
        return

    if args.acao == "adsense-pronto":  # confere os requisitos do AdSense; com "criar" cria as paginas obrigatorias que faltam
        from autopilot import adsense_pronto
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                r = adsense_pronto.check(b)
                print(f"[{key}] ADSENSE: {r['publicados']} de {r['meta']} artigos | {r['pct']}% dos requisitos | pronto: {r['pronto']}")
                for i in r["itens"]:
                    print(f"[{key}]   {'OK ' if i['ok'] else 'FALTA'} {i['rotulo']}: {i['detalhe']}")
                if (args.kw or "") == "criar":
                    for m in adsense_pronto.criar_paginas(b):
                        print(f"[{key}] {m}")
                elif (args.kw or "") == "rodape":
                    print(f"[{key}] {adsense_pronto.ligar_rodape(b)}")
                    r = adsense_pronto.check(b)
                    print(f"[{key}] depois: " + "; ".join(i['rotulo'] + ' ' + ('OK' if i['ok'] else 'FALTA') for i in r['itens'] if i['id'] == 'menu'))
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO adsense-pronto: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "aluguel-cobertura":  # buscas reais da cidade x paginas do site: o que falta, o que melhorar
        from autopilot import cobertura
        from autopilot.pipeline import preferencias as _pf
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or (not args.blog and _pf(b).get("tipo_site") != "aluguel"):
                continue
            try:
                from autopilot import aluguel as _alu
                print(f"[{key}] BUSCAS DA CIDADE: {_alu.atualizar_ideias(b, forcar=(args.kw or '') in ('atualizar', 'tudo'))}")
                c = cobertura.calcular(b)
                r = c.get("resumo") or {}
                print(f"[{key}] COBERTURA: {r.get('pct_coberta')}% do volume tem pagina; {r.get('n_lacuna')} buscas ({r.get('lacuna')}/mes) sem pagina")
                if (args.kw or "") in ("", "completar", "atualizar", "tudo"):
                    for m in cobertura.completar(b):
                        print(f"[{key}] FILA: {m}")
                if (args.kw or "").startswith("enriquecer:"):
                    for m in cobertura.enriquecer(b, so_url=args.kw.split(":", 1)[1]):
                        print(f"[{key}] MELHORIA: {m}")
                elif (args.kw or "") in ("enriquecer", "tudo"):
                    for m in cobertura.enriquecer(b, max_por_dia=3, forcar=True):
                        print(f"[{key}] MELHORIA: {m}")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO cobertura: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "aluguel-palavras":  # palavras-chave e volume dos artigos ja publicados dos sites de aluguel
        from autopilot import aluguel
        from autopilot.pipeline import preferencias as _pf
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or (not args.blog and _pf(b).get("tipo_site") != "aluguel"):
                continue
            try:
                print(f"[{key}] PALAVRAS: {aluguel.palavras_existentes(b)} artigos atualizados")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO palavras: {traceback.format_exc()[-500:]}")
        return

    if args.acao == "aluguel-relatorio":
        from autopilot import relatorio_aluguel
        from autopilot.pipeline import preferencias as _pf
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or (not args.blog and _pf(b).get("tipo_site") != "aluguel"):
                continue
            if not os.getenv(b.get("wp_password_env") or "", "") and not __import__("autopilot.config", fromlist=["_segredo"])._segredo(b.get("wp_password_env") or ""):
                continue
            try:
                o = relatorio_aluguel.run(b)
                if _pf(b).get("landing_page_id") and (o.get("posts_publicados") or 0) != _pf(b).get("landing_posts"):
                    from autopilot import aluguel as _al
                    from autopilot.storage import read_json as _rj3, write_json as _wj3
                    _al.criar_landing(b)  # novos servicos publicados: a home passa a linkar para eles
                    _p = _rj3(b.data_dir / "preferencias.json", {})
                    _p["landing_posts"] = o.get("posts_publicados")
                    _wj3(b.data_dir / "preferencias.json", _p)
                print(f"[{key}] RELATORIO: {o['visitas_30d']} visitas/30d | {o['contatos_mes']['total']} contatos no mes | cliques valem US$ {o['valor_anuncios_usd']}")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO relatorio: {traceback.format_exc()[-500:]}")
        return

    if args.acao in ("aluguel-ranking", "aluguel-estrategia", "aluguel-conectar"):
        from autopilot import aluguel
        kw = args.kw or ""
        if args.acao == "aluguel-ranking" and kw.upper().startswith("DESENTUPIDORA-CAPITAIS"):
            from autopilot import eua
            res = eua.comparar_desentupidora()
            print(f"DESENT termos={res['n_termos']} falhas={res['falhas'][:3]}")
            for x in res["linhas"]:
                print(f"DESENT {x['cidade']:<22} | {x['buscas_mes']:>6} buscas/mes | cpc {x['cpc']:>6} | valor {x['valor_cliques']:>7} | anuncios {x['anuncios_0a100']}")
            return
        if args.acao == "aluguel-ranking" and kw.upper().startswith(("BR-LATAM", "LATAM")):  # capitais do Brasil e cidades da America Latina (Google Ads)
            from autopilot import eua
            res = eua.ranking_br_latam()
            for nome, d in (("BR", res["br"]), ("LATAM", res["latam"])):
                print(f"{nome} moeda={d['moeda']} falhas={len(d['falhas'])} {d['falhas'][:4]}")
                for x in d["linhas"][:25]:
                    print(f"{nome} {x['nicho']:<20} | {x['cidade']:<28} | {x['buscas_mes']:>5} buscas | cpc {x['cpc']:>6} | valor {x['valor_cliques']:>7} | anuncios {x['anuncios_0a100']}")
                for x in d["linhas"][:12]:
                    print(f"{nome}-TERMOS {x['nicho']} {x['cidade']}: {x['termos']}")
            return
        if args.acao == "aluguel-ranking" and kw.upper().startswith("EUA"):  # pesquisa nichos x cidades dos EUA (Google Ads)
            from autopilot import eua
            res = eua.ranking()
            print(f"EUA moeda={res['moeda']} cidades_com_erro={len(res['falhas'])} {res['falhas'][:3]}")
            for x in res["linhas"][:40]:
                print(f"EUA {x['nicho']:<13} | {x['cidade']:<26} | {x['buscas_mes']:>5} buscas | cpc {x['cpc']:>6} | valor {x['valor_cliques']:>6} | anuncios {x['anuncios_0a100']}")
            tot: dict[str, list] = {}
            for x in res["linhas"]:
                tot.setdefault(x["nicho"], []).append(x)
            for x in res["linhas"][:8]:
                print(f"EUA-TERMOS {x['nicho']} {x['cidade']}: {x['termos']}")
            for n, ls in tot.items():
                print(f"EUA-NICHO {n:<13} | media {round(sum(l['buscas_mes'] for l in ls) / len(ls))} buscas/cidade | cpc medio {round(sum(l['cpc'] for l in ls) / len(ls), 2)}")
            return
        if args.acao == "aluguel-ranking":  # "Belo Horizonte, MG|desentupidora;chaveiro"
            cidade, _, nichos = kw.partition("|")
            r = aluguel.ranking(cidade, nichos.split(";"))
            for n in r["nichos"]:
                print(f"NICHO {n['nicho']} | {n['buscas']} buscas | cpc ate {n['cpc_max']} | valor {n['valor_cliques_usd']} | dif {n['dificuldade']}")
            return
        if args.acao == "aluguel-estrategia":  # "desentupidora|Belo Horizonte, MG"
            nicho, _, cidade = kw.partition("|")
            r = aluguel.estrategia(nicho, cidade)
            print(f"ESTRATEGIA {nicho} em {r['cidade']}: {r['buscas_mes']} buscas/mes na cidade, cliques valem US$ {r['valor_cliques_usd']}/mes")
            print("  dominios livres:", ", ".join(d["dominio"] for d in r["dominios"] if d["livre"]))
            print("  servicos:", ", ".join(x["keyword"] for x in r["servicos"]))
            if r.get("erro_ideias"):
                print("  aviso ideias:", r["erro_ideias"])
            return
        # aluguel-conectar: liga o site novo (cadastrado pelo painel em data/sites_extra.json)
        from autopilot.storage import read_json as _rj, write_json as _wj
        from autopilot.wordpress import WordPress
        b = blogs.get(kw)
        if not b:
            sys.exit(f"Site {kw} nao encontrado em data/sites_extra.json")
        from datetime import datetime as _dt

        def _status(ok: bool, etapa: str, msg: str, **extra) -> None:  # o painel mostra isto no passo 3
            _wj(b.data_dir / "conexao.json", {"ok": ok, "etapa": etapa, "mensagem": msg, "quando": _dt.now().isoformat(timespec="seconds"), **extra})
            print(f"[{kw}] {etapa}: {msg}")
        senha_nome = b.get("wp_password_env") or ""
        if not (os.getenv(senha_nome) or ""):
            import json as _js
            try:
                nomes = sorted(k for k in (_js.loads(os.getenv("ALL_SECRETS") or "{}") or {}) if k.startswith("WP_"))
            except Exception:  # noqa: BLE001
                nomes = []
            parecidos = [n for n in nomes if kw.upper().replace("_", "") in n.replace("_", "")]
            _status(False, "senha", f"Nao encontrei o secret {senha_nome} no GitHub." +
                    (f" Achei {', '.join(parecidos)}: o nome precisa ser exatamente {senha_nome}." if parecidos else
                     " Crie em Settings > Secrets and variables > Actions > New repository secret, com a senha de aplicativo do WordPress."),
                    secrets_wp=nomes)
            return
        try:
            wp = WordPress(b)
            me = wp.session.get(f"{b.url}/wp-json/wp/v2/users/me", timeout=60)
        except Exception as e:  # noqa: BLE001
            _status(False, "site", f"Nao consegui abrir {b.url}: {str(e)[:200]}. O dominio ja aponta para a hospedagem e o WordPress esta instalado?")
            return
        if me.status_code in (401, 403):
            _status(False, "login", f"O WordPress recusou o usuario/senha ({me.status_code}). Confira o usuario '{b.get('wp_user')}' e se o secret "
                    f"{senha_nome} tem a SENHA DE APLICATIVO (Usuarios > Perfil > Senhas de aplicativo), nao a senha normal.")
            return
        if not me.ok:
            _status(False, "site", f"O site respondeu {me.status_code} em /wp-json. Confira se o WordPress esta instalado e com links permanentes ativos.")
            return
        print(f"[{kw}] acesso ao WordPress OK")
        if b.get("area") == "ativo":  # site de blog AdSense / venda: sem paginas de servico nem landing
            pref = _rj(b.data_dir / "preferencias.json", {})
            pref.update({"tipo_site": "ativo", "publicar_novos_direto": pref.get("publicar_novos_direto", True),
                         "aplicar_melhorias_direto": pref.get("aplicar_melhorias_direto", True), "aprovar_auto": pref.get("aprovar_auto", True),
                         "weekdays": pref.get("weekdays", [0, 1, 2, 3, 4, 5, 6]), "refresh_weekdays": pref.get("refresh_weekdays", []),
                         "posts_por_dia": pref.get("posts_por_dia", 1), "palavras_minimas": pref.get("palavras_minimas", 1500)})
            _wj(b.data_dir / "preferencias.json", pref)
            ping = wp.session.get(f"{b.url}/wp-json/autopilot/v1/ping", timeout=30)
            print(f"[{kw}] plugin Blog Autopilot Helper:", ping.json().get("version") if ping.ok else "NAO INSTALADO")
            try:  # e-mail da conta de servico do Search Console, para o painel mostrar
                import json as _js
                ce = _js.loads(open(os.getenv("GSC_SERVICE_ACCOUNT_JSON") or "config/gsc-service-account.json").read()).get("client_email")
                if ce:
                    _wj(aluguel.DATA_DIR / "gsc_email.json", {"email": ce})
                    print(f"[{kw}] Search Console: adicione {ce} como usuario (Completo) da propriedade {b.get('gsc_property')}")
            except Exception:  # noqa: BLE001
                pass
            if ping.ok:
                _status(True, "conectado", "Site conectado: publicacao diaria ligada (1 post por dia) e o sistema escolhe os temas dentro do nicho. "
                        "Falta so dar acesso ao Search Console para ver cliques e posicoes.", plugin=ping.json().get("version"))
            else:
                _status(True, "plugin", "Acesso ao WordPress OK e publicacao ligada, mas o plugin Blog Autopilot Helper nao esta instalado/ativo. "
                        "Envie o .zip em Plugins > Adicionar plugin > Enviar plugin, ative e clique em Conectar de novo.")
            from autopilot.storage import registrar as _reg
            _reg(b.data_dir, "site conectado", f"Site AdSense {b.url} ligado ao sistema", b.url, [f"nicho: {b.get('niche')}"])
            return
        est = _rj(aluguel.DATA_DIR / "aluguel" / str(b.get("estrategia") or ""), {}) if b.get("estrategia") else {}
        cats = []
        for c, desc in (("Serviços", "Serviços oferecidos"), ("Regiões atendidas", "Atendimento por bairro e região"), ("Dicas", "Dicas e respostas para dúvidas comuns")):
            try:
                wp.ensure_term("categories", c)
                cats.append({"name": c, "slug": "", "description": desc})
            except Exception as e:  # noqa: BLE001
                print(f"[{kw}] categoria {c}: {e}")
        _wj(b.data_dir / "wp_setup.json", {"blog": kw, "categorias": cats})
        pref = _rj(b.data_dir / "preferencias.json", {})
        pref.update({"tipo_site": "aluguel", "layout_local": pref.get("layout_local", "auto"), "publicar_novos_direto": True,
                     "aplicar_melhorias_direto": True, "aprovar_auto": True, "weekdays": pref.get("weekdays", [0, 1, 2, 3, 4, 5, 6]),
                     "refresh_weekdays": [], "posts_por_dia": pref.get("posts_por_dia", 1), "palavras_minimas": 1200})
        lead = pref.get("lead") or {}
        lead.setdefault("servico", est.get("nicho") or b.get("niche") or "")
        lead.setdefault("cidade", (est.get("cidade") or "").split(",")[0].strip())
        lead.setdefault("uf", ((est.get("cidade") or "").split(",") + [""])[1].strip())
        lead.setdefault("barra", True)
        lead.setdefault("modo_servico", True)
        lead.setdefault("empresa", est.get("nome_marca") or "")
        pref["lead"] = lead
        _wj(b.data_dir / "preferencias.json", pref)
        if est and not _rj(b.data_dir / "queue.json", []):
            fila = aluguel.pautas_do_site(est)
            _wj(b.data_dir / "queue.json", fila)
            print(f"[{kw}] {len(fila)} pautas na fila (servicos, regioes e artigos)")
        ping = wp.session.get(f"{b.url}/wp-json/autopilot/v1/ping", timeout=30)
        print(f"[{kw}] plugin Blog Autopilot Helper:", ping.json().get("version") if ping.ok else "NAO INSTALADO - envie o .zip em Plugins > Adicionar plugin")
        if ping.ok and lead.get("whatsapp"):
            r = wp.session.post(f"{b.url}/wp-json/autopilot/v1/lead-config", json=lead, timeout=60)
            print(f"[{kw}] contato aplicado:", r.ok)
        try:  # e-mail da conta de servico do Search Console, para o painel mostrar
            import json as _js
            ce = _js.loads(open(os.getenv("GSC_SERVICE_ACCOUNT_JSON") or "config/gsc-service-account.json").read()).get("client_email")
            if ce:
                _wj(aluguel.DATA_DIR / "gsc_email.json", {"email": ce})
                print(f"[{kw}] Search Console: adicione {ce} como usuario (Completo) da propriedade {b.get('gsc_property')}")
        except Exception:  # noqa: BLE001
            pass
        try:
            lp = aluguel.criar_landing(b)
            print(f"[{kw}] pagina principal (landing): {lp['url']}")
            for f in aluguel.preparar_site(b):
                print(f"[{kw}] site: {f}")
        except Exception as e:  # noqa: BLE001
            print(f"[{kw}] pagina principal: nao criada agora ({e}); use o botao no painel depois")
        if ping.ok:
            _status(True, "conectado", "Site conectado: categorias criadas, fila pronta, pagina principal criada e publicacao diaria ligada.",
                    plugin=ping.json().get("version"))
        else:
            _status(True, "plugin", "Acesso ao WordPress OK e fila pronta, mas o plugin Blog Autopilot Helper nao esta instalado/ativo. "
                    "Envie o .zip (botao 'Baixar o plugin') em Plugins > Adicionar plugin > Enviar plugin, ative e clique em Conectar de novo.")
        from autopilot.storage import registrar as _reg
        _reg(b.data_dir, "site conectado", f"Site de aluguel {b.url} ligado ao sistema", b.url,
             [f"{len(cats)} categorias", f"nicho: {lead.get('servico')} em {lead.get('cidade')}"])
        return

    if args.acao == "lead-config":
        # manda o contato de quem alugou o site (WhatsApp, telefone, e-mail) para o plugin
        from autopilot.pipeline import preferencias as _pf
        from autopilot.wordpress import WordPress
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            lead = _pf(b).get("lead")
            if not lead:
                continue
            r = WordPress(b).session.post(f"{b.url}/wp-json/autopilot/v1/lead-config", json=lead, timeout=60)
            print(f"[{key}] contato do site:", "OK" if r.ok else f"precisa do plugin 1.15 ({r.status_code})")
        return

    if args.acao == "consumo":
        from autopilot import consumo
        o = consumo.run()
        print("CONSUMO:", {k: o[k] for k in ("claude", "dataforseo", "neuronwriter") if k in o})
        return

    if args.acao in ("rascunhos", "aprovar"):
        from autopilot import aprovar
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                if args.acao == "aprovar":
                    if (args.ids or "").strip() == "todos":
                        print(f"[{key}] APROVADOS (todos):", *aprovar.aprovar_todos(b), sep="\n  - ")
                    else:
                        ids = [int(x) for x in (args.ids or "").replace(" ", "").split(",") if x.isdigit()]
                        print(f"[{key}] APROVADOS:", *aprovar.aprovar(b, ids), sep="\n  - ")
                else:
                    from autopilot.pipeline import preferencias as _pf
                    if _pf(b).get("aprovar_auto") and aprovar.listar(b):
                        print(f"[{key}] APROVACAO AUTOMATICA:", *aprovar.aprovar_todos(b), sep="\n  - ")
                    print(f"[{key}] {len(aprovar.listar(b))} rascunhos esperando aprovacao")
                    for t in aprovar.limpar_titulos(b):
                        print(f"[{key}] {t}")
                    from autopilot import plugin_update, seo_data
                    print(f"[{key}]", plugin_update.atualizar(b))
                    try:
                        n = plugin_update.nome_publico(b)
                        if n:
                            print(f"[{key}]", n)
                    except Exception as e:  # noqa: BLE001
                        print(f"[{key}] nome publico: {e}")
                    if _pf(b).get("lead") or _pf(b).get("tipo_site") == "aluguel":
                        try:
                            from autopilot.wordpress import WordPress as _WP
                            from autopilot.storage import write_json as _wj2
                            rl = _WP(b).session.get(f"{b.url}/wp-json/autopilot/v1/lead-stats", timeout=60)
                            if rl.ok:
                                _wj2(b.data_dir / "leads.json", rl.json())
                        except Exception as e:  # noqa: BLE001
                            print(f"[{key}] contatos: {e}")
                    st = seo_data.status(b)
                    print(f"[{key}] {st.get('posts_publicados', '?')} posts no ar | plugin helper {st.get('helper_versao') or 'antigo/nao encontrado'}")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO rascunhos: {e}")
        if args.acao == "rascunhos":
            try:
                from autopilot import consumo
                consumo.run()
            except Exception as e:  # noqa: BLE001
                print("consumo:", e)
        return

    if args.acao == "backlinks-enviar":  # envia os e-mails de backlink escolhidos no painel, pela caixa EXCLUSIVA do site
        from autopilot import backlinks as _bl
        for key, b in blogs.items():
            if not args.blog or key != args.blog:
                continue
            if (args.kw or "").upper().startswith("TESTE"):
                _bl.enviar(b, [], teste=(args.kw.split(":", 1)[1].strip() if ":" in args.kw else ""))
            else:
                _bl.enviar(b, [x for x in (args.kw or "").split(",") if x.strip()], limite=25)
        return

    if args.acao == "backlinks":
        from autopilot import backlinks
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            from autopilot.pipeline import preferencias as _pf
            if not args.blog and _pf(b).get("semanal_backlinks") is False:
                print(f"[{key}] busca semanal de backlinks desligada nos Ajustes")
                continue
            try:
                o = backlinks.run(b, forcar=(args.kw or "") == "novos")
                m = o.get("monitor") or {}
                print(f"[{key}] BACKLINKS: {m.get('total', m.get('erro'))} links de {len(m.get('dominios') or [])} sites (Bing)")
                print(f"[{key}] diagnostico: {o.get('diagnostico')}")
                novas = [x for x in o["oportunidades"] if x["status"] == "novo"]
                print(f"[{key}] {len(novas)} oportunidades com e-mail pronto:",
                      *[f"{x['dominio']} | {x['tipo']} | {x.get('email') or 'sem e-mail (formulario)'} | -> {x.get('artigo_titulo')}" for x in novas[:15]], sep="\n  - ")
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO backlinks: {traceback.format_exc()[-600:]}")
        return

    if args.acao in ("temas", "temas-decidir"):
        # temas vizinhos do site: sugerir (temas) ou ativar/recusar (temas-decidir, kw "ativo|Categoria;Categoria")
        from autopilot import temas as _tm
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                if args.acao == "temas":
                    fora = _tm.limpar_fila(b)
                    if fora:
                        print(f"[{key}] saíram da fila (fora do tema):", *fora, sep="\n  - ")
                    from autopilot import automacao as _au
                    p = _au._prefs(b)
                    if _au.ligada(p, "temas") and os.getenv(b.get("wp_password_env") or "", ""):
                        print(f"[{key}]", *_au.temas_auto(b, int(p.get("temas_por_semana") or 2)), sep="\n  - ")
                    else:
                        r = _tm.propor(b)
                        print(f"[{key}] núcleo: {r['nucleo']}")
                    for t in _tm.read_json(b.data_dir / "temas.json", {}).get("propostas", []):
                        print(f"  - {t['categoria']} | {t['status']}{' (automático)' if t.get('automatico') else ''} | dist {t.get('distancia')} | {t.get('buscas')} buscas")
                else:
                    status, _, cats = (args.kw or "").partition("|")
                    feitos = _tm.decidir(b, cats.split(";"), "ativo" if status == "ativo" else "recusado")
                    print(f"[{key}] {status}: {feitos}")
                    if status == "ativo" and feitos and os.getenv(b.get("wp_password_env") or "", ""):
                        import subprocess as _sp
                        _sp.run([sys.executable, __file__, "expandir", key])
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO temas: {traceback.format_exc()[-600:]}")
        return

    if args.acao == "expandir":
        # abre os nichos vizinhos de data/<blog>/nichos.json: pesquisa, categoria nova e pautas na fila
        from autopilot.keywords import expandir_nicho
        from autopilot.storage import read_json as _rj, write_json as _wj, registrar as _reg
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            arq = b.data_dir / "nichos.json"
            nichos = _rj(arq, [])
            feitos_n = []
            for nc in nichos:
                if nc.get("feito"):
                    continue
                try:
                    its = expandir_nicho(b, nc["categoria"], nc["seeds"], int(nc.get("n", 8)), nc.get("descricao", ""))
                    nc["feito"], nc["pautas"] = True, [i["keyword"] for i in its]
                    feitos_n.append(f"{nc['categoria']}: " + ", ".join(nc["pautas"]))
                    print(f"[{key}] NICHO {nc['categoria']}:", *[f"{i['keyword']} | {i.get('volume')} buscas | dif {i.get('difficulty')} | cpc {i.get('cpc')}" for i in its], sep="\n  - ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] ERRO nicho {nc['categoria']}: {e}")
                _wj(arq, nichos)
            if feitos_n:
                _reg(b.data_dir, "nichos novos", f"{len(feitos_n)} categorias novas com pautas na fila", b.url, feitos_n)
        return

    if args.acao == "volumes":
        # buscas/mes e CPC (quanto o anunciante paga por clique) de uma lista de palavras: "a; b; c"
        from autopilot import dataforseo
        texto = args.kw or ""
        pais, lang = None, None
        if texto.startswith("@"):  # "@BR:pt;palavra;palavra" = pais/idioma sem precisar de blog
            cab, _, texto = texto.partition(";")
            pais, _, lang = cab[1:].partition(":")
        if not pais:
            b = blogs[args.blog]
            pais, lang = b.country, b.language_code
        kws = [k.strip() for k in texto.split(";") if k.strip()]
        loc = dataforseo.LOCATIONS.get(pais.upper(), 2840)
        rows = dataforseo._post("keywords_data/google_ads/search_volume/live", [{
            "keywords": [dataforseo._limpa_kw(k) for k in kws][:1000], "location_code": loc, "language_code": lang}])
        try:
            kd = dataforseo.difficulty([r.get("keyword") for r in rows if r.get("keyword")], pais, lang)
        except Exception as e:  # noqa: BLE001
            print("dificuldade indisponivel:", e)
            kd = {}
        for r in sorted(rows, key=lambda r: -(r.get("search_volume") or 0)):
            print(f"VOL [{pais}] {r.get('keyword')} | {r.get('search_volume')} | cpc {r.get('cpc')} | {r.get('competition')} | dif {kd.get(r.get('keyword'))}")
        return

    if args.acao in ("concorrencia", "links", "trocar-link"):
        falhou = False
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                if args.acao == "concorrencia":
                    from autopilot import concorrencia
                    from autopilot.pipeline import preferencias as _pf
                    if not args.blog and _pf(b).get("semanal_concorrencia") is False:
                        print(f"[{key}] busca semanal de concorrentes desligada nos Ajustes")
                        continue
                    o = concorrencia.run(b)
                    print(f"[{key}] CONCORRENTES:", ", ".join(c["dominio"] for c in o["concorrentes"]) or "nenhum")
                    print(f"[{key}] {len(o['lacunas'])} palavras que eles tem e o blog nao. Top 10:",
                          *[f"{g['keyword']} | {g['volume']} buscas | dif {g['kd']} | {len(g['concorrentes'])} conc."
                            for g in o["lacunas"][:10]], sep="\n  - ")
                elif args.acao == "links":
                    from autopilot import saude_links
                    from autopilot.pipeline import preferencias as _pf
                    if not args.blog and _pf(b).get("semanal_links") is False:
                        print(f"[{key}] verificacao semanal de links desligada nos Ajustes")
                        continue
                    o = saude_links.run(b, consertar=(args.kw or "") != "so-ver" and _pf(b).get("consertar_links", True))
                    r = o["resumo"]
                    print(f"[{key}] LINKS: {r['links']} testados | {r['afiliados']} de afiliado | {r['quebrados']} com problema "
                          f"({r['afiliados_quebrados']} de afiliado) | {r['consertados']} consertados | {r['precisam_de_voce']} precisam de voce")
                    for l in [l for l in o["links"] if l["problema"] and l["problema"] != "bloqueia robos"][:20]:
                        print(f"    {l['tipo']}: {l['url']} -> {l['problema']} | {l.get('conserto') or 'precisa do link novo'}")
                    for v in o.get("velocidade") or []:
                        print(f"    velocidade celular {v['url']}: {v.get('nota', v.get('erro'))}")
                    if o.get("auditoria"):
                        print(f"    auditoria: nota media {round(sum(a['nota'] for a in o['auditoria']) / len(o['auditoria']))}")
                else:
                    from autopilot import saude_links
                    if (args.kw or "").startswith("ADD:"):
                        pid_, url_, txt_, nota_ = ((args.kw[4:].split("|") + ["", ""])[:4])
                        print(f"[{key}] ADICIONAR LINK:", *saude_links.adicionar_link(b, int(pid_), url_, txt_, nota_), sep="\n  - ")
                        continue
                    de, _, para = (args.kw or "").partition(" =>")
                    print(f"[{key}] TROCA DE LINK:", *saude_links.trocar_link(b, de, para), sep="\n  - ")
            except Exception as e:  # noqa: BLE001
                falhou = True
                print(f"[{key}] ERRO {args.acao}: {traceback.format_exc()[-800:]}")
        sys.exit(1 if falhou else 0)

    if args.acao == "idioma":
        from autopilot.wordpress import WordPress
        formatos = {"de": "j. F Y", "es": "j \\d\\e F \\d\\e Y", "fr": "j F Y", "en": "F j, Y"}
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            wp = WordPress(b)
            fmt = formatos.get(b.language_code, "F j, Y")
            r = wp.session.post(f"{wp.base}/settings", json={"date_format": fmt}, timeout=60)
            print(f"[{key}] formato de data: {fmt} ->", "OK" if r.ok else r.text[:150])
            wp.session.post(f"{b.url}/wp-json/autopilot/v1/purge", timeout=60)
        return

    if args.acao == "minutos-registrar":
        from autopilot import minutos
        print("Minutos desta execucao:", minutos.registrar(args.kw or ""), "| no mes:", minutos.usados(), "de", minutos.limite())
        return
    if args.acao == "minutos-ok":
        from autopilot import minutos
        if not minutos.pode_trabalho_pesado():
            from autopilot.storage import write_json as _wj
            _wj(ROOT / "data" / "alerta.json", {"tipo": "minutos", "mensagem":
                f"Limite de minutos do GitHub do mes atingido ({minutos.usados()} de {minutos.limite()}). "
                "Artigos e melhorias param ate o mes virar ou ate voce aumentar o limite em Ajustes."})
            print("LIMITE DE MINUTOS ATINGIDO")
            sys.exit(1)
        print("Minutos ok:", minutos.usados(), "de", minutos.limite())
        return

    if args.acao in ("confianca", "links-internos"):
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            if args.acao == "confianca":
                from autopilot import legal
                if (args.kw or "") == "google-rodape":
                    print(f"[{key}]", *legal.achar_rodape(b), sep="\n  - ")
                elif (args.kw or "") == "google-links":
                    print(f"[{key}]", legal.rodape_google(b, [("Privacy Policy", b.url.rstrip("/") + "/privacy-policy/"), ("Terms of Service", b.url.rstrip("/") + "/terms-of-service/"), ("Blog Autopilot", b.url.rstrip("/") + "/blog-autopilot/")]))
                elif (args.kw or "") == "google":   # privacidade e termos para a verificacao de marca do Google Cloud
                    print(f"[{key}]", *legal.paginas_google(b, "JM DIGITAL", "jadermourabh@gmail.com"), sep="\n  - ")
                else:
                    print(f"[{key}]", *legal.paginas_confianca(b, "JM DIGITAL", "jadermourabh@gmail.com"), sep="\n  - ")
            else:
                from autopilot import links_internos
                print(f"[{key}]", *links_internos.run(b), sep="\n  - ")
        return

    if args.acao == "duplicados":
        from autopilot import duplicados
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            if (args.kw or "").startswith("juntar:"):
                pares = [tuple(int(x) for x in p.split(">")) for p in args.kw[7:].split(",") if ">" in p]
                print(f"[{key}] JUNTADOS:", *duplicados.juntar(b, pares), sep="\n  - ")
            elif (args.kw or "") == "semantico-plano":
                for g in duplicados.plano_semantico(b):
                    print(f"[{key}] FICA: {g['titulo']} {g['manter_url']} gsc={g['gsc_manter']}")
                    for r in g["remover"]:
                        print(f"    sai: {r['titulo']} {r['url']} gsc={r['gsc']}")
            elif (args.kw or "") == "semantico":
                print(f"[{key}] JUNTADOS:", *duplicados.aplicar_semantico(b), sep="\n  - ")
            elif (args.kw or "") == "aplicar":
                print(f"[{key}] JUNTADOS:", *duplicados.aplicar(b), sep="\n  - ")
            else:
                for g in duplicados.plano(b):
                    print(f"[{key}] {g['titulo']}\n    fica: {g['manter_url']} (conteudo do post {g['conteudo_de']})")
                    for r in g["remover"]:
                        print(f"    lixeira + redireciona: {r['url']}")
        return

    if args.acao == "bing":
        from autopilot import bing
        if not bing.enabled():
            sys.exit("Secret BING_API_KEY nao encontrado no GitHub")
        print("Sites nesta chave do Bing:", ", ".join(s.get("Url", "") for s in (bing._get("GetUserSites") or [])))
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                if (args.kw or "") == "enviar":
                    from autopilot.wordpress import WordPress
                    print(f"[{key}]", bing.enviar_urls(b, [p["link"] for p in WordPress(b, auth=False).all_posts()]))
                o = bing.run(b)
                t, r = o["totais"], o.get("rastreamento", {})
                print(f"[{key}] Bing: {t['cliques']} cliques, {t['impressoes']} impressoes, {len(o['palavras'])} palavras, "
                      f"{r.get('paginas_no_indice')} paginas no indice")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] Bing ERRO: {e}")
        return

    if args.acao == "config-site":
        from autopilot.pipeline import preferencias
        from autopilot.wordpress import WordPress
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            estilo = preferencias(b).get("cta_estilo", "ambos")
            r = WordPress(b).session.post(f"{b.url}/wp-json/autopilot/v1/config", json={"cta_estilo": estilo}, timeout=60)
            print(f"[{key}] CTA fixo: {estilo} ->", "OK" if r.ok else f"precisa do plugin 1.6 ({r.status_code})")
            if r.ok:
                from autopilot.storage import registrar
                registrar(b.data_dir, "site ajustado", f"Botao fixo de compra: {estilo}", b.url, [f"Estilo do CTA fixo: {estilo}"])
        return

    if args.acao == "pins":
        from autopilot import pins
        for key, b in blogs.items():
            if (args.blog and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                print(f"[{key}] PINS:", *pins.garantir(b, int(args.kw) if (args.kw or "").isdigit() else 40), sep="\n  - ", flush=True)
            except Exception:  # noqa: BLE001
                print(f"[{key}] ERRO pins: {traceback.format_exc()[-400:]}")
        return

    if args.acao == "capas":
        from autopilot import capas
        for key, b in blogs.items():
            if (args.blog not in (None, "", "todos") and key != args.blog) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            if (args.kw or "") == "faltando":
                try:
                    print(f"[{key}] CAPAS FALTANDO:", *capas.garantir(b), sep="\n  - ", flush=True)
                except Exception:  # noqa: BLE001
                    print(f"[{key}] ERRO capas: {traceback.format_exc()[-400:]}")
                continue
            print(f"[{key}] CAPAS:", *capas.run(b, args.kw or ""), sep="\n  - ")
        return

    if args.acao in ("seo", "indexar"):
        from autopilot import seo_data
        for key, b in blogs.items():
            if (args.blog and args.blog != "todos" and key != args.blog) or "TODO" in str(b.get("wp_user")) or not os.getenv(b.get("wp_password_env") or "", ""):
                continue
            try:
                if args.acao == "indexar":
                    print(f"[{key}] INDEXACAO:", *seo_data.indexar(b), sep="\n  - ")
                else:
                    o = seo_data.run(b)
                    t = o.get("totais") or {}
                    print(f"[{key}] {o.get('posts_publicados', '?')} posts | fonte {o['fonte']} | {len(o.get('palavras') or [])} palavras "
                          f"| cliques {t.get('cliques', '-')} | {len(o.get('oportunidades', []))} oportunidades", *o["avisos"], sep="\n  ! ")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO seo: {e}")
        return

    if args.acao == "arrumar-wp":
        from autopilot import wp_setup
        for key, b in blogs.items():
            if args.blog and key != args.blog:
                continue
            try:
                rep = wp_setup.run(b)
                print(f"[{key}] FEITO:", *rep["feito"], sep="\n  - ")
                print(f"[{key}] CATEGORIAS:", ", ".join(c["name"] for c in rep["categorias"]))
                print(f"[{key}] FAZER A MAO:", *rep["manual"], sep="\n  - ")
            except Exception as e:  # noqa: BLE001
                print(f"[{key}] ERRO: {e}")
        return

    if args.acao == "catalogo":
        from autopilot.catalog import select_for_blog
        targets = [blogs[args.blog]] if args.blog else list(blogs.values())
        for b in targets:
            chosen = select_for_blog(b)
            print(f"[{b.key}] {len(chosen)} produtos")
            for c in chosen:
                m = c["metrics"]
                print(f"   {c['pid']:>7}  {c['name'][:50]:50}  conv {m['conv']}%  epc {m['epc']}  auto={m['auto']}")
        return

    if args.acao == "pedidos":
        return cmd_pedidos(blogs, args.arquivo)

    if args.acao == "tendencias":
        from autopilot import tendencias
        for key, blog in blogs.items():
            if args.blog and args.blog != key:
                continue
            try:
                print(f"[{key}] TENDENCIAS:", *tendencias.rodar(blog), sep="\n  - ")
            except Exception:  # noqa: BLE001
                print(f"[{key}] erro nas tendencias:\n{traceback.format_exc()}")
        return
    if args.acao == "diario":
        from autopilot.pipeline import run_one
        from datetime import datetime, timedelta, timezone
        today = datetime.now(timezone(timedelta(hours=-3))).weekday()  # horario de Brasilia
        failed = False
        _semana_of = None
        try:  # toda semana: testa o destino das ofertas AdCombo; as que morreram saem dos artigos e o artigo ganha uma oferta que funciona
            from autopilot import ofertas_mortas as _om
            from autopilot.config import DATA_DIR as _DD
            _sem0 = datetime.now(timezone(timedelta(hours=-3))).strftime("%G-W%V")
            _arq0 = _DD / "ofertas" / "landings_semana.json"
            if (read_json_safe(_arq0) or {}).get("semana") != _sem0:
                print("ofertas AdCombo fora do ar:", _om.verificar())
                __import__("autopilot.storage", fromlist=["write_json"]).write_json(_arq0, {"semana": _sem0})
                _semana_of = _om
        except Exception as _e:  # noqa: BLE001
            print(f"teste semanal de ofertas: {str(_e)[:120]}")
        for key, blog in blogs.items():
            if args.blog and args.blog != key:
                continue
            if "TODO" in str(blog.get("wp_user")):
                print(f"[{key}] ainda sem usuario do WordPress configurado, pulando")
                continue
            from autopilot.pipeline import preferencias
            prefs = preferencias(blog)
            if _semana_of:
                try:
                    print(f"[{key}] ofertas fora do ar:", _semana_of.rodar(blog), "|", _semana_of.religar(blog))
                except Exception as _e:  # noqa: BLE001
                    print(f"[{key}] ofertas fora do ar: {str(_e)[:120]}")
            # toda semana (a partir de segunda), uma vez por site: lacunas do Search Console viram pautas e perguntas longas viram H2 + resposta
            try:
                from autopilot import lacunas as _lac
                _sem = datetime.now(timezone(timedelta(hours=-3))).strftime("%G-W%V")
                _arq2 = blog.data_dir / "lacunas_semana.json"
                if (read_json_safe(_arq2) or {}).get("semana") != _sem:
                    print(f"[{key}] lacunas:", _lac.lacunas(blog), "| perguntas:", _lac.perguntas(blog))
                    __import__("autopilot.storage", fromlist=["write_json"]).write_json(_arq2, {"semana": _sem})
            except Exception as _e:  # noqa: BLE001
                print(f"[{key}] lacunas/perguntas semanal: {str(_e)[:120]}")
            # virada de ano: a partir de novembro, uma vez por ano e por site, troca o ano nos titulos e poe pautas do ano novo na fila
            try:
                from autopilot import ano as _ano
                _m = datetime.now(timezone(timedelta(hours=-3))).month
                _arq = blog.data_dir / "ano_novo.json"
                if _m >= 11 and (read_json_safe(_arq) or {}).get("ano") != _ano.ANO:
                    from autopilot import ano_novo as _an2
                    print(f"[{key}] virada {_ano.ANO}:", *_an2.rodar(blog), *_an2.pilar_ano(blog), sep="\n  ")
                    __import__("autopilot.storage", fromlist=["write_json"]).write_json(_arq, {"ano": _ano.ANO})
            except Exception as _e:  # noqa: BLE001
                print(f"[{key}] virada de ano falhou: {str(_e)[:120]}")
            # os horarios de reserva (12:40 e 15:40 UTC) so rodam o que o das 10:40 nao conseguiu rodar hoje
            _marca_arq = ROOT / "data" / "diario_marca.json"
            _marca = read_json_safe(_marca_arq) or {}
            _hoje_br = datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")
            if os.getenv("GITHUB_EVENT_NAME") == "schedule" and not args.blog and _marca.get(key) == _hoje_br:
                print(f"[{key}] ja rodou hoje, pulando")
                continue
            if not args.blog:
                from autopilot.storage import write_json as _wjm
                _marca[key] = _hoje_br
                _wjm(_marca_arq, _marca)
            dias_novos = prefs.get("weekdays", blog.get("weekdays") or list(range(7)))
            dias_melhoria = prefs.get("refresh_weekdays", blog.get("refresh_weekdays") or [])
            if not args.blog:  # dados do Google dia a dia (gratis) para o relatorio por periodo
                try:
                    from autopilot import seo_data
                    seo_data.gsc_diario(blog)
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] gsc diario: {str(e)[:200]}")
                try:
                    from autopilot import ga4 as _ga4
                    if _ga4.dados(blog).get("property_id"):
                        _ga4.resumo(blog)
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] ga4 resumo: {str(e)[:200]}")
                try:
                    from autopilot import bing as _bg
                    if _bg.enabled():
                        _bg.run(blog)
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] bing diario: {str(e)[:200]}")
            if not args.blog:  # automacoes nos dias escolhidos no Piloto automatico
                try:
                    from autopilot import automacao
                    print(f"[{key}] PILOTO AUTOMATICO:", *(automacao.rodar_agenda(blog, today) or ["nada agendado para hoje"]), sep="\n  - ")
                except Exception:  # noqa: BLE001
                    print(f"[{key}] erro no piloto automatico:\n{traceback.format_exc()}")
                try:
                    from autopilot import novidades
                    from autopilot import posicoes as _pos
                    print(f"[{key}]", *_pos.rodar(blog))
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] posicoes: {str(e)[:200]}")
                try:
                    print(f"[{key}] NOVIDADES:", *(novidades.calcular(blog) or ["nada novo"]), sep="\n  - ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] novidades: {str(e)[:200]}")
                try:  # backlinks: confere se quem recebeu e-mail ja linka para o blog e se respondeu
                    from autopilot import backlinks as _bl2
                    _v = _bl2.verificar(blog)
                    if _v:
                        print(f"[{key}] BACKLINKS:", *_v, sep="\n  - ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] backlinks verificar: {str(e)[:200]}")
                try:  # rotina semanal (1x por semana por site): medir titulos, checar links de afiliado e criar paginas-pilar aos poucos
                    _sm = blog.data_dir / "semanal_marca.json"
                    _wk = datetime.now().strftime("%G-W%V")
                    if (read_json_safe(_sm) or {}).get("semana") != _wk and os.getenv(blog.get("wp_password_env") or "", ""):
                        from autopilot.storage import write_json as _wjs
                        _wjs(_sm, {"semana": _wk})
                        from autopilot import impacto as _imp, links_afiliado as _la, pilares as _pil
                        print(f"[{key}] IMPACTO:", (_imp.avaliar(blog) or {}).get("resumo"))
                        _o = _la.verificar(blog)
                        print(f"[{key}] LINKS AFILIADO: {_o.get('ok', 0)}/{_o.get('total', 0)} ok, {len(_o.get('problemas', []))} com problema")
                        if prefs.get("pilares_auto") is not False:
                            print(f"[{key}] PILARES:", *_pil.rodar(blog, 1), sep="\n  ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] semanal: {str(e)[:200]}")
                if key == list(blogs)[-1]:
                    try:
                        from autopilot import youtube as _yt
                        if _yt.configurado():
                            print("YOUTUBE:", *_yt.rodar(blogs, 5), sep="\n  ")
                    except Exception as e:  # noqa: BLE001
                        print(f"youtube: {str(e)[:200]}")
                if key == list(blogs)[-1]:
                    try:
                        from autopilot import resumo_semanal as _rs
                        print("RESUMO SEMANAL:", _rs.enviar(blogs))
                    except Exception as e:  # noqa: BLE001
                        print(f"resumo semanal: {str(e)[:200]}")
                try:  # todo post precisa de imagem destacada (o Pinterest e o Google usam)
                    if os.getenv(blog.get("wp_password_env") or "", ""):
                        from autopilot import capas as _cp
                        _cr = _cp.garantir(blog)
                        if _cr and "ja tem" not in _cr[0]:
                            print(f"[{key}] CAPAS FALTANDO:", *_cr, sep="\n  ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] capas faltando: {str(e)[:200]}")
                try:  # pin vertical (Pinterest) dos artigos novos
                    if os.getenv(blog.get("wp_password_env") or "", ""):
                        from autopilot import pins as _pn
                        _pr = _pn.garantir(blog, 10)
                        if _pr and "ja tem" not in _pr[0]:
                            print(f"[{key}] PINS:", *_pr, sep="\n  ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] pins: {str(e)[:200]}")
                try:  # videos: ate 3 por dia por site (posts novos primeiro); desligue com video_auto=false nos Ajustes
                    from autopilot.pipeline import preferencias as _pfv
                    if _pfv(blog).get("video_auto") is not False and os.getenv(blog.get("wp_password_env") or "", ""):
                        from autopilot import videos as _vd
                        _vr = _vd.automatico(blog, int(_pfv(blog).get("video_auto_limite") or 3))
                        if _vr:
                            print(f"[{key}] VIDEOS AUTO:", *_vr, sep="\n  ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] videos auto: {str(e)[:200]}")
                try:  # video do YouTube em cada artigo (padrao de destaque no Google): ate 10 por dia por site
                    from autopilot.pipeline import preferencias as _pfy
                    if _pfy(blog).get("video_yt_auto") is not False and os.getenv(blog.get("wp_password_env") or "", ""):
                        from autopilot import video_youtube as _vy2
                        _yr = _vy2.rodar(blog, 10)
                        if _yr:
                            print(f"[{key}] VIDEO-YT AUTO:", *_yr, sep="\n  ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] video-yt auto: {str(e)[:200]}")
                try:  # envio automatico de backlinks (desligado por padrao; limite diario baixo, caixa exclusiva do site)
                    from autopilot.pipeline import preferencias as _pf2
                    _px = _pf2(blog)
                    if _px.get("backlinks_auto") is True:
                        _lim = max(1, min(15, int(_px.get("backlinks_auto_limite") or 5)))
                        from autopilot import backlinks as _bl3
                        _o = _bl3.enviar_automatico(blog, _lim)
                        print(f"[{key}] BACKLINKS AUTO: {_o.get('ok', 0)} enviados" + (f" ({_o['motivo']})" if _o.get("motivo") else ""))
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] backlinks envio auto: {str(e)[:200]}")
                try:  # toda segunda: buscas em alta no Google Trends (DataForSEO) entram no topo da fila
                    from autopilot import tendencias as _tend
                    _r = _tend.semanal(blog, today)
                    if _r:
                        print(f"[{key}] TENDENCIAS:", *_r, sep="\n  - ")
                except Exception as e:  # noqa: BLE001
                    print(f"[{key}] tendencias: {str(e)[:200]}")
            if not args.blog and today in dias_melhoria and datetime.now().strftime("%Y-%m-%d") not in (read_json_safe(blog.data_dir / "acoes.json").get("feitas") or {}).values():
                try:
                    from autopilot.refresh import refresh_one
                    rep = refresh_one(blog)
                    print(f"[{key}] ATUALIZACAO OK -> rascunho {rep.get('wp_id')} (post {rep.get('refreshed_post')})")
                except Exception:  # noqa: BLE001
                    failed = True
                    print(f"[{key}] ERRO na atualizacao:\n{traceback.format_exc()}")
                continue
            try:  # um lote em andamento neste site ja esta escrevendo a fila: nao duplica os artigos de hoje
                _lt = (read_json_safe(blog.data_dir / "progresso.json").get("lote") or {})
                if _lt.get("estado") in ("rodando", "erro") and (datetime.now() - datetime.fromisoformat(_lt.get("atualizado", "2000-01-01T00:00:00"))).total_seconds() < 2400:
                    print(f"[{key}] lote em andamento: artigos de hoje ficam por conta dele")
                    continue
            except Exception:  # noqa: BLE001
                pass
            from autopilot import adsense_pronto as _ap
            try:  # meta de artigos (30 = minimo para pedir o AdSense): abaixo dela escreve mais por dia, todos os dias
                n_hoje, abaixo, _pub, _meta = _ap.ritmo(blog, prefs, int(prefs.get("posts_por_dia", blog.posts_per_run)))
            except Exception:  # noqa: BLE001
                n_hoje, abaixo, _pub, _meta = int(prefs.get("posts_por_dia", blog.posts_per_run)), False, 0, 0
            if abaixo:
                print(f"[{key}] META: {_pub} de {_meta} artigos no ar: escrevendo {n_hoje} hoje")
            if not args.blog and today not in dias_novos and not abaixo:
                print(f"[{key}] hoje nao e dia de artigo, pulando")
                continue
            from autopilot import progresso as _pg2
            _feitos_hoje = 0
            _pg2.marcar(blog, "diario", f"Artigos de hoje", 0, n_hoje)
            for _ in range(n_hoje):
                for tentativa in range(12):  # tema repetido (canibalizacao) ja saiu da fila: tenta o proximo
                    try:
                        rep = run_one(blog)
                        print(f"[{key}] OK -> {rep.get('url') or rep['slug']} (nota {rep['neuron_score']})")
                        _feitos_hoje += 1
                        _pg2.marcar(blog, "diario", "Artigos de hoje", _feitos_hoje, n_hoje, estado="concluido" if _feitos_hoje >= n_hoje else "rodando")
                        break
                    except Exception as e:  # noqa: BLE001
                        if "mesma intencao de busca" in str(e) and tentativa < 11:
                            print(f"[{key}] tema repetido, tentando o proximo: {str(e)[:120]}")
                            continue
                        failed = True
                        print(f"[{key}] ERRO:\n{traceback.format_exc()}")
                        if "max_tokens" in str(e):  # o tema que trava vai para o fim da fila, nao bloqueia amanha
                            fila = read_json_safe(blog.data_dir / "queue.json")
                            if isinstance(fila, list) and len(fila) > 1:
                                from autopilot.storage import write_json as _wjq
                                _wjq(blog.data_dir / "queue.json", fila[1:] + fila[:1])
                        break
        sys.exit(1 if failed else 0)

    if not args.blog or args.blog not in blogs:
        sys.exit(f"Informe o blog: {', '.join(blogs)}")
    blog = blogs[args.blog]

    if args.acao == "analisar":
        from autopilot.site_profile import build_profile
        p = build_profile(blog)
        print("\nResumo:", p["niche_summary"])
        print("\nProblemas encontrados:")
        for i in p["issues"]:
            print(" -", i)
    elif args.acao == "pautas":
        from autopilot.keywords import plan
        for it in plan(blog, n=args.n):
            print(f"{it['priority']:>2}. [{it['intent']}] {it['keyword']}  ->  {it['angle']}")
    elif args.acao == "nicho":
        from autopilot.keywords import niche_research
        res = niche_research(blog, args.tema or args.kw or "")
        for i in res.get("ideias", [])[:40]:
            if isinstance(i, dict):
                print(f"{i['volume']:>7}/mes  dif {i['difficulty']}  {i['keyword']}")
            else:
                print(i)
    elif args.acao == "produto-pautas":
        from autopilot.keywords import product_keywords
        _n = int(args.kw) if (args.kw or '').isdigit() else 8
        for p in product_keywords(blog, per_product=_n):
            print(f"{str(p['volume'] or '-'):>7}/mes  dif {str(p['difficulty'] or '-'):>4}  {p['keyword']:45}  -> {p['product_id']}")
    elif args.acao == "reforcar-indexacao":
        from autopilot import reforco_indexacao
        print(*reforco_indexacao.run(blog, quantos=int(args.kw or 2), forcar=True), sep="\n")
    elif args.acao == "atualizar":
        from autopilot.refresh import refresh_one
        import re as _re
        for u in [x for x in _re.split(r"[,\s]+", args.url or "") if x] or [None]:  # varias URLs separadas por virgula
            try:
                rep = refresh_one(blog, post_url=u, dry_run=args.teste)
                print("Pronto: rascunho de atualizacao", rep.get("wp_id"), "| palavras:", rep["words"], "|", u or "")
            except Exception as e:  # noqa: BLE001
                print(f"ERRO ao atualizar {u}: {str(e)[:150]}")
    elif args.acao == "escrever":
        from autopilot.pipeline import run_one
        rep = run_one(blog, keyword=args.kw, dry_run=args.teste)
        print("\nPronto:", rep.get("url") or f"data/{blog.key}/articles/{rep['slug']}.html")
        print("Nota NeuronWriter:", rep["neuron_score"], "| Palavras:", rep["words"])
        if rep["banned_claims_left"]:
            print("ATENCAO, revise estes trechos:", rep["banned_claims_left"])


if __name__ == "__main__":
    main()
