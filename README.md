# Motiva · Sprint 2: encerrar a ordem de serviço de ponta a ponta

A Sprint 1 recebia o pedido de manutenção da via (e-mail, planilha ou voz), classificava com IA e
encaminhava à equipe certa. A Sprint 2 **fecha o ciclo**. Quando a equipe termina o serviço, ela manda a
**ficha de execução** (PDF do app, foto da ficha em papel ou relato por voz). A IA lê o documento, as regras
conferem a ficha contra o protocolo e propõem uma ação, e a IA redige o relatório e as mensagens. Depois disso
**o supervisor do CCO aprova**, e só então o protocolo é encerrado, o solicitante recebe a resposta e, se
ficou pendência, uma nova OS já sai roteada.

## Integrantes

| Nome | RM |
|---|---|
| Leonardo Melo | 567097 |
| Luna Oliveira | 564215 |
| Mario Antônio Oliveira (Scrum Master) | 567713 |
| Vinicius Augusto Silva | 566830 |

**Vídeo da demonstração:** <https://youtu.be/a3CJYBuc8R4>

## O que precisa funcionar e onde está

| Requisito da sprint | Onde | Como |
|---|---|---|
| Fluxo de ponta a ponta | `execucao.py` | Ficha → leitura → conferência → textos → fila → **aprovação** → ação final (status, e-mails, OS nova) |
| Regra de decisão | `regras_execucao.py` + `config/execucao.json` | 8 conferências definem a sugestão: **encerrar**, **OS complementar**, **devolver à equipe** ou **revisão manual** |
| Exceções tratadas | `regras_execucao.py`, `execucao.py` | km/rodovia divergente, serviço parcial ou com risco, fora do prazo, protocolo inexistente ou já encerrado, segunda ficha do mesmo protocolo, foto ilegível, ficha repetida, IA fora do ar |
| IA lendo documento de campo | `leitura.py` | A IA (Claude ou Gemini) lê o **PDF** (formulário ou texto) e a **foto** da ficha manuscrita por *tool use* com JSON Schema |
| IA gerando texto operacional | `redacao.py` | Relatório de encerramento, resposta ao solicitante, mensagem de devolução e descrição da OS complementar |
| Aprovação humana antes da ação final | `FluxoExecucao.decidir()` | Nada muda no registro e nada é enviado antes. Aprovador autorizado, justificativas obrigatórias, segregação de funções |
| Disparável pelo agente | `agente_voz.py` | `registrar_execucao_voz`, `enviar_ficha_execucao`, `listar_aprovacoes_pendentes`, `decidir_encerramento` |
| Disparável pela interface | `painel.py` | Painel web (só biblioteca padrão): enviar ficha, relato por voz, conferências, textos editáveis, aprovar/rejeitar, corrigir dados |
| Desenho do fluxo | [`docs/encerramento.md`](docs/encerramento.md) | Antes e depois, regras, exceções e controles |
| Estimativa de ganho | [`docs/ganho.md`](docs/ganho.md) + `python -m solicitacoes ganho` | ~27,6 min → ~2,7 min de operador por ficha (−90%) |

## Desenho do fluxo

<table>
  <tr><th width="42%">Antes (AS-IS)</th><th width="58%">Depois (TO-BE)</th></tr>
  <tr>
    <td valign="top"><img src="docs/encerramento-antes.png" alt="Encerramento antes" width="100%"></td>
    <td valign="top"><img src="docs/encerramento-depois.png" alt="Encerramento depois" width="100%"></td>
  </tr>
</table>

No diagrama de depois, verde é onde a IA e as regras atuam, azul é a decisão humana e vermelho são as
exceções. Regras, exceções e controles em detalhe: **[docs/encerramento.md](docs/encerramento.md)**.

### Regras de decisão (resumo)

