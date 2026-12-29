"""Ferramentas gratuitas (calculadoras) para atrair links naturais e visitas diretas.

Cada ferramenta e uma pagina WordPress autocontida (HTML + CSS + JS, sem bibliotecas externas), com aviso de saude,
schema WebApplication e um trecho "linke para esta ferramenta". So formulas padrao e publicas:
 - Kalorien: Mifflin-St Jeor x fator de atividade (adultos).
 - IMC: peso / altura^2, faixas da OMS (adultos).
 - Idade do cachorro: 16 x ln(idade) + 31 (Wang et al., 2020, UC San Diego).
 - Ração do cachorro: RER = 70 x kg^0.75 x fator (WSAVA/AAHA).
 - Sono: ciclos de 90 min + 15 min para adormecer.
Idempotente: se a pagina (slug) ja existe, atualiza.
"""
from __future__ import annotations

import html
import json
from typing import Any

from .config import Blog
from .storage import read_json, registrar
from .wordpress import WordPress

# ---------------------------------------------------------------- textos
CAL = {
    "de": dict(slug="kalorienbedarf-rechner", title="Kalorienbedarf-Rechner: Grund- und Gesamtumsatz berechnen",
               intro="Berechne in Sekunden, wie viele Kalorien dein Körper pro Tag verbraucht. Der Rechner nutzt die Mifflin-St-Jeor-Formel und deinen Aktivitätsgrad.",
               sex="Geschlecht", m="Männlich", f="Weiblich", age="Alter (Jahre)", w="Gewicht (kg)", h="Größe (cm)", act="Aktivität",
               acts=["Kaum Bewegung (Büro, wenig Sport)", "Leicht aktiv (1–3 Trainings/Woche)", "Mäßig aktiv (3–5 Trainings/Woche)", "Sehr aktiv (6–7 Trainings/Woche)", "Extrem aktiv (körperliche Arbeit + Training)"],
               go="Berechnen", bmr="Grundumsatz", tdee="Gesamtumsatz (Gewicht halten)", unit="kcal pro Tag",
               err="Bitte gültige Werte eingeben (Alter 18–100, Gewicht 30–300 kg, Größe 120–230 cm).",
               note="Richtwert für gesunde Erwachsene. Er ersetzt keine individuelle Beratung durch Ärztin, Arzt oder Ernährungsfachkraft. Bei Schwangerschaft, Erkrankungen oder Essstörungen nicht verwenden.",
               link="Verlinke diesen Rechner", linktext="Kalorienbedarf-Rechner"),
    "fr": dict(slug="calculateur-besoins-caloriques", title="Calculateur de besoins caloriques : métabolisme de base et dépense totale",
               intro="Estimez en quelques secondes combien de calories votre corps dépense par jour. Le calculateur utilise la formule de Mifflin-St Jeor et votre niveau d’activité.",
               sex="Sexe", m="Homme", f="Femme", age="Âge (ans)", w="Poids (kg)", h="Taille (cm)", act="Activité",
               acts=["Sédentaire (bureau, peu de sport)", "Légèrement actif (1–3 séances/semaine)", "Modérément actif (3–5 séances/semaine)", "Très actif (6–7 séances/semaine)", "Extrêmement actif (travail physique + sport)"],
               go="Calculer", bmr="Métabolisme de base", tdee="Dépense totale (maintien du poids)", unit="kcal par jour",
               err="Veuillez saisir des valeurs valides (âge 18–100, poids 30–300 kg, taille 120–230 cm).",
               note="Valeur indicative pour adultes en bonne santé. Elle ne remplace pas l’avis d’un médecin ou d’un diététicien. Ne pas utiliser en cas de grossesse, de maladie ou de troubles alimentaires.",
               link="Lier ce calculateur", linktext="Calculateur de besoins caloriques"),
    "es": dict(slug="calculadora-necesidades-caloricas", title="Calculadora de calorías diarias: metabolismo basal y gasto total",
               intro="Calcula en segundos cuántas calorías gasta tu cuerpo al día. La calculadora usa la fórmula de Mifflin-St Jeor y tu nivel de actividad.",
               sex="Sexo", m="Hombre", f="Mujer", age="Edad (años)", w="Peso (kg)", h="Altura (cm)", act="Actividad",
               acts=["Sedentario (oficina, poco deporte)", "Ligeramente activo (1–3 entrenamientos/semana)", "Moderadamente activo (3–5 entrenamientos/semana)", "Muy activo (6–7 entrenamientos/semana)", "Extremadamente activo (trabajo físico + entrenamiento)"],
               go="Calcular", bmr="Metabolismo basal", tdee="Gasto total (mantener el peso)", unit="kcal al día",
               err="Introduce valores válidos (edad 18–100, peso 30–300 kg, altura 120–230 cm).",
               note="Valor orientativo para adultos sanos. No sustituye el consejo de un médico o nutricionista. No usar en embarazo, enfermedad o trastornos de la conducta alimentaria.",
               link="Enlaza esta calculadora", linktext="Calculadora de calorías diarias"),
    "pl": dict(slug="kalkulator-zapotrzebowania-kalorycznego", title="Kalkulator zapotrzebowania kalorycznego: BMR i całkowita przemiana materii",
               intro="Oblicz w kilka sekund, ile kalorii spala Twój organizm w ciągu doby. Kalkulator korzysta ze wzoru Mifflina-St Jeora i Twojej aktywności.",
               sex="Płeć", m="Mężczyzna", f="Kobieta", age="Wiek (lata)", w="Waga (kg)", h="Wzrost (cm)", act="Aktywność",
               acts=["Siedzący tryb życia (biuro, mało sportu)", "Lekka aktywność (1–3 treningi tygodniowo)", "Umiarkowana aktywność (3–5 treningów tygodniowo)", "Wysoka aktywność (6–7 treningów tygodniowo)", "Bardzo wysoka (praca fizyczna + trening)"],
               go="Oblicz", bmr="Podstawowa przemiana materii (BMR)", tdee="Całkowita przemiana materii (utrzymanie wagi)", unit="kcal dziennie",
               err="Wpisz poprawne wartości (wiek 18–100, waga 30–300 kg, wzrost 120–230 cm).",
               note="Wartość orientacyjna dla zdrowych dorosłych. Nie zastępuje porady lekarza ani dietetyka. Nie stosować w ciąży, w chorobie ani przy zaburzeniach odżywiania.",
               link="Podlinkuj ten kalkulator", linktext="Kalkulator zapotrzebowania kalorycznego"),
}
BMI = {
    "de": dict(slug="bmi-rechner", title="BMI-Rechner für Erwachsene: Body-Mass-Index berechnen", intro="Berechne deinen Body-Mass-Index und sieh, in welche Gewichtsklasse der WHO du fällst.",
               w="Gewicht (kg)", h="Größe (cm)", go="BMI berechnen", res="Dein BMI", cats=["Untergewicht (unter 18,5)", "Normalgewicht (18,5–24,9)", "Übergewicht (25–29,9)", "Adipositas (ab 30)"],
               err="Bitte gültige Werte eingeben (Gewicht 30–300 kg, Größe 120–230 cm).",
               note="Der BMI gilt nur für Erwachsene und unterscheidet nicht zwischen Muskel- und Fettmasse. Er ist kein Urteil über deine Gesundheit; besprich Ergebnisse mit Ärztin oder Arzt.",
               link="Verlinke diesen Rechner", linktext="BMI-Rechner"),
    "fr": dict(slug="calculateur-imc", title="Calculateur d’IMC pour adultes : indice de masse corporelle", intro="Calculez votre indice de masse corporelle et situez-vous dans les catégories de l’OMS.",
               w="Poids (kg)", h="Taille (cm)", go="Calculer l’IMC", res="Votre IMC", cats=["Insuffisance pondérale (moins de 18,5)", "Poids normal (18,5–24,9)", "Surpoids (25–29,9)", "Obésité (à partir de 30)"],
               err="Veuillez saisir des valeurs valides (poids 30–300 kg, taille 120–230 cm).",
               note="L’IMC ne s’applique qu’aux adultes et ne distingue pas masse musculaire et masse grasse. Ce n’est pas un jugement sur votre santé ; parlez-en à un médecin.",
               link="Lier ce calculateur", linktext="Calculateur d’IMC"),
    "es": dict(slug="calculadora-imc", title="Calculadora de IMC para adultos: índice de masa corporal", intro="Calcula tu índice de masa corporal y mira en qué categoría de la OMS te encuentras.",
               w="Peso (kg)", h="Altura (cm)", go="Calcular IMC", res="Tu IMC", cats=["Bajo peso (menos de 18,5)", "Peso normal (18,5–24,9)", "Sobrepeso (25–29,9)", "Obesidad (desde 30)"],
               err="Introduce valores válidos (peso 30–300 kg, altura 120–230 cm).",
               note="El IMC solo se aplica a adultos y no distingue entre masa muscular y grasa. No es un juicio sobre tu salud; coméntalo con tu médico.",
               link="Enlaza esta calculadora", linktext="Calculadora de IMC"),
    "pl": dict(slug="kalkulator-bmi", title="Kalkulator BMI dla dorosłych: wskaźnik masy ciała", intro="Oblicz swoje BMI i sprawdź, w której kategorii WHO się znajdujesz.",
               w="Waga (kg)", h="Wzrost (cm)", go="Oblicz BMI", res="Twoje BMI", cats=["Niedowaga (poniżej 18,5)", "Waga prawidłowa (18,5–24,9)", "Nadwaga (25–29,9)", "Otyłość (od 30)"],
               err="Wpisz poprawne wartości (waga 30–300 kg, wzrost 120–230 cm).",
               note="BMI dotyczy wyłącznie dorosłych i nie odróżnia masy mięśniowej od tłuszczowej. To nie ocena Twojego zdrowia; omów wynik z lekarzem.",
               link="Podlinkuj ten kalkulator", linktext="Kalkulator BMI"),
}
DOGAGE = {"en": dict(slug="dog-age-calculator", title="Dog Age Calculator: How Old Is Your Dog in Human Years?",
                     intro="Enter your dog’s age to see an estimate in human years. It uses the 2020 epigenetic-clock formula from UC San Diego researchers instead of the old ‘multiply by 7’ rule.",
                     age="Dog’s age (years)", go="Calculate", res="Roughly", unit="human years",
                     err="Please enter an age between 0.25 and 25 years.",
                     note="An estimate, based on a study of Labrador Retrievers. Breed, size and health change how dogs age. Your vet is the best guide to your dog’s life stage.",
                     link="Link to this calculator", linktext="Dog Age Calculator")}
