#!/usr/bin/env bash
# Envia para o GitHub o que esta execucao gravou (data/ e pedidos/) sem nunca perder dados.
# Antes: "git pull --rebase -X theirs" parava no meio quando um pedido era apagado aqui e mexido la,
# deixava o repositorio sem branch e o push final falhava: o dia de trabalho inteiro se perdia.
# Agora: tenta o rebase; se travar, aborta e reaplica por cima do main so os arquivos que esta execucao mudou.
cd "$(git rev-parse --show-toplevel)" || exit 1
ID=(-c user.name=bap -c user.email=bap@x)
git rebase --abort 2>/dev/null || true
git merge --abort 2>/dev/null || true
# sai do "detached HEAD" sem perder os commits desta execucao
git checkout -q -B bap-trabalho HEAD 2>/dev/null || true
for i in 1 2 3 4 5; do
  git fetch -q origin main || { sleep 5; continue; }
  if git "${ID[@]}" rebase -q -X theirs origin/main 2>/dev/null; then
    if git push -q origin HEAD:main 2>/dev/null; then echo "sync: enviado (rebase)"; exit 0; fi
    sleep 5; continue
  fi
  git rebase --abort 2>/dev/null || true
  # fallback: copia so os arquivos mudados por esta execucao e reaplica por cima do main mais novo
  base="${BAP_BASE:-}"
  [ -z "$base" ] && base="$(git merge-base HEAD origin/main 2>/dev/null)"
  if [ -z "$base" ]; then echo "sync: sem base para reaplicar"; sleep 5; continue; fi
  rm -rf /tmp/bap_snap && mkdir -p /tmp/bap_snap
  git diff --name-status "$base" HEAD -- data pedidos > /tmp/bap_mudancas.txt 2>/dev/null
  while IFS=$'\t' read -r st f; do
    [ -n "$f" ] && [ "${st:0:1}" != "D" ] && [ -f "$f" ] && cp --parents "$f" /tmp/bap_snap/
  done < /tmp/bap_mudancas.txt
  git checkout -q -B bap-trabalho origin/main
  while IFS=$'\t' read -r st f; do
    [ -z "$f" ] && continue
    if [ "${st:0:1}" = "D" ]; then rm -f "$f"; elif [ -f "/tmp/bap_snap/$f" ]; then mkdir -p "$(dirname "$f")"; cp "/tmp/bap_snap/$f" "$f"; fi
  done < /tmp/bap_mudancas.txt
  git add -A data pedidos
  git "${ID[@]}" commit -qm "Dados desta execucao (reaplicados)" || true
  if git push -q origin HEAD:main 2>/dev/null; then echo "sync: enviado (reaplicado)"; exit 0; fi
  sleep 5
done
echo "sync: NAO consegui enviar os dados"
exit 1
