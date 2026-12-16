"""Gera as previas dos modelos de layout (painel/modelos/*.html), com dados de exemplo ficticios."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autopilot import layouts as L  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "painel" / "modelos"
OUT.mkdir(parents=True, exist_ok=True)
crit = lambda a, b, c, d: [{"k": "Precisão", "nota": a}, {"k": "Facilidade de uso", "nota": b}, {"k": "Recursos", "nota": c}, {"k": "Custo-benefício", "nota": d}]  # noqa: E731
FIS = {"como_escolhemos": "Comparamos precisão validada, facilidade para idosos, tamanho da braçadeira e memória, com base em testes independentes e na ficha técnica.",
       "produtos": [
           {"nome": "Modelo A de braço", "selo": "melhor", "nota": 4.7, "ideal_para": "medir todo dia em casa", "resumo": "Medição muito precisa, visor grande e aviso de arritmia.",
            "veredito": "O mais confiável para quem precisa acompanhar a pressão diariamente.", "criterios": crit(9.4, 9.0, 8.5, 8.2),
            "pros": ["validado clinicamente", "visor grande", "memória para 2 pessoas"], "contras": ["braçadeira um pouco rígida", "sem fonte na caixa"],
            "dados": [{"k": "Tipo", "v": "braço"}, {"k": "Braçadeira", "v": "22–42 cm"}, {"k": "Bluetooth", "v": "sim"}, {"k": "Aviso de arritmia", "v": "sim"}]},
           {"nome": "Modelo B de pulso", "selo": "custo", "nota": 4.3, "ideal_para": "viagens e uso fora de casa", "resumo": "Compacto e barato, com guia de posição.",
            "veredito": "Ótimo como segundo aparelho ou para levar na bolsa.", "criterios": crit(7.8, 8.8, 7.0, 9.3),
            "pros": ["muito compacto", "guia de posição", "fácil de usar"], "contras": ["pulso é menos preciso", "visor menor"],
            "dados": [{"k": "Tipo", "v": "pulso"}, {"k": "Braçadeira", "v": "13,5–21,5 cm"}, {"k": "Bluetooth", "v": "não"}, {"k": "Aviso de arritmia", "v": "sim"}]},
           {"nome": "Modelo C inteligente com ECG", "selo": "premium", "nota": 4.6, "ideal_para": "quem quer enviar dados ao médico", "resumo": "Mede pressão e faz ECG, com app para exportar.",
            "veredito": "O mais completo, para quem gosta de tecnologia.", "criterios": crit(9.2, 8.0, 9.8, 7.0),
            "pros": ["função ECG", "app com exportação", "bateria longa"], "contras": ["precisa do app para tudo"],
            "dados": [{"k": "Tipo", "v": "braço"}, {"k": "Braçadeira", "v": "22–42 cm"}, {"k": "Bluetooth", "v": "sim"}, {"k": "Aviso de arritmia", "v": "sim"}]},
           {"nome": "Modelo D braço GG", "selo": "nenhum", "nota": 4.2, "ideal_para": "braços mais largos", "resumo": "Braçadeira extra grande e um botão só.",
            "veredito": "Resolve para quem não acha braçadeira do tamanho certo.", "criterios": crit(8.6, 9.2, 6.5, 8.4),
            "pros": ["braçadeira GG", "um botão", "indicador colorido"], "contras": ["sem Bluetooth", "aparelho grande"],
            "dados": [{"k": "Tipo", "v": "braço"}, {"k": "Braçadeira", "v": "22–48 cm"}, {"k": "Bluetooth", "v": "não"}]}]}
DIG = {"produto": {"nome": "Programa Sono Profundo (exemplo)", "oque_e": "Programa digital de 21 dias com áudios e exercícios para dormir melhor sem remédio.",
                   "problema": "Deita cansado e mesmo assim não consegue dormir?", "nota": 4.4,
                   "oque_recebe": ["21 aulas curtas em vídeo", "áudios de relaxamento para a noite", "diário do sono em PDF", "acesso pelo celular"],
                   "beneficios": ["rotina simples de 15 minutos", "técnicas usadas em terapia do sono", "dá para seguir no celular"],
                   "para_quem": ["tem insônia leve ou ocasional", "quer criar uma rotina de sono", "prefere método sem remédio"],
                   "nao_para_quem": ["tem apneia ou insônia grave sem acompanhamento", "procura solução de uma noite"],
                   "garantia": "7 dias para pedir o dinheiro de volta", "pros": ["bem organizado", "aulas curtas", "garantia"],
                   "contras": ["exige disciplina diária", "só em formato digital"], "veredito": "Bom ponto de partida para quem quer melhorar o sono com hábitos; não substitui o médico em casos graves."}}
LOC = {"cidade": "Belo Horizonte", "chamada": "Precisa de box, espelho ou vidro temperado em BH?", "servicos": [
    {"titulo": "Box para banheiro", "texto": "Box de vidro temperado sob medida, instalado em poucos dias."},
    {"titulo": "Espelhos", "texto": "Espelhos para banheiro, sala e academia, com ou sem moldura."},
    {"titulo": "Janelas e portas", "texto": "Vidro temperado e laminado para janelas, portas e sacadas."},
    {"titulo": "Guarda-corpo", "texto": "Guarda-corpo de vidro para escadas, varandas e piscinas."},
    {"titulo": "Manutenção", "texto": "Troca de roldanas, borrachas e ajustes em box e janelas."}],
    "passos": ["Mande uma mensagem com o que precisa", "Agendamos a medição sem custo", "Receba o orçamento e marque a instalação"],
    "bairros": ["Savassi", "Funcionários", "Lourdes", "Pampulha", "Buritis", "Belvedere", "Castelo", "Sion", "Cidade Nova", "Barreiro", "Venda Nova", "Santa Efigênia"]}
DADOS = {"fisico": FIS, "digital": DIG, "local": LOC}
TITULO = {"fisico": "Melhor aparelho de pressão: os 4 melhores para usar em casa", "digital": "Programa Sono Profundo funciona? Review honesta",
          "local": "Vidraçaria em Belo Horizonte: box, espelho e vidro temperado"}
INTRO = {"fisico": "Medir a pressão em casa ajuda a perceber mudanças cedo. Mas qual aparelho é confiável? Veja o que importa e nossas escolhas.",
         "digital": "Muita gente procura um jeito de dormir melhor sem depender de remédio. Analisamos o programa por dentro.",
         "local": "Procurando vidraçaria em BH? Explicamos tipos de vidro, cuidados e como pedir um orçamento sem compromisso."}
JS = """<script>document.querySelectorAll('a[href="#bap-wa"],a[href="#bap-tel"]').forEach(a=>a.addEventListener('click',e=>{e.preventDefault();alert('No site, aqui abre o WhatsApp/telefone de quem alugou o site.')}));
document.querySelectorAll('.bap-lead-form').forEach(f=>f.addEventListener('submit',e=>{e.preventDefault();f.querySelector('.bap-lead-ok').hidden=false}));</script>"""
for mid, m in L.MODELOS.items():
    fam = m["familia"]
    if fam == "pagina":
        continue
    partes = L.render(mid, "pt", DADOS[fam], lambda p: "#exemplo")
    art = (f"<p>{INTRO[fam]}</p><h2>O que observar antes de escolher</h2><p>Este é o texto normal do artigo, escrito pelo sistema "
           "com a palavra-chave, as dúvidas das pessoas e as fontes. O layout entra antes e depois dele.</p>"
           "<h2>Perguntas frequentes</h2><p><b>Exemplo de pergunta?</b> Exemplo de resposta curta e útil.</p>")
    if fam == "local":
        art = (f"<p>{INTRO[fam]}</p>" + "".join(f"<h2>Seção {i} do artigo</h2><p>Texto do artigo sobre o tema, com dicas e respostas para as dúvidas mais comuns.</p>" for i in range(1, 6))
               + "<h2>Perguntas frequentes</h2><p><b>Exemplo de pergunta?</b> Exemplo de resposta curta e útil.</p>")
        body = L.ctas_meio(L.inserir(art, partes), "pt", "o entupimento")
    else:
        body = L.inserir(art, partes)
    page = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Modelo {m['nome']}</title><style>body{{margin:0;background:#f4f4f5;font:17px/1.7 Georgia,serif;color:#1d1d1f}}
.note{{font:14px/1.5 system-ui,sans-serif;background:#1f2937;color:#fff;padding:10px 16px}}main{{max-width:760px;margin:0 auto;background:#fff;padding:26px 20px 40px}}
h1{{font-size:1.8em;line-height:1.2}}h2{{font-size:1.35em;margin-top:1.5em}}.bap-lx{{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;font-size:16px}}
{L.CSS}</style></head><body><div class="note"><b>{m['nome']}</b> · {m['descricao']} Produtos, nomes e notas são fictícios.</div>
<main><h1>{TITULO[fam]}</h1>{body}</main>{JS}</body></html>"""
    (OUT / f"{mid}.html").write_text(page, encoding="utf-8")