DOGFOOD = {"en": dict(slug="dog-calorie-calculator", title="Dog Calorie Calculator: How Many Calories Does Your Dog Need a Day?",
                      intro="Estimate your dog’s daily calories from body weight and life stage using the standard RER formula used by veterinary nutrition guidelines.",
                      w="Dog’s weight (kg)", st="Life stage", sts=["Neutered/spayed adult", "Intact adult", "Weight loss (adult)", "Puppy under 4 months", "Puppy 4–12 months"],
                      kc="Food energy (kcal per 100 g)", go="Calculate", res="Daily energy", unit="kcal per day", g="About {g} g of this food per day",
                      err="Please enter a weight between 1 and 90 kg and a food energy of 200–600 kcal per 100 g.",
                      note="A starting point only. Real needs vary with breed, age, activity and health. Check your dog’s body condition and ask your vet, especially for puppies, seniors or dogs with health problems.",
                      link="Link to this calculator", linktext="Dog Calorie Calculator")}
SLEEP = {"en": dict(slug="sleep-cycle-calculator", title="Sleep Cycle Calculator: Best Bedtime and Wake-Up Times",
                    intro="Sleep comes in cycles of about 90 minutes. Waking at the end of a cycle usually feels easier. Pick a wake-up time and see when to go to bed, or the other way round.",
                    mode="I want to…", m1="Wake up at a set time", m2="Go to bed now", t="Wake-up time", go="Show times", res1="Go to bed around", res2="Set your alarm for",
                    cyc="{n} cycles ({h} h of sleep)", note="Based on an average 90-minute cycle and about 15 minutes to fall asleep. Both vary from person to person. Adults generally do well with 7–9 hours. Ongoing sleep problems are worth discussing with a doctor.",
                    link="Link to this calculator", linktext="Sleep Cycle Calculator")}

