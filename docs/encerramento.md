# Sprint 2 · Encerramento da ordem de serviço

**Tarefa de campo escolhida:** fechar a ordem de serviço quando a equipe termina um reparo. É a continuação
direta da Sprint 1: lá o pedido de manutenção era recebido, classificado e encaminhado à equipe; aqui a equipe
devolve a **ficha de execução** e o ciclo se fecha com o protocolo encerrado, o solicitante respondido e, se
sobrou algo por fazer, uma nova OS já roteada.

## Atores

| Ator | Papel no novo fluxo |
|---|---|
| Equipe de campo (encarregado) | Envia a ficha: PDF do app, foto da ficha em papel ou relato por voz ao agente |
| Agente de voz | Recebe o relato ou a ficha e dispara o fluxo (`registrar_execucao_voz`, `enviar_ficha_execucao`) |
| Automação + IA | Lê o documento, confere com o protocolo, propõe a ação e redige os textos |
| Supervisor do CCO | **Aprova, muda a ação ou rejeita.** Corrige dados quando a leitura falha. Nada é executado sem ele |
| Solicitante | Recebe a resposta de encerramento |

## Antes (AS-IS)

![Encerramento antes da automação](encerramento-antes.png)

<details><summary>Código do diagrama (Mermaid)</summary>

```mermaid
flowchart TD
    A([Equipe termina o serviço]) --> B[Manda foto da ficha por<br/>WhatsApp ou entrega o papel]
    B --> C[Operador do CCO acha a ficha<br/>e procura o protocolo na planilha]
    C --> D[Confere local, datas e assinatura<br/>de cabeça ou no mapa]
    D --> E{Está tudo certo?}
    E -->|Não| F[Liga ou manda mensagem<br/>para a equipe e espera]
    F --> C
    E -->|Sim| G[Digita a execução e<br/>muda o status]
    G --> H[Escreve o relatório<br/>de encerramento]
    H --> I{Serviço ficou<br/>pendente?}
    I -->|Sim| J[Abre nova OS à mão]
    I -->|Não| K[Responde ao solicitante<br/>quando sobra tempo]
    J --> K
    K --> L([Protocolo encerrado])

    classDef dor fill:#fde2e2,stroke:#c0392b,color:#000;
    class C,D,F,G,H,J,K dor;
```
</details>

**Problemas observados** (etapas em vermelho): a ficha chega por canais soltos (WhatsApp, papel) e precisa ser
casada à mão com o protocolo; a conferência de km, datas e assinatura depende da atenção de quem está de turno;
o relatório e a resposta ao solicitante são escritos do zero e costumam ficar para depois; uma pendência no
local (por exemplo, defensa só isolada com cones) depende de alguém lembrar de abrir uma nova OS.

## Depois (TO-BE)

![Encerramento depois da automação](encerramento-depois.png)

<details><summary>Código do diagrama (Mermaid)</summary>

```mermaid
flowchart TD
    A([Equipe termina o serviço]) --> B{Como envia a ficha?}
    B -->|PDF do app / formulário| C[Pasta monitorada<br/>ou painel web]
    B -->|Foto da ficha em papel| C
    B -->|Fala com o agente de voz| V[registrar_execucao_voz]
    C --> D{Ficha já recebida?}
    V --> D
    D -->|Sim| Z([Ignora: ficha repetida])
    D -->|Não| IA1[IA lê o documento<br/>protocolo, local, serviço, situação,<br/>datas, risco, assinatura, confiança]
    IA1 --> R{Regras de conferência}
    R -->|leitura ruim, protocolo inexistente<br/>ou já encerrado| RM[Revisão manual no CCO]
    R -->|campo faltando, km/rodovia<br/>não confere, datas incoerentes| DV[Propor: devolver à equipe]
    R -->|parcial ou risco remanescente| OS[Propor: encerrar com pendência<br/>+ OS complementar]
    R -->|tudo confere| EN[Propor: encerrar]
    RM --> IA2
    DV --> IA2
    OS --> IA2
    EN --> IA2[IA redige relatório,<br/>resposta ao solicitante<br/>e mensagem à equipe]
    IA2 --> F[(Fila de aprovação)]
    F --> H{Supervisor decide<br/>painel, CLI ou voz}
    H -->|corrige dados lidos| R
    H -->|rejeita com motivo| X([Nada é executado])
    H -->|aprova ou muda a ação<br/>com justificativa| AF[Ação final]
    AF --> E1[Protocolo encerrado<br/>+ e-mail ao solicitante]
    AF --> E2[Protocolo com pendência<br/>+ nova OS roteada à equipe]
    AF --> E3[Ficha devolvida<br/>+ e-mail à equipe]

    classDef ia fill:#dff3e4,stroke:#1e8449,color:#000;
    classDef humano fill:#e3eefa,stroke:#0b3d6b,color:#000;
    classDef exc fill:#fde2e2,stroke:#c0392b,color:#000;
    class IA1,IA2,R ia;
    class H,F humano;
    class RM,DV,X,Z exc;
```
</details>

