# Webinar CEP · Complex Event Processing no Zabbix 8.0

Projeto educacional do webinar **"Complex Event Processing no Zabbix 8.0: menos ruído, mais contexto"** (Webinars '26), por Lucas Deolindo.

Um `docker compose up` sobe um Zabbix 8.0 com o laboratório pronto:

- host **workshop** com 7 itens trapper e as triggers dos labs;
- **7 regras CEP** (*Data collection → Event processing*), uma demonstração para cada tipo de janela;
- **scripts no menu do host** (pasta *Webinar CEP*) que disparam cada lab com `zabbix_sender`;
- módulo **[CEP Window Inspector](https://github.com/madKaspars/cep-window-inspector-for-zabbix)**, de Kaspars Mednis (*Monitoring → CEP windows*), para ver as janelas por dentro. O compose baixa o módulo direto do repositório do autor.

Os slides do webinar estão em [`slides/`](slides/) (PDF e PPTX).

> Ambiente para estudo. Usa as senhas padrão do Zabbix e não deve ser exposto como produção.

## Deploy

Uma VM Linux com 2 vCPU e 2 GB de RAM já resolve (testado em Ubuntu 24.04).

**1. Instale o Docker e o git**

```bash
curl -fsSL https://get.docker.com | sh
apt-get install -y git
```

**2. Baixe o projeto e suba**

```bash
git clone https://github.com/deolindolucas/webinar-cep.git
cd webinar-cep
docker compose up -d
```

**3. Aguarde o laboratório ficar pronto** (cerca de 2 minutos na primeira vez)

```bash
docker compose logs -f provision
```

Quando aparecer `Pronto.`, aperte `Ctrl+C`.

**4. Acesse** `http://<ip-da-vm>:8080` com usuário **Admin** e senha **zabbix**.

Para usar outra porta: `WEB_PORT=8081 docker compose up -d`.

## Roteiro dos labs

Em *Monitoring → Problems* (ou *Monitoring → Hosts*), clique no host **workshop** → **Webinar CEP** e escolha o script:

| Script | Tipo de janela | O que acontece |
|---|---|---|
| 1 · Aplicação cai | None | "Aplicação indisponível" já nasce com a tag `team=applications` |
| 2 · Latência de disco | Simple (multiple), 1 min | ganha `team=storage` na hora; ~1 min depois, se ainda estiver aberto, ganha `closed_by=cep` e o CEP fecha o problema |
| 3 · Checkout cai | Simple (once), 1 min | ganha só `team=payments`: a regra de fallback (NOC) também casa, mas não recebe o evento |
| 4a · Uplink da filial cai (causa), depois 4b · Sintomas | Cause and symptoms, 2 min | o uplink vira **causa** com `symptom_count=2`; ping e HTTP aparecem como **sintomas** dele |
| 5 · Três falhas de login | Pattern match, 1 min | surge 1 incidente "Falhas de login repetidas" e as 3 falhas originais ficam suprimidas (marque *Show suppressed*) |
| 5 · Mais uma falha de login | Pattern match | com 3 ou mais falhas na janela, a nova já nasce suprimida e o incidente continua único |
| 9 · Resolver tudo | — | volta todos os itens a 0 |

Experimente também rodar o **4b mais de 2 minutos depois do 4a**: a janela de *Cause and symptoms* é fixa e não estica, então o ping abre uma janela nova e vira causa.

Para ver as janelas por dentro, abra **Monitoring → CEP windows** enquanto o lab está ativo (dentro da duração da janela), clique em *View window* e use a aba *Timeline*.

## Comandos úteis

```bash
docker compose ps                     # status dos containers
docker compose logs provision         # saída do setup do laboratório
docker compose run --rm provision     # roda o setup de novo (não duplica nada)
docker compose down                   # para tudo (mantém o banco)
docker compose down -v                # apaga tudo, inclusive o banco
```

## Usar em um Zabbix 8.0 que você já tem

O `cep_lab.py` também funciona sozinho contra qualquer Zabbix 8.0, só com Python 3 e um token de API:

```bash
python3 cep_lab.py setup --url https://meu-zabbix --token <token>
python3 cep_lab.py commands      # mostra os comandos zabbix_sender de cada lab
python3 cep_lab.py reset         # fecha os problemas do lab e zera as janelas
python3 cep_lab.py teardown      # remove tudo o que o setup criou
```

Nesse caso o `zabbix_sender` e o `EnableGlobalScripts=1` no server ficam por sua conta: os scripts do menu executam no Zabbix server. Sem isso, use `--agent <IP>` para executar em um agent ou dispare os labs pelo terminal com os comandos do `commands`. Veja todas as opções com `python3 cep_lab.py -h`.

## Notas

- No *Pattern match*, as condições por membro (não clonado, aberto, não suprimido) ficam em **Applies to → Filter**. Em *Conditions*, o lab 5 gera um clone por segundo.
- O lab 4 é dividido em 4a e 4b porque os scripts do menu têm timeout curto.
- API das regras: `cepRule.get/create/update/delete/resettimewindows`.

## Créditos e licença

- Os labs foram adaptados do workshop de CEP de **Kaspars Mednis** no Zabbix Summit 2026.
- O módulo [CEP Window Inspector](https://github.com/madKaspars/cep-window-inspector-for-zabbix) é de **Kaspars Mednis** (AGPL-3.0), um módulo educacional, não recomendado para produção. Este repositório não copia o módulo: o serviço `cep-window-inspector` do compose baixa o código do repositório dele, fixado no commit testado. Para a versão mais recente: `CWI_REF=main docker compose up -d`.
- Este projeto é distribuído sob a **GNU AGPL v3** (veja `LICENSE`).