# ---------------------------------------------------------------- JS (le os textos de T)
CSS = ("<style>.bap-calc{max-width:560px;margin:24px auto;padding:20px;border:1px solid #d9d9d9;border-radius:14px;background:#fafafa;font-family:inherit}"
       ".bap-calc label{display:block;margin:12px 0 4px;font-weight:600}.bap-calc input,.bap-calc select{width:100%;padding:10px;border:1px solid #bbb;border-radius:8px;font-size:16px;box-sizing:border-box}"
       ".bap-calc button{margin-top:16px;padding:12px 22px;border:0;border-radius:8px;background:#1f6f43;color:#fff;font-size:16px;cursor:pointer}"
       ".bap-out{margin-top:18px;padding:14px;border-radius:10px;background:#fff;border:1px solid #cfe8d8;font-size:17px}.bap-out b{font-size:22px}"
       ".bap-err{color:#a40000;margin-top:10px}.bap-note{font-size:14px;color:#555;margin-top:16px}.bap-link textarea{width:100%;height:64px;font-size:13px;margin-top:6px}</style>")

JS_COMMON = ("const $=s=>document.querySelector(s);const R=(n,d)=>(Math.round(n*Math.pow(10,d))/Math.pow(10,d)).toLocaleString(T.loc,{maximumFractionDigits:d});"
             "function mk(h){const r=$('#bap-root');r.innerHTML=h+'<div class=\"bap-out\" id=\"bap-out\" style=\"display:none\"></div><div class=\"bap-err\" id=\"bap-err\"></div><p class=\"bap-note\">'+T.note+'</p>'"
             "+'<div class=\"bap-link\"><details><summary>'+T.link+'</summary><textarea readonly onclick=\"this.select()\">&lt;a href=&quot;'+location.href.split('#')[0]+'&quot;&gt;'+T.linktext+'&lt;/a&gt;</textarea></details></div>';}"
             "function out(h){$('#bap-err').textContent='';const o=$('#bap-out');o.style.display='block';o.innerHTML=h;}function bad(){$('#bap-out').style.display='none';$('#bap-err').textContent=T.err;}")