Verde: onde a IA e as regras atuam. Azul: decisão humana. Vermelho: exceções.

## Regras de decisão

As conferências rodam nesta ordem (`src/solicitacoes/regras_execucao.py`, parâmetros em `config/execucao.json`):

| # | Conferência | Se falhar, o sistema propõe |
|---|---|---|
| 1 | Leitura confiável (confiança ≥ 60%) | Revisão manual no CCO |
| 2 | Protocolo existe no registro | Revisão manual no CCO |
| 3 | Protocolo ainda está aberto e sem outra ficha dele na fila | Revisão manual no CCO |
| 4 | Campos obrigatórios preenchidos e ficha assinada | Devolver à equipe |
| 5 | Rodovia igual e km dentro da folga de 0,5 km | Devolver à equipe |
| 6 | Datas coerentes (término após a abertura, não no futuro, início antes do término) | Devolver à equipe |
| 7 | Serviço concluído e sem risco remanescente | Encerrar com pendência e abrir OS complementar (prioridade alta se há risco) |
| 8 | Término dentro do prazo do protocolo | Encerrar, mas a aprovação **exige justificativa** do atraso |

Se tudo passa: **encerrar o protocolo e responder ao solicitante**.

## Exceções tratadas

| Exceção | Como é tratada |
|---|---|
| Foto sem leitura (IA indisponível) ou leitura com baixa confiança | Vai para revisão manual; o operador lê o documento no painel, preenche os campos e o sistema confere de novo |
| Protocolo inexistente, ilegível ou já encerrado | Revisão manual; o operador corrige o protocolo ou rejeita |
| Km, rodovia ou datas que não batem | Propõe devolver à equipe com a lista do que corrigir; o protocolo continua aberto |
| Serviço parcial ou com risco no local | Propõe OS complementar, que herda categoria e local e já é roteada pela automação da Sprint 1 |
| Concluído fora do prazo | Encerra só com justificativa registrada |
| Mesma ficha enviada duas vezes | Ignorada (impressão digital do conteúdo ou id da chamada) |
| Segunda ficha do mesmo protocolo enquanto a primeira espera aprovação | Revisão manual, apontando a ficha que já está na fila |
| Documento corrompido ou formato não aceito | Registrado no log; não trava a fila |
| API da IA fora do ar | Leitura por campos de formulário e regras; textos por modelos. O campo `metodo` registra o caminho usado |

## Controles da aprovação humana

* Nenhuma ação final (mudar status, enviar e-mail, abrir OS) acontece antes de `decidir()`.
* Só aprovadores cadastrados em `config/execucao.json` podem decidir.
* Quem assinou a ficha não aprova o próprio encerramento.
* Rejeitar exige motivo. Trocar a ação sugerida exige justificativa, e os textos são refeitos para a nova ação.
* Ficha em revisão manual não pode ser "aprovada" sem que se escolha a ação.
* Cada decisão é registrada com aprovador, data, comentário, correções feitas e arquivos gerados, além do
  histórico do protocolo (tabela `historico`).

## Onde a IA atua

1. **Leitura do documento de campo** (`leitura.py`): a IA (Claude ou Gemini) recebe o PDF (bloco `document`) ou a foto
   (bloco `image`) e devolve os campos por *tool use* com JSON Schema fixo. Lê formulário digital, PDF de texto,
   ficha escaneada e ficha manuscrita. O prompt proíbe inventar dados e pede para baixar a confiança quando há
   rasura ou campo ilegível. A confiança é usada pela regra 1.
2. **Geração de texto operacional** (`redacao.py`): relatório de encerramento, resposta ao solicitante,
   mensagem de devolução à equipe e descrição da OS complementar, só com os dados conferidos. O supervisor
   pode editar tudo antes de aprovar.