LAND = {"kicker": "Atendimento em toda BH", "titulo": "Desentupidora em BH: pia, vaso, ralo e esgoto", "subtitulo": "Fale agora pelo WhatsApp e receba o orçamento sem compromisso.",
        "garantias": ["Orçamento sem compromisso", "Atendimento em todas as regiões de BH", "Resposta rápida pelo WhatsApp"],
        "servicos": [{"titulo": "Desentupimento de pia", "texto": "Pia de cozinha e banheiro, sem quebrar nada.", "link": "#"},
                     {"titulo": "Vaso sanitário", "texto": "Vaso entupido resolvido com equipamento adequado.", "link": "#"},
                     {"titulo": "Esgoto e caixa de gordura", "texto": "Limpeza e desobstrução da rede de esgoto.", "link": "#"},
                     {"titulo": "Ralos", "texto": "Ralo de banheiro, área de serviço e quintal.", "link": "#"}],
        "passos": ["Chame no WhatsApp e conte o problema", "Receba o orçamento", "Agende o atendimento"],
        "bairros": ["Savassi", "Pampulha", "Barreiro", "Venda Nova", "Buritis", "Castelo", "Sion", "Cidade Nova"],
        "faq": [{"pergunta": "Quanto custa desentupir uma pia?", "resposta": "Depende do tipo de entupimento; peça o orçamento pelo WhatsApp."},
                {"pergunta": "Vocês atendem no fim de semana?", "resposta": "Consulte a disponibilidade pelo WhatsApp."}],
        "chamada_final": "Entupiu? Fale com a gente agora."}
