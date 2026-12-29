# Runner proprio do GitHub (minutos de Actions gratis)

## Servidor
- Ubuntu 24.04, 2 vCPU, 4 GB RAM, 40 GB de disco (ex.: Hetzner CX22).
- Crie um usuario `runner` com sudo sem senha para o apt (so o ffmpeg precisa):
  `adduser runner && echo "runner ALL=(ALL) NOPASSWD:/usr/bin/apt-get" > /etc/sudoers.d/runner`

## Instalar
```bash
apt-get update && apt-get install -y python3 python3-venv python3-pip git ffmpeg curl jq
su - runner
mkdir actions-runner && cd actions-runner
# GitHub: repositorio > Settings > Actions > Runners > New self-hosted runner > Linux x64
# copie os 3 comandos que a pagina mostra (download, config com o token dela, run)
./config.sh --url https://github.com/tjoficial-bb/blog-autopilot --token <TOKEN_DA_PAGINA> --labels autopilot --unattended
sudo ./svc.sh install runner && sudo ./svc.sh start
```
O token da pagina e do proprio GitHub e vale poucos minutos; digite-o so no servidor.

## Depois que o runner aparecer "Idle" em Settings > Actions > Runners
No `.github/workflows/diario.yml` trocar:
- `runs-on: ubuntu-latest`  ->  `runs-on: [self-hosted, linux, autopilot]`
- no passo "ffmpeg", manter o `sudo apt-get install` (o runner ja tem sudo para apt-get).
