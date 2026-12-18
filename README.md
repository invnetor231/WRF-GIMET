# WRF GIMET 2KM • ICON

Portal de mapas, pós-processamento e sondagem vertical para uma rodada **WRF-ARW com espaçamento horizontal configurado em 2 km**, usando dados ICON como condição inicial/de contorno quando o operador fornecer esses arquivos.

> **Importante — o que este repositório entrega:** aplicação web pronta para Render, manifesto `manifest.json`, catálogo de produtos, geração dos overlays PNG e serviço de sondagem Skew‑T. Ele **não contém o código-fonte/executáveis do WRF, os arquivos GRIB do ICON nem uma rodada meteorológica pronta**. A integração ICON→WPS→WRF e a execução numérica precisam ocorrer em uma máquina de cálculo separada. Render hospeda o portal; não é adequado para executar uma simulação WRF de 2 km em escala regional/nacional.

## 1. Resolução e nome do modelo

- **Modelo que calcula a previsão:** WRF-ARW.
- **Grade do domínio WRF:** `DX = DY = 2000` metros, configurada no `namelist.input` usado pelo operador.
- **ICON:** fonte de análise/condições iniciais e de contorno, desde que os GRIBs escolhidos tenham a cobertura e as variáveis necessárias.
- **Horizonte:** até F+48 h. O portal publica todos os horários encontrados nos arquivos `wrfout`, até 48 horas.

O nome não significa que o ICON global tenha resolução de 2 km. O ICON global tem resolução muito mais grosseira, e o ICON-D2 de aproximadamente 2,2 km é um modelo regional europeu, não uma fonte de ICON-D2 para o Brasil. A grade de 2 km deste projeto é a grade do WRF, que pode ser inicializado/forçado por dados de outro modelo.

## 2. Produtos

O catálogo contém os produtos pedidos e alguns diagnósticos adicionais:

- **Radar simulado:** refletividade nativa (`REFL_10CM` no primeiro nível), composta, MAX COLUMN, Echo Top de 18/30/40/50 dBZ e VIL aproximado.
- **Tempo severo:** STP, SCP, EHI, SRH 0–1 km, SRH 0–3 km e cisalhamento 0–6 km.
- **Termodinâmica:** CAPE de superfície, MLCAPE, MUCAPE, CINH e LCL.
- **Precipitação:** acumulados móveis de 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22 e 24 horas, taxa horária e acumulado desde o início.
- **Granizo:** acumulação total e últimas 24 h, somente quando o arquivo tem uma variável de acumulação real, configurada por `--hail-variable`. O programa não converte `QGRAUP` em granizo acumulado.
- **Vento:** setores NW, NE, SE, SW, W, E, N e S; níveis de voo FL050, FL100, FL180, FL250, FL300 e FL350.
- **Atmosfera:** umidade específica, umidade relativa, água precipitável, ômega, temperatura a 2 m, ponto de orvalho e temperatura em 850/700/500/300 hPa.
- **Dinâmica adicional:** corrente ascendente/descendente máximas.
- **Sondagem:** Skew‑T Log‑P bruto com temperatura, ponto de orvalho, pressão, altura, velocidade e direção do vento.

Os produtos são publicados apenas quando o `wrfout` possui os campos necessários. Exemplo: refletividade precisa de `REFL_10CM` (ou `DBZ`); temperatura precisa de `T2`; precipitação precisa de `RAINC` e/ou `RAINNC`. Para calcular/gravar `REFL_10CM`, o WRF normalmente precisa de `do_radar_ref = 1` em `&physics`, desde que a opção de microfísica escolhida dê suporte a esse diagnóstico. Configure `history_interval = 60` em `&time_control` se quiser quadros horários. O catálogo no `manifest.json` lista `available`, número de quadros e justificativa.

STP, SCP e EHI são índices ambientais calculados a partir dos perfis do WRF; **não são probabilidades**. O STP publicado aqui é uma aproximação fixed-layer e deve ser tratado como diagnóstico experimental, não como alerta operacional isolado. CAPE/SRH são calculados com MetPy em pontos amostrados e interpolados para visualização; aumente a qualidade da grade de diagnóstico com `--diagnostic-stride 1` se houver memória e tempo de processamento suficientes.

## 3. Como publicar uma rodada real

Execute esta etapa na máquina que já tenha WRF compilado e tenha completado a integração ICON→WPS. A saída deve conter arquivos `wrfout_d01_*` com `Times`, coordenadas `XLAT/XLONG`, campos tridimensionais e saídas horárias até 48 h.

No diretório deste repositório:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/process_wrf.py \
  --input /caminho/para/wrfout \
  --max-hours 48 \
  --diagnostic-stride 8 \
  --sounding-stride 3 \
  --clean
