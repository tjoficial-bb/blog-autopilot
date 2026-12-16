"""Aprendizados gerais: o que as analises de concorrentes mostraram que funciona.
Valem para TODOS os blogs e artigos (novos e melhorias). Atualizados a cada analise nova."""
from __future__ import annotations

from . import llm
from .config import ROOT
from .storage import now, read_json, write_json

ARQ = ROOT / "data" / "aprendizados.json"

BASE = [
    "Resposta direta nas primeiras 3-4 frases (bloco 'resposta rápida'): definição, dado principal e orientação. Nada de introdução genérica.",
    "Cite 5 a 8 fontes de autoridade com link no texto (sociedades médicas, diretrizes oficiais, órgãos de saúde do país, PubMed). Fontes do próprio país primeiro.",
    "FAQ com 6 a 8 perguntas reais (das 'pessoas também perguntam'), respostas de 2-4 frases. Marcado com FAQPage.",
    "Cubra a intenção completa com H2 em forma de pergunta: o que é, sintomas/sinais, causas, quando procurar médico (sinais de alerta), tratamentos/opções, autoteste ou checklist, prevenção.",
    "Inclua pelo menos uma tabela comparativa útil (ex.: opções de tratamento com indicação, eficácia e custo; ou sintomas x causas).",
    "Título SEO de 50-60 caracteres com a palavra-chave no começo (pode ter o ano). Meta descrição de 130-155 caracteres com benefício claro.",
    "Mostre 'Atualizado em' com a data e o autor/redação; use schema MedicalWebPage (about: condição) + FAQPage em temas de saúde.",
    "Tamanho não é o objetivo: o principal nas primeiras 300 palavras; nada de repetição para encher.",
    "Fotos do artigo e da capa devem REMETER ao tema e ao produto/benefício com uma cena concreta (situação de vida que o produto resolve, ingrediente, objeto do guia), nunca paisagem ou pessoa aleatória; nao precisa mostrar a doenca. Cada foto uma cena diferente.",
    "Todo artigo que tenha produto de afiliado compatível mostra o produto no corpo (seção honesta + CTA proporcional); vídeo embutido leva um CTA compacto logo abaixo, apontando para o mesmo produto.",
]

SCHEMA = {"type": "object", "properties": {"regras": {"type": "array", "items": {"type": "string"}}},
          "required": ["regras"], "additionalProperties": False}


def regras() -> list[str]:
    return read_json(ARQ, {}).get("regras") or BASE


def texto() -> str:
    return "\n".join(f"- {r}" for r in regras())


def atualizar(analise: dict) -> list[str]:
    """Junta os pontos de uma analise nova as regras gerais (sem repetir, no maximo 14)."""
    atual = regras()
    pontos = [f"[{p['impacto']}] {p['area']}: {p['como_corrigir']}" for p in analise.get("pontos", [])]
    res = llm.structured(
        "Voce mantem uma lista curta de REGRAS GERAIS de SEO para artigos de saude/afiliados em varios paises.\n"
        "Regras atuais:\n" + "\n".join(f"- {r}" for r in atual) +
        "\n\nPontos de uma analise nova de concorrentes (palavra: " + str(analise.get("keyword")) + "):\n" + "\n".join(pontos) +
        "\n\nAtualize a lista: mantenha o que continua valido, acrescente so o que for GERAL (vale para qualquer tema), "
        "nada especifico deste tema. Maximo 14 regras, cada uma com 1-2 frases objetivas, em portugues.",
        SCHEMA, max_tokens=3000, tag="aprendizados")
    novas = [r for r in res.get("regras", []) if r.strip()][:14] or atual
    write_json(ARQ, {"atualizado": now(), "regras": novas})
    return novas