JS = {
    "cal": ("mk('<label>'+T.sex+'</label><select id=sx><option value=m>'+T.m+'</option><option value=f>'+T.f+'</option></select>"
            "<label>'+T.age+'</label><input id=ag type=number inputmode=numeric min=18 max=100>"
            "<label>'+T.w+'</label><input id=wt type=number inputmode=decimal step=0.1>"
            "<label>'+T.h+'</label><input id=ht type=number inputmode=numeric>"
            "<label>'+T.act+'</label><select id=ac>'+T.acts.map((a,i)=>'<option value='+i+'>'+a+'</option>').join('')+'</select>"
            "<button id=go>'+T.go+'</button>');"
            "$('#go').onclick=()=>{const a=+$('#ag').value,w=+$('#wt').value,h=+$('#ht').value;if(!(a>=18&&a<=100&&w>=30&&w<=300&&h>=120&&h<=230))return bad();"
            "const b=10*w+6.25*h-5*a+($('#sx').value=='m'?5:-161);const f=[1.2,1.375,1.55,1.725,1.9][+$('#ac').value];"
            "out(T.bmr+': <b>'+R(b,0)+'</b> '+T.unit+'<br>'+T.tdee+': <b>'+R(b*f,0)+'</b> '+T.unit);};"),
    "bmi": ("mk('<label>'+T.w+'</label><input id=wt type=number inputmode=decimal step=0.1><label>'+T.h+'</label><input id=ht type=number inputmode=numeric><button id=go>'+T.go+'</button>');"
            "$('#go').onclick=()=>{const w=+$('#wt').value,h=+$('#ht').value;if(!(w>=30&&w<=300&&h>=120&&h<=230))return bad();"
            "const v=w/Math.pow(h/100,2);const c=v<18.5?0:v<25?1:v<30?2:3;out(T.res+': <b>'+R(v,1)+'</b><br>'+T.cats[c]);};"),
    "dogage": ("mk('<label>'+T.age+'</label><input id=ag type=number inputmode=decimal step=0.25><button id=go>'+T.go+'</button>');"
               "$('#go').onclick=()=>{const a=+$('#ag').value;if(!(a>=0.25&&a<=25))return bad();const h=16*Math.log(a)+31;out(T.res+': <b>'+R(h,0)+'</b> '+T.unit);};"),
    "dogfood": ("mk('<label>'+T.w+'</label><input id=wt type=number inputmode=decimal step=0.1><label>'+T.st+'</label><select id=st>'+T.sts.map((a,i)=>'<option value='+i+'>'+a+'</option>').join('')+'</select>"
                "<label>'+T.kc+'</label><input id=kc type=number value=350><button id=go>'+T.go+'</button>');"
                "$('#go').onclick=()=>{const w=+$('#wt').value,k=+$('#kc').value;if(!(w>=1&&w<=90&&k>=200&&k<=600))return bad();"
                "const f=[1.6,1.8,1.0,3.0,2.0][+$('#st').value];const e=70*Math.pow(w,0.75)*f;out(T.res+': <b>'+R(e,0)+'</b> '+T.unit+'<br>'+T.g.replace('{g}',R(e/k*100,0)));};"),
    "sleep": ("mk('<label>'+T.mode+'</label><select id=md><option value=1>'+T.m1+'</option><option value=2>'+T.m2+'</option></select><div id=tw><label>'+T.t+'</label><input id=tm type=time value=\"07:00\"></div><button id=go>'+T.go+'</button>');"
              "const p=n=>String(n).padStart(2,'0');const fmt=m=>{m=((m%1440)+1440)%1440;return p(Math.floor(m/60))+':'+p(m%60)};"
              "$('#md').onchange=()=>{$('#tw').style.display=$('#md').value=='1'?'block':'none'};"
              "$('#go').onclick=()=>{let rows=[];if($('#md').value=='1'){const [h,m]=$('#tm').value.split(':').map(Number);const w=h*60+m;"
              "[6,5,4,3].forEach(n=>rows.push('<b>'+fmt(w-n*90-15)+'</b> – '+T.cyc.replace('{n}',n).replace('{h}',n*1.5)));out(T.res1+':<br>'+rows.join('<br>'));}"
              "else{const d=new Date();const now=d.getHours()*60+d.getMinutes();[3,4,5,6].forEach(n=>rows.push('<b>'+fmt(now+15+n*90)+'</b> – '+T.cyc.replace('{n}',n).replace('{h}',n*1.5)));out(T.res2+':<br>'+rows.join('<br>'));}};"),
}


