"""Ano de referencia para titulos e pautas: a partir de novembro ja se escreve para o ano seguinte."""
from datetime import datetime

_h = datetime.now()
ANO = str(_h.year + 1 if _h.month >= 11 else _h.year)
ANO_ANTERIOR = str(int(ANO) - 1)
