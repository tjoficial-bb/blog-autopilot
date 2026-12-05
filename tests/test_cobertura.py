from autopilot import cobertura as c


def test_variacoes_dividem_radical():
    ig = {"bh", "belo", "horizont"}
    assert c._tokens("desentupir pias", ig) == c._tokens("desentupidora de pia", ig)
    assert c._tokens("desentupidora bh", ig) == c._tokens("desentupidora em belo horizonte", ig)


def test_sem_ligacao_ignora_ordem_de_artigos():
    assert c._sem_ligacao("desentupidora de vaso") == c._sem_ligacao("desentupidora vaso")