def _pagina(tool: str, T: dict[str, Any], lang: str, url: str, nome_site: str) -> tuple[str, str, str]:
    loc = {"de": "de-DE", "fr": "fr-FR", "es": "es-ES", "pl": "pl-PL", "en": "en-US"}[lang]
    dados = dict(T, loc=loc)
    schema = {"@context": "https://schema.org", "@type": "WebApplication", "name": T["title"], "url": f"{url}/{T['slug']}/",
              "applicationCategory": "HealthApplication" if tool in ("cal", "bmi", "sleep") else "UtilitiesApplication",
              "operatingSystem": "Any", "inLanguage": lang, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "EUR"},
              "publisher": {"@type": "Organization", "name": nome_site, "url": url}}
    corpo = (f"<!-- wp:html -->{CSS}<p>{html.escape(T['intro'])}</p><div class=\"bap-calc\" id=\"bap-root\"></div>"
             f"<script type=\"application/ld+json\">{json.dumps(schema, ensure_ascii=False)}</script>"
             f"<script>(function(){{const T={json.dumps(dados, ensure_ascii=False)};{JS_COMMON}{JS[tool]}}})();</script><!-- /wp:html -->")
    return T["slug"], T["title"], corpo


# (blog, ferramenta, idioma, textos)
PLANO = [
    ("brasmed", "cal", "de", CAL["de"]), ("brasmed", "bmi", "de", BMI["de"]),
    ("brasmed_fr", "cal", "fr", CAL["fr"]), ("brasmed_fr", "bmi", "fr", BMI["fr"]),
    ("brasmed_es", "cal", "es", CAL["es"]), ("brasmed_es", "bmi", "es", BMI["es"]),
    ("brasmed_mx", "cal", "es", CAL["es"]), ("brasmed_mx", "bmi", "es", BMI["es"]),
    ("brasmed_pl", "cal", "pl", CAL["pl"]), ("brasmed_pl", "bmi", "pl", BMI["pl"]),
    ("thedogbehaviorexpert", "dogage", "en", DOGAGE["en"]), ("thedogbehaviorexpert", "dogfood", "en", DOGFOOD["en"]),
    ("mywebsite_en", "sleep", "en", SLEEP["en"]),
]


# ---------------------------------------------------------------- links nos artigos
ROTULO = {"de": "Passende Rechner", "fr": "Calculateurs utiles", "es": "Calculadoras útiles", "pl": "Przydatne kalkulatory", "en": "Free tools"}
TEMAS = {  # ferramenta -> palavras (no titulo/slug do post) que mostram que a ferramenta ajuda quem le
    "cal": r"abnehm|gewicht|kalor|diät|diaet|stoffwechsel|bauchfett|fett|ernähr|ernaehr|hunger|poids|maigr|calor|régime|regime|métabol|metabol|graisse|ventre|peso|adelgaz|dieta|grasa|obes|waga|wagi|odchudz|kalor|diet|tłuszcz|otyło|otylo",
    "bmi": r"bmi|imc|übergewicht|uebergewicht|adipos|gewicht|poids|surpoids|obés|obes|peso|sobrepeso|waga|nadwag|otyło|otylo",
    "dogage": r"(?<![a-z])(?:age(?![a-z])|aging|senior|older|puppy|puppies|lifespan|life-stage|years(?![a-z]))",
    "dogfood": r"(?<![a-z])(?:food|diet|weight|calor|feeding|kibble|treat|obes|overweight|nutrition|portion)",
    "sleep": r"(?<![a-z])(?:sleep|insomnia|bedtime|nap(?![a-z])|melatonin|tired|fatigue|restless)",
}