```

Parâmetros:

- `--input`: um arquivo `wrfout_d01_*` ou diretório que contenha os arquivos.
- `--max-hours 48`: limite superior do processamento.
- `--diagnostic-stride 8`: calcula diagnósticos de CAPE/SRH/STP em uma amostra horizontal e interpola para a imagem. Use `1` para calcular todos os pontos, se a máquina suportar.
- `--sounding-stride 3`: guarda uma coluna Skew‑T a cada três pontos horizontais. O perfil do clique é o ponto amostrado mais próximo.
- `--hail-variable HAIL_ACCUM`: nome da variável de acumulação de granizo em mm. Só informe um campo que realmente represente acumulação de granizo.
- `--clean`: remove mapas e perfis antigos antes de publicar.

Atalho para uma máquina Linux que já tenha o WRF compilado e os `met_em.d01.*` preparados pelo WPS:

```bash
WRF_RUN_DIR=/caminho/WRF/run \
WRF_GIMET_REPO_DIR=/caminho/WRF-GIMET \
REAL_LAUNCHER="./real.exe" \
WRF_LAUNCHER="mpirun -np 8 ./wrf.exe" \
  /caminho/WRF-GIMET/scripts/run_wrf_cycle.sh
```

O script exige `namelist.input`, `real.exe`, `wrf.exe` e `met_em.d01.*` no diretório de execução. Ele não baixa o ICON nem substitui o WPS: a etapa ICON→WPS deve ter sido feita previamente.

Saídas geradas:

```text
manifest.json
maps/latest/<produto>_f000.png
maps/latest/<produto>_f001.png
...
soundings/latest/profile_f000.npz
soundings/latest/profile_f001.npz
...
```

O manifesto registra URL relativa de cada PNG, estatísticas do campo e a resolução real lida dos atributos `DX/DY` do `wrfout`; confira `resolution_verified` antes de afirmar que a grade é realmente 2 km. O intervalo real depende da frequência dos arquivos `wrfout`; se os dados chegarem a cada 3 h, o portal não inventará quadros horários intermediários.

## 4. Testar localmente

```bash
pip install -r requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8000
```

Abra `http://localhost:8000`. Endpoints:

- `/` — visualizador web responsivo.
- `/manifest.json` — manifesto consumível pelo CLOUDGOD.
- `/api/status` — estado da rodada e quantidade de produtos.
- `/api/sounding?lat=-23.5&lon=-46.6&hour=12` — perfil vertical mais próximo no F+12.
- `/maps/latest/...png` — overlays PNG.
- `/health` — health check do Render.

Ao clicar no mapa, a aplicação consulta `/api/sounding` e desenha o Skew‑T do horário selecionado. O painel identifica as coordenadas do ponto da grade usado. Isso é uma **sondagem modelada**, não uma radiossonda observada.

## 5. Deploy no Render

1. Envie o conteúdo deste ZIP para a branch `main` do repositório `invnetor231/WRF-GIMET`.
2. No Render, crie um **Blueprint** apontando para esse repositório; o arquivo `render.yaml` configura o serviço web Python.
3. Defina `CLOUDGOD_ORIGIN=https://cloudgod-gif-foto.onrender.com` se o domínio do CLOUDGOD mudar.
4. Publique uma rodada real pelo passo 3 e envie o novo `manifest.json`, `maps/latest/` e `soundings/latest/` para o artefato que o serviço Render irá servir.

O Render não mantém arquivos que sejam gerados fora do deploy. Para uma publicação simples, os mapas e o manifesto podem ser commitados no GitHub junto com o código; para rodadas grandes/contínuas, use armazenamento persistente/objeto externo e adapte `WRF_GIMET_ROOT` para esse volume. Não coloque arquivos NetCDF enormes ou credenciais no repositório.

O `render.yaml` configura a hospedagem, não agenda nem executa ciclos meteorológicos automaticamente. A rotina de cálculo precisa ser acionada em uma máquina WRF externa e publicar os artefatos atualizados.

## 6. Integração com CLOUDGOD

O manifesto raiz fica em `/manifest.json`. Depois do deploy, o CLOUDGOD pode consultar:

```text
https://SEU-SERVICO.onrender.com/manifest.json
```

Os campos essenciais são `name`, `model`, `horizontal_resolution_km`, `forecast_length_hours`, `run`, `bounds`, `forecast_hours` e `products[]`. Cada produto contém `id`, `name`, `unit`, `available`, `frames[]`, e cada quadro contém `hour`, `valid_time` e `url`.

Os perfis Skew‑T são servidos pela API do portal. Se o Skew‑T também for aberto dentro do CLOUDGOD, o CLOUDGOD deve chamar `https://SEU-SERVICO.onrender.com/api/sounding?lat=...&lon=...&hour=...` quando o usuário clicar no mapa. O CORS permite por padrão o domínio CLOUDGOD informado.

## 7. Verificação

```bash
python -m compileall -q server.py scripts
python scripts/validate_package.py
```

O workflow `.github/workflows/ci.yml` executa essas verificações em push e pull request.

## Fontes técnicas

- DWD ICON-D2: documentação do modelo regional europeu e horizonte de até 48 h: https://www.dwd.de/EN/ourservices/nwp_forecast_data/nwp_forecast_data.html
- ICON-D2 / grade de aproximadamente 2,2 km regional: https://github.com/open-meteo/open-meteo/blob/main/docs/downloading-datasets.md
- WRF Users' Guide — saída `REFL_10CM`, `do_radar_ref` e parâmetros de saída: https://www2.mmm.ucar.edu/wrf/site/documentation/users_guide/output.html
- WRF Namelist options — compatibilidade de `do_radar_ref`: https://www2.mmm.ucar.edu/wrf/users/wrf_users_guide/build/html/namelist_variables.html
- MetPy: https://unidata.github.io/MetPy/latest/
