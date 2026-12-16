# Estrategia de conteudo por DOR/NICHO e funil (regra do dono, vale para todos os sites)

- O artigo nasce da dor/problema que o produto resolve e da demanda real do Google, nao do produto.
- Um produto abre um nicho com varios assuntos: topo (o que e, causas, sintomas, mitos), meio (prevencao, cuidados, habitos, alimentacao,
  quando ir ao medico, comparativos) e fundo (melhor X, opinioes, preco, onde comprar). Fundo: so 1 a 2 artigos por produto.
- O produto aparece como solucao no ponto certo do texto, nunca como unico assunto.
- Implementacao: `autopilot/funil.py` (acao `funil [blog]`; roda sozinho quando a fila de um blog de afiliado acaba). Sementes da dor ->
  Planejador do Google (volume real) -> LLM classifica etapa/assunto -> mix 7 topo / 4 meio / 2 fundo por nicho -> pautas `origem: funil`
  na frente da fila. `writer.py` recebe o bloco de estrategia da etapa. Cada produto novo deve ter o campo `nicho` em `produtos.json`.
- Texto sempre em linguagem de bem-estar, sem promessa de cura; temas sensiveis continuam fora da fila automatica.