BARRA = """<div class="bap-barra" style="display:flex"><a class="bap-b-wa" href="#bap-wa">WhatsApp</a><a href="#bap-tel">Ligar</a><a class="bap-b-orc" href="#orcamento">Orçamento</a></div>"""
(OUT / "landing.html").write_text(f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Modelo Página principal</title><style>body{{margin:0;font:17px/1.6 system-ui,sans-serif;color:#111;padding-bottom:60px}}main{{max-width:1180px;margin:0 auto;padding:16px}}
.note{{font:14px/1.5 system-ui,sans-serif;background:#1f2937;color:#fff;padding:10px 16px}}{L.CSS}@media(min-width:821px){{.bap-barra{{display:none!important}}}}</style></head><body>
<div class="note"><b>Página principal (landing)</b> · {L.MODELOS['landing']['descricao']} No celular aparece a barra fixa de contato embaixo. Textos de exemplo.</div>
<main>{L.landing('pt', LAND)}</main>{BARRA}{JS}</body></html>""", encoding="utf-8")
POSTS = {"jornal": None, "mosaico": None, "classico": None, "portal": [("Tinnitus: Ursachen und was wirklich hilft", "Gesundheit"), ("Schlafstörungen: 9 Tipps aus der Forschung", "Schlaf"),
                    ("Blutzucker natürlich senken: was belegt ist", "Ernährung"), ("Gelenkschmerzen am Morgen: Ursachen", "Gelenke"),
                    ("Abnehmen ab 50: realistischer Plan", "Ernährung"), ("Hörverlust früh erkennen", "Gesundheit"), ("Stress und Blutdruck", "Herz")],
         "vitrine": [("Die 5 besten Blutdruckmessgeräte im Test", "Gesundheit"), ("Beste Massagepistole: 4 Modelle verglichen", "Fitness"),
                     ("Luftreiniger für Allergiker: Testsieger", "Haushalt"), ("Beste Fitnessuhr unter 100 €", "Fitness"),
                     ("Elektrische Zahnbürste: Oral-B vs Philips", "Pflege"), ("Bestes Kopfkissen bei Nackenschmerzen", "Schlaf"), ("Waage mit Körperfett", "Gesundheit")]}
POSTS.update({k: POSTS["portal"] for k in ("jornal", "mosaico", "classico")})
for hid in ("portal", "vitrine", "jornal", "mosaico", "classico"):
    hd = {"kicker": "Unabhängig & geprüft" if hid == "portal" else "Kaufberatung", "titulo": "Gesundheit verständlich erklärt" if hid == "portal" else "Die besten Produkte – getestet und verglichen",
          "subtitulo": "Ratgeber und ehrliche Bewertungen, mit Quellen belegt." if hid == "portal" else "Wir vergleichen Daten, Nutzung und Garantie, damit Sie schneller das Richtige finden.",
          "selos": ["Unabhängig", "Quellen zitiert", "Regelmäßig aktualisiert"],
          "passos": ["Wir lesen Studien und Erfahrungen", "Wir vergleichen die Optionen", "Wir empfehlen nur, was überzeugt"],
          "posts": [{"titulo": t, "resumo": "Kurze Zusammenfassung des Artikels mit den wichtigsten Punkten für den Leser.", "link": "#", "img": "", "categoria": c} for t, c in POSTS[hid]],
          "temas": [{"nome": c, "link": "#"} for c in sorted({c for _, c in POSTS[hid]})]}
    m = L.MODELOS[hid]
    (OUT / f"{hid}.html").write_text(f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Modelo {m['nome']}</title><style>body{{margin:0;font:17px/1.6 system-ui,sans-serif;color:#111}}main{{max-width:1180px;margin:0 auto;padding:16px}}
.note{{font:14px/1.5 system-ui,sans-serif;background:#1f2937;color:#fff;padding:10px 16px}}{L.CSS}.bap-lx.bap-hm{{border:0;padding:0;margin:0}}.bap-hm-noimg{{background:linear-gradient(135deg,#cbd5e1,#e2e8f0)}}</style></head><body>
<div class="note"><b>{m['nome']}</b> · {m['descricao']} Textos e artigos de exemplo (no site, entram os posts reais com as fotos).</div>
<main>{L.home(hid, 'de', hd)}</main></body></html>""", encoding="utf-8")
(OUT / "modelos.json").write_text(json.dumps(L.MODELOS, ensure_ascii=False, indent=1), encoding="utf-8")
print("previas:", ", ".join(L.MODELOS))
