# Estrategia de conteudo por DOR/NICHO e funil (regra do dono, vale para todos os sites)

- O artigo nasce da dor/problema que o produto resolve e da demanda real do Google, nao do produto.
- Um produto abre um nicho com varios assuntos: topo (o que e, causas, sintomas, mitos), meio (prevencao, cuidados, habitos, alimentacao,
  quando ir ao medico, comparativos) e fundo (melhor X, opinioes, preco, onde comprar). Fundo: so 1 a 2 artigos por produto.
- O produto aparece como solucao no ponto certo do texto, nunca como unico assunto.
- Implementacao: `autopilot/funil.py` (acao `funil [blog]`; roda sozinho quando a fila de um blog de afiliado acaba). Sementes da dor ->
  Planejador do Google (volume real) -> LLM classifica etapa/assunto -> mix 7 topo / 4 meio / 2 fundo por nicho -> pautas `origem: funil`
  na frente da fila. `writer.py` recebe o bloco de estrategia da etapa. Cada produto novo deve ter o campo `nicho` em `produtos.json`.
- Texto sempre em linguagem de bem-estar, sem promessa de cura; temas sensiveis continuam fora da fila automatica.

## Regra de produtos (dono): VOLUME acima de preco
- Nao restringir produto por valor de comissao. Em cada pais ligar TODAS as ofertas de saude/bem-estar nao sensiveis disponiveis (qualquer rede, qualquer payout),
  porque mais produtos = mais artigos com solucao encaixada = mais cliques e conversoes. O payout so serve de informacao/desempate, nunca de filtro.
- Temas sensiveis (diabetes, pressao, emagrecimento, colesterol, prostata, saude do homem) ENTRAM na fila de funil (decisao do dono em 16/12); o texto segue a regra de bem-estar, sem promessa de cura. Fora apenas: farmacos com receita, cannabis/CBD e produtos nao relacionados a saude (acessorios, gadgets).
- Para cada produto novo preencher `nicho` e `topics` no idioma do site em `data/<blog>/produtos.json`; a inteligencia de funil agrupa por `nicho`.

## Padrao de destaque no Google (vale para todo artigo, atual e futuro)
Ao bater o olho em 10 resultados o nosso precisa se destacar:
- Titulo (<= 60 caracteres, palavra principal no inicio, gatilho honesto: numero, ano, pergunta, beneficio) e meta descricao (120-155 caracteres) — writer.py ja exige.
- Icone do site (favicon multiplo de 48px) e logo: `marca` (automatica quando o site nao tem marca: ativo-lote chama `marca.aplicar`).
- Imagem de destaque propria e miniatura de compartilhamento: `capas` e `serp`.
- Video: video proprio por artigo (`videos`, schema VideoObject) + video do YouTube relevante embutido (`video-yt`, automatico ate 10/dia por site; schema VideoObject).
- Dados estruturados (FAQ, Article, Review/Product quando couber) e auditoria `serp ver`.
- Layouts: 5 modelos visuais de site em config/temas (natureza, editorial, conversao, clinico, revista) e 5 estruturas de artigo de marketplace (loja, revista, ranking, comparador, produto) em layouts.py.