| # | Conferência | Se falhar |
|---|---|---|
| 1–3 | Leitura confiável · protocolo existe · protocolo aberto e sem outra ficha na fila | Revisão manual no CCO |
| 4–6 | Campos obrigatórios e assinatura · local confere (folga 0,5 km) · datas coerentes | Devolver à equipe |
| 7 | Serviço concluído e sem risco remanescente | Encerrar com pendência + OS complementar |
| 8 | Dentro do prazo | Encerra, mas exige justificativa |

## Painel do supervisor

| Fila de aprovação | Uma ficha: documento, conferências, dados lidos |
|---|---|
| <img src="docs/painel-fila.png" width="100%"> | <img src="docs/painel-execucao.png" width="100%"> |

## Como rodar

Requer Python 3.10+.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # se for bloqueado: Set-ExecutionPolicy -Scope Process Bypass
pip install -r requirements.txt
$env:PYTHONPATH="src"
$env:PYTHONIOENCODING="utf-8"
# IA (opcional): GEMINI_API_KEY (camada gratuita) ou ANTHROPIC_API_KEY. Sem chave: regras e modelos de texto
$env:GEMINI_API_KEY = Read-Host "Chave do Gemini"
python -m solicitacoes demo2 --limpar  # protocolos da Sprint 1 + 6 fichas + 1 relato de voz na fila
python -m solicitacoes painel --abrir  # http://localhost:8000
```

**Linux ou macOS**

```bash
pip install -r requirements.txt
export PYTHONPATH=src
read -rs -p "Chave do Gemini: " GEMINI_API_KEY && export GEMINI_API_KEY   # opcional
python -m solicitacoes demo2 --limpar
python -m solicitacoes painel --abrir
```

O `demo2` abre os protocolos de exemplo da Sprint 1 como se tivessem chegado há 3 dias, para que prazos e
datas façam sentido, e gera as fichas de exemplo em `dados/exemplos_fichas/`:

| Ficha | Formato | Caminho no fluxo |
|---|---|---|
| `ficha_01_pavimento_ok.pdf` | formulário PDF | encerrar e responder à solicitante |
| `ficha_02_defensa_parcial.pdf` | formulário PDF | parcial com risco → OS complementar de prioridade alta |
| `ficha_03_iluminacao_km_errado.pdf` | formulário PDF | km 53 contra km 35 → devolver à equipe |
| `ficha_04_placa_relatorio.pdf` | PDF de texto livre | encerrar, 12 h fora do prazo → justificativa obrigatória |
| `ficha_05_rocada_foto.jpg` | foto de ficha manuscrita | com IA: lida e conferida; sem IA: revisão manual e o operador preenche |
| `ficha_06_protocolo_inexistente.pdf` | formulário PDF | protocolo não existe → revisão manual |

Use `demo2 --limpar --so-preparar` para deixar a fila vazia e enviar as fichas uma a uma pelo painel (foi
assim que o vídeo foi gravado).

### Comandos da Sprint 2

```bash
python -m solicitacoes fichas                         # processa dados/entrada/fichas (pasta monitorada)
python -m solicitacoes ficha caminho/ficha.pdf        # uma ficha (PDF, JPG/PNG ou TXT)
python -m solicitacoes execucao-voz "Terminei a limpeza da drenagem do protocolo 8, SP-075 km 18, serviço concluído, sem risco" --operador "Paulo Reis (Drenagem)"
python -m solicitacoes pendentes                      # fila de aprovação
python -m solicitacoes ver 1                          # conferências, sugestão e textos da EXE-AAAA-00001
python -m solicitacoes aprovar 1 --aprovador rafael
python -m solicitacoes aprovar 4 --aprovador rafael --comentario "equipe deslocada para acidente"
python -m solicitacoes aprovar 3 --aprovador rafael --acao encerrar --comentario "km 53 foi erro de digitação"
python -m solicitacoes rejeitar 6 --aprovador ana --comentario "ficha de outro contrato"
python -m solicitacoes corrigir 5 --aprovador rafael --protocolo 3 --rodovia SP-348 --km 45 --situacao concluido --fim "23/11/2026 15:30" --responsavel "Júlio Mendes" --servico-executado "Roçada" --assinada sim
python -m solicitacoes painel [--porta 8000] [--abrir]
python -m solicitacoes ganho                          # estimativa de ganho
python -m solicitacoes listar                         # registro de protocolos (status atualizado)
```

Saídas em `dados/`: `saida/encerramentos/*.txt` (relatórios aprovados), `saida/notificacoes/*.eml` (respostas
aos solicitantes, devoluções às equipes e a OS complementar), `saida/retornos/*.txt` (resposta para retorno
por telefone quando o solicitante não tem e-mail) e `documentos/` (cópia de cada ficha recebida).

## Uso da IA

1. **Leitura do documento de campo** (`leitura.py`). A IA recebe o arquivo original: PDF como bloco
   `document`, foto como bloco `image`, voz como texto. Junto vão os campos de formulário já extraídos. Ele é
   obrigado a responder pela ferramenta `registrar_execucao` (`tool_choice`), cujo JSON Schema define
   protocolo, local, serviço, situação (`concluido` | `parcial` | `nao_executado`), datas ISO, risco
   remanescente, assinatura, observações e **confiança**. O prompt proíbe inventar dados e manda baixar a
   confiança em caso de rasura. A confiança alimenta a regra 1.
2. **Redação dos textos** (`redacao.py`). Pela ferramenta `redigir_textos`, o modelo escreve o que a ação pede,
   usando só os dados conferidos. A resposta ao solicitante não cita nomes internos; a da OS complementar traz
   o marcador `{NOVO_PROTOCOLO}`, preenchido na hora da execução.
3. **Normalização e reserva.** Protocolos, rodovias, km (`102+300` → 102,3) e datas são padronizados depois
   da IA. Sem chave ou com a API fora, a leitura usa os campos do formulário PDF e expressões regulares, e os
   textos usam modelos. Foto sem IA **não é adivinhada**: vai para revisão manual. Os campos `metodo` e
   `metodo_redacao` registram o caminho usado.

**Qual IA é usada.** Com `ANTHROPIC_API_KEY`, o Claude (`claude-haiku-5-5`, variável `MOTIVA_LLM_MODEL`). Sem ela e
com `GEMINI_API_KEY`, o Gemini (`gemini-3.5-flash-lite`, variável `MOTIVA_GEMINI_MODEL`), pelo adaptador `gemini.py`,
que usa o mesmo prompt e o mesmo esquema. Sem nenhuma chave, regras e modelos de texto. O painel mostra qual está
ativa. Na camada gratuita do Gemini o provedor pode usar o conteúdo enviado: **só fichas fictícias** foram usadas.

### Teste com a IA real

Em 30/11/2026, com `gemini-3.5-flash-lite` na camada gratuita e as 6 fichas fictícias, uma execução de cada
(sem aprovar nada):

| Ficha | Leitura | Textos | Proposta | Tempo |
|---|---|---|---|---|
| 01 formulário PDF | IA | IA | encerrar | 3,0 s |
| 02 parcial com risco | IA | modelo (503) | OS complementar | 15,2 s |
| 03 km divergente | IA | IA | devolver à equipe | 9,4 s |
| 04 PDF de texto | IA | modelo (503) | encerrar, com justificativa do atraso | 9,6 s |
| 05 foto (ficha em papel simulada, fonte cursiva) | IA (95%) | IA | encerrar | 3,2 s |
| 06 protocolo inexistente | IA | IA | revisão manual | 3,4 s |

As 6 propostas foram as esperadas. Duas redações caíram no modelo de texto porque o Gemini respondeu 503
(sobrecarga); depois disso, o adaptador passou a tentar até 4 vezes. Na foto, a IA leu "300 m" onde está escrito
"300 m²": é o tipo de erro que o supervisor corrige antes de aprovar. Nesse teste a foto saiu com letra minúscula (faltava a fonte no Windows); o gerador foi
corrigido e, numa nova execução, a IA leu a foto inteira, com o "300 m²" (confiança 100%, 4,0 s). As fichas 01, 02, 03 e 06 são formulários, e a
IA também recebe os campos já extraídos do PDF. Seis fichas não medem acurácia; servem para mostrar o fluxo.

Na gravação do vídeo (30/11/2026), a IA leu e redigiu nas 5 execuções: foto, parcial com risco, km divergente,
atraso e relato por voz, com as propostas esperadas (2,7 a 5,6 s cada). O relato por voz foi proposto para
encerrar com justificativa, porque o protocolo estava fora do prazo. Duas fichas ficaram na fila, sem decisão.

## Aprovação humana e exceções

* A sugestão do sistema e os textos ficam na **fila de aprovação**. Status, e-mails e OS nova só acontecem
  em `decidir()`.
* Somente aprovadores de `config/execucao.json` decidem, e **quem assinou a ficha não aprova o próprio
  encerramento**.
* **Rejeitar** exige motivo. **Mudar a ação sugerida** exige justificativa e refaz os textos. **Fora do
  prazo** exige justificativa. **Revisão manual** exige escolher a ação ou corrigir os dados.
* **Corrigir dados lidos:** quando a leitura falha, o operador preenche os campos no painel (ou com
  `corrigir`) e o sistema roda as conferências de novo. A ficha continua aguardando aprovação.
* Tudo é registrado: aprovador, horário, justificativa, correções, arquivos gerados e o histórico do protocolo.

## Integração com o agente de voz

`FERRAMENTAS_AGENTE` agora tem 6 ferramentas (2 da Sprint 1 e 4 novas), todas despachadas por
`executar_ferramenta(nome, argumentos)`:

| Ferramenta | Quem usa | O que faz |
|---|---|---|
| `registrar_execucao_voz` | equipe de campo | Relato falado vira ficha e entra na fila |
| `enviar_ficha_execucao` | equipe de campo | PDF ou foto enviada pelo app durante a chamada |
| `listar_aprovacoes_pendentes` | supervisor | O que espera decisão, em frase para falar |
| `decidir_encerramento` | supervisor | Aprova ou rejeita por voz, com as mesmas travas do painel |

```json
{
  "ok": true, "id": "EXE-2026-00007", "protocolo": "MNT-2026-00011", "acao_proposta": "encerrar",
  "fala": "Registrei a execução do protocolo 11. O supervisor vai conferir e aprovar o encerramento."
}
```

## Estimativa de ganho

| | Manual | Automatizado |
|---|---:|---:|
| Tempo de operador por ficha | 27,6 min | 2,7 min |
| Por mês (40 fichas/dia, 22 dias) | 405 h | 40 h |

Redução de **~90%**, ou **~365 h/mês**: cerca de 2,8 operadores em tempo integral. A resposta ao solicitante
passa de "fim do turno ou dia seguinte" para "logo após a aprovação". As premissas são estimativas do grupo,
editáveis em `config/ganho.json`. Detalhes e como validar em **[docs/ganho.md](docs/ganho.md)**.

## Testes

```bash
python -m unittest discover -s tests
```

São 51 testes: os 13 da Sprint 1, 27 do encerramento e 11 do adaptador do Gemini (servidor local, sem rede). Os do encerramento cobrem a leitura de formulário, PDF de texto, foto e voz;
cada regra e exceção (inclusive segunda ficha do mesmo protocolo); nada executado antes da aprovação; cada ação final; aprovador não autorizado; segregação
de funções; justificativas obrigatórias; correção pelo operador; aprovação pelo agente de voz; IA com cliente
simulado (PDF como `document`, foto como `image`, falha caindo nas regras); aprovação pelo painel via HTTP; e
o cálculo do ganho.

## Estrutura

```
motiva-sprint2/
├── config/
│   ├── roteamento.json         # Sprint 1: equipes, prazos, limiar de confiança
│   ├── execucao.json           # Sprint 2: regras, aprovadores, justificativas
│   └── ganho.json              # premissas da estimativa de ganho
├── docs/
│   ├── encerramento.md         # fluxo antes/depois, regras, exceções, controles
│   ├── encerramento-antes.png / encerramento-depois.png
│   ├── ganho.md                # estimativa de ganho
│   ├── painel-*.png, ficha-exemplo-*.png|jpg   # telas e fichas de exemplo
│   └── processo.md, processo-*.png   # Sprint 1
├── src/solicitacoes/
│   ├── modelos.py              # + FichaExecucao, Execucao, ações e status
│   ├── documentos.py           # abre PDF (texto + formulário), foto, texto
│   ├── leitura.py              # IA lê a ficha (+ regras de reserva)
│   ├── regras_execucao.py      # 8 conferências → ação proposta
│   ├── gemini.py               # adaptador do Gemini (camada gratuita)
│   ├── redacao.py              # IA redige relatório e mensagens (+ modelos)
│   ├── execucao.py             # orquestra, fila de aprovação, ação final
│   ├── painel.py               # interface web do supervisor
│   ├── agente_voz.py           # + 4 ferramentas da Sprint 2
│   ├── ganho.py                # estimativa de ganho
│   ├── demo.py, exemplos_fichas.py   # dados de demonstração
│   ├── captura.py, ia.py, roteamento.py, pipeline.py, registro.py   # Sprint 1 (registro e pipeline estendidos)
│   └── __main__.py             # linha de comando
└── tests/
    ├── test_pipeline.py        # Sprint 1
    ├── test_execucao.py        # Sprint 2
    └── test_gemini.py          # Sprint 2: adaptador do Gemini
```

## Configuração

A Sprint 2 acrescenta `GEMINI_API_KEY` e `MOTIVA_GEMINI_MODEL`. As variáveis da Sprint 1 (`ANTHROPIC_API_KEY`, `MOTIVA_LLM_MODEL`, `MOTIVA_IMAP_*`, `MOTIVA_SMTP_*`,
`MOTIVA_PASTA_DADOS`, `MOTIVA_ROTEAMENTO`) continuam valendo. As novas são `MOTIVA_EXECUCAO` (outro arquivo de
regras) e `MOTIVA_GANHO` (outras premissas). Com SMTP configurado, as respostas e devoluções são enviadas de
verdade; sem ele, viram `.eml` em `dados/saida/notificacoes/`.

## Sprint 1 (base)

Continua funcionando igual: `python -m solicitacoes demo`, `ciclo`, `monitorar`, `listar`, `exportar`, `voz`,
`consultar`. Processo e regras da Sprint 1 em [docs/processo.md](docs/processo.md). Vídeo da Sprint 1:
[YouTube](https://youtu.be/Ln9rF6kdsDw). O `registro.py` ganhou as tabelas `execucoes` e `historico` (criadas
automaticamente em bancos antigos) e o `pipeline.processar()` aceita `ajustes`, usado pela OS complementar
para herdar categoria, local e prioridade.

## Limitações e próximos passos

* Aprovadores e autenticação são simples (lista no JSON, painel local sem login). Em produção, o login viria
  do diretório da empresa e a identificação por voz, do próprio agente.
* As premissas do ganho precisam ser validadas com tempos reais da operação.
* Avaliar a leitura da IA com fichas reais (acurácia por campo, taxa de revisão manual) e ajustar o limiar.
* Integrar o status ao sistema de chamados da Motiva no lugar do SQLite local (só muda `registro.py`).

---
Dados de exemplo são fictícios. Os e-mails `@exemplo-motiva.com.br` são marcadores para substituir.