def linkar(blog: Blog) -> list[str]:
    """Poe, nos artigos do mesmo assunto, um bloco com link para a(s) calculadora(s) do site (idempotente)."""
    import re
    wp = WordPress(blog)
    mine = [(t, lang, T) for b, t, lang, T in PLANO if b == blog.key]
    if not mine:
        return []
    lang = mine[0][1]
    pag = {}
    for t, _, T in mine:
        r = wp.session.get(f"{blog.url}/wp-json/wp/v2/pages", params={"slug": T["slug"], "status": "publish", "_fields": "id,link"}, timeout=60)
        if r.ok and r.json():
            pag[t] = (r.json()[0]["link"], T["linktext"])
    if not pag:
        return ["nenhuma ferramenta publicada ainda"]
    feitos = []
    for p in wp.all_posts():
        alvo = (html.unescape(p["title"]["rendered"]) + " " + p.get("slug", "")).lower()
        escolhidas = [t for t in pag if re.search(TEMAS[t], alvo)]
        if not escolhidas:
            continue
        raw = wp.get_post(p["id"])["content"]["raw"]
        novas = [t for t in escolhidas if pag[t][0] not in raw]
        if not novas or 'class="bap-ferramenta"' in raw and all(pag[t][0] in raw for t in escolhidas):
            continue
        itens = "".join(f'<li><a href="{pag[t][0]}">{html.escape(pag[t][1])}</a></li>' for t in escolhidas)
        bloco = (f'<div class="bap-ferramenta" style="background:#eef6f0;border-radius:12px;padding:14px 20px;margin:24px 0">'
                 f'<p style="font-weight:700;margin:0 0 8px">{ROTULO[lang]}</p><ul style="margin:0;padding-left:20px">{itens}</ul></div>')
        base = re.sub(r'<div class="bap-ferramenta".*?</div>\s*', "", raw, flags=re.S)
        m = re.search(r'<div class="bap-related"', base)
        novo = base[:m.start()] + bloco + base[m.start():] if m else base + bloco
        wp.update_post(p["id"], {"content": novo})
        feitos.append(f"{p['slug']}: {len(escolhidas)} link(s) de ferramenta")
    if feitos:
        registrar(blog.data_dir, "ferramentas", f"{len(feitos)} artigos ganharam link para as calculadoras", blog.url, feitos[:12])
    return [f"links para as calculadoras em {len(feitos)} artigos"] + feitos[:15]


def publicar(blog: Blog, so: str = "") -> list[str]:
    if so == "links":
        return linkar(blog)
    wp = WordPress(blog)
    nome = (blog.get("nome") if hasattr(blog, "get") else None) or blog.url.split("//")[-1].split("/")[0]
    msgs = []
    for b, tool, lang, T in PLANO:
        if b != blog.key or (so and so != tool):
            continue
        slug, titulo, corpo = _pagina(tool, T, lang, blog.url.rstrip("/"), nome)
        r0 = wp.session.get(f"{blog.url}/wp-json/wp/v2/pages", params={"slug": slug, "status": "publish,draft,private", "_fields": "id,link"}, timeout=60)
        ex = (r0.json() or [None])[0] if r0.ok else None
        dados = {"title": titulo, "content": corpo, "status": "publish", "slug": slug}
        if ex:
            r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages/{ex['id']}", json=dados, timeout=90)
        else:
            r = wp.session.post(f"{blog.url}/wp-json/wp/v2/pages", json=dados, timeout=90)
        if r.ok:
            link = r.json().get("link")
            msgs.append(f"{tool}: {'atualizada' if ex else 'criada'} {link}")
        else:
            msgs.append(f"{tool}: erro HTTP {r.status_code} {r.text[:120]}")
    if msgs:
        registrar(blog.data_dir, "ferramentas", f"{len(msgs)} calculadora(s) publicadas", blog.url, msgs)
        try:
            msgs += linkar(blog)
        except Exception as e:  # noqa: BLE001
            msgs.append(f"links: {str(e)[:100]}")
    return msgs or ["nenhuma ferramenta planejada para este site"]
