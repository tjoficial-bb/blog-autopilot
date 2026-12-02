# Blog Autopilot

Este sistema escreve artigos de SEO de mais de 2.000 palavras, com imagens, CTAs de afiliado e otimização para buscadores de IA. Cada artigo é salvo como **rascunho** no WordPress, nos seus 4 blogs (DE, FR, EN, MX).

## Como funciona (resumo)

1. **Pauta:** escolhe a palavra-chave usando o Search Console, o autocomplete do Google e os seus produtos.
2. **NeuronWriter:** analisa os concorrentes e indica os termos que devem aparecer no texto.
3. **Pesquisa:** o Claude busca fontes confiáveis na web (órgãos de saúde, defesa do consumidor).
4. **Escrita:** o Claude escreve no idioma nativo, com perguntas como subtítulos, respostas diretas, tabelas e FAQ. Esse formato é o que ChatGPT, Gemini e Perplexity costumam citar.
5. **Revisão automática:** se a nota do NeuronWriter ficar abaixo de 70, se o texto tiver menos de 2.000 palavras ou se aparecer uma promessa de cura, o Claude reescreve.
6. **Imagens:** capa com o título do artigo, mais 3 fotos do Pexels (grátis, uso comercial permitido) com texto alternativo no idioma do blog.
7. **CTAs:** 4 blocos de venda, barra fixa no celular, aviso de afiliado e aviso médico.
8. **WordPress:** o artigo entra como rascunho, com imagem destacada, campos SEO e schema (Article e FAQ).

## Onde roda

Roda na **nuvem do GitHub (GitHub Actions)**, de graça, todo dia às 07:40 de Brasília. Seu computador pode ficar desligado. Para rodar na hora, abra o repositório → **Actions → Artigos diarios → Run workflow**.

## Calendário (respeita o limite do seu NeuronWriter)

O plano Gold tem 75 análises por mês. Cada blog recebe 4 artigos por semana, em dias alternados, o que dá cerca de 69 artigos por mês. Se o limite acabar, o sistema continua escrevendo sem o NeuronWriter. Os dias de cada blog ficam em `weekdays` no `config/blogs.yaml`.

## Segredos (GitHub → Settings → Secrets and variables → Actions)

| Nome | O que é |
|---|---|
| `ANTHROPIC_API_KEY` | chave da API do Claude |
| `NEURONWRITER_API_KEY` | chave da API do NeuronWriter |
| `PEXELS_API_KEY` | chave grátis de https://www.pexels.com/api/ (sem ela, as imagens viram cartões com texto) |
| `WP_PASS_BRASMED`, `WP_PASS_FR`, `WP_PASS_EN`, `WP_PASS_MX` | senha de aplicativo de cada WordPress |
| `GSC_SERVICE_ACCOUNT_JSON` | opcional: conteúdo do JSON da conta de serviço do Search Console |

## Plugin no WordPress (`wordpress/blog-autopilot-helper.php`)

Instale em cada site. O plugin faz o seguinte:
- grava título e descrição SEO no Rank Math ou no Yoast;
- ativa a barra de CTA no celular;
- libera os robôs de IA (ChatGPT, Perplexity, Claude, Gemini) no robots.txt, se o site não tiver um arquivo robots.txt físico;
- cria o `/llms.txt`, um índice do site para as IAs;
- avisa o Bing via IndexNow quando você publica um post. O Bing alimenta o ChatGPT Search e o Copilot.

## Comandos (para quem quiser rodar no próprio computador)

```bash
python run.py check                    # testa as conexões
python run.py analisar brasmed         # analisa o blog
python run.py pautas brasmed           # cria a fila de pautas
python run.py escrever brasmed --teste # escreve 1 artigo sem enviar
python run.py diario                   # os blogs do dia
```

## Custo estimado

A API do Claude (Sonnet 5.5) custa cerca de US$ 0,50 por artigo, o que dá uns US$ 35 por mês para cerca de 69 artigos. O GitHub e o Pexels são grátis. O NeuronWriter já está no seu plano.

## Regras que protegem os blogs

- O artigo é sempre salvo como **rascunho**. Leia e publique. Uma foto sua ou uma opinião pessoal deixa o texto mais confiável para o Google.
- O sistema não escreve promessas de cura, depoimentos inventados ou estudos falsos. Esse filtro protege as suas contas da ClickBank e da BuyGoods e o seu ranqueamento.
- Na Alemanha, o site precisa ter Impressum e Datenschutzerklärung.
