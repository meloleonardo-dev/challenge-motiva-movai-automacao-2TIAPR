# Processo de negócio: solicitação de manutenção da via

**Tipo de solicitação escolhido:** pedido de manutenção corretiva da rodovia (buraco, placa, defensa,
drenagem, iluminação, roçada/poda). Ele chega de usuários, prefeituras, polícia rodoviária, ouvidoria e
das próprias equipes de inspeção. Por isso vem misturado em e-mails e planilhas, e cada pedido precisa
chegar rápido à equipe certa.

## Atores

| Ator | Papel |
|---|---|
| Solicitante | Usuário da via, órgão público, inspetor ou equipe de campo |
| Operador do CCO | Hoje lê, classifica, registra e repassa manualmente; no novo processo só confere os casos duvidosos |
| Equipe responsável | Pavimento, Sinalização, Dispositivos de Segurança, Drenagem, Iluminação ou Conservação Verde |
| Automação (novo) | Captura, interpreta com IA, registra e encaminha |

## Antes (AS-IS)

![Processo antes da automação (AS-IS)](processo-antes.png)

<details>
<summary>Código do diagrama (Mermaid)</summary>

```mermaid
flowchart TD
    A([Solicitante envia pedido]) --> B{Canal}
    B -->|E-mail| C[Caixa compartilhada]
    B -->|Planilha| D[Planilha anexada ou salva na rede]
    C --> E[Operador do CCO abre e lê<br/>quando tem tempo]
    D --> E
    E --> F[Interpreta o texto e decide<br/>categoria e urgência]
    F --> G{Tem rodovia, km<br/>e sentido?}
    G -->|Não| H[Responde pedindo dados<br/>e aguarda retorno]
    H --> E
    G -->|Sim| I[Digita o registro<br/>na planilha de controle]
    I --> J[Consulta quem é o responsável]
    J --> K[Escreve e-mail ou liga<br/>para a equipe]
    K --> L([Equipe recebe o pedido])

    classDef dor fill:#fde2e2,stroke:#c0392b,color:#000;
    class E,F,I,J,K dor;
```

</details>

**Problemas observados** (etapas em vermelho):

- Tudo depende de uma pessoa lendo a caixa de entrada. Fora do horário ou em pico, os pedidos ficam parados.
- A classificação e a urgência variam de operador para operador. Um buraco perigoso pode esperar atrás de um pedido de roçada.
- O mesmo dado é digitado de novo, o que gera erros de km e rodovia e registros duplicados.
- Não há protocolo nem prazo, então o solicitante não sabe se o pedido foi recebido.
- Planilhas com muitas linhas são repassadas inteiras ou ficam esquecidas.

## Depois (TO-BE)

![Processo depois da automação (TO-BE)](processo-depois.png)

<details>
<summary>Código do diagrama (Mermaid)</summary>

```mermaid
flowchart TD
    A([Solicitante envia pedido]) --> B{Canal}
    B -->|E-mail| C[Captura automática<br/>IMAP / pasta .eml]
    B -->|Planilha CSV/XLSX| D[Captura automática<br/>pasta monitorada]
    B -->|Voz - próximas sprints| V[Agente de voz chama<br/>registrar_solicitacao_voz]
    C -->|anexo .csv/.xlsx| D
    C --> X{Já processada?}
    D -->|uma entrada por linha| X
    V --> X
    X -->|Sim| Z([Ignora duplicada])
    X -->|Não| IA[IA interpreta o texto<br/>categoria, prioridade, rodovia, km,<br/>sentido, contato, risco, confiança]
    IA --> R[(Registro estruturado<br/>SQLite + protocolo MNT-AAAA-NNNNN)]
    R --> Q{Confiança ≥ 0,6<br/>e categoria conhecida?}
    Q -->|Sim| E[Encaminha à equipe da categoria<br/>com prazo pela prioridade]
    Q -->|Não| T[Triagem manual no CCO]
    E --> P{Prioridade alta?}
    P -->|Sim| CC[Cópia para o plantão do CCO]
    P -->|Não| F([Equipe recebe e-mail padronizado])
    CC --> F
    T --> F2([Operador confere e reencaminha])

    classDef ia fill:#dff3e4,stroke:#1e8449,color:#000;
    class IA,Q ia;
```

</details>

**O que muda:**

| | Antes | Depois |
|---|---|---|
| Tempo até a equipe saber | horas a dias, dependendo do operador | segundos após a captura |
| Classificação | manual e variável | IA com critérios fixos e confiança registrada |
| Dados do registro | redigitados | extraídos e padronizados (ex.: "km 102+300" vira 102.3) |
| Duplicidade | comum | bloqueada pela chave de origem |
| Rastreabilidade | planilha solta | protocolo, prazo, canal, texto original e método da IA em cada registro |
| Papel do operador | fazer tudo | revisar só o que a IA marcou como duvidoso |
| Dados faltantes | troca de e-mails | listados no registro; o agente de voz pergunta na hora |

## Regras de negócio implementadas

1. **Prioridade:** *alta* quando há risco à segurança (obstáculo na pista, defensa rompida, alagamento,
   falta de luz em trevo ou curva); *média* para dano que piora com o tempo; *baixa* para conservação de rotina.
2. **Prazo** (configurável): alta 4 h, média 48 h, baixa 7 dias.
3. **Triagem manual:** confiança da IA abaixo de 0,6 ou categoria "outros".
4. **Cópia ao plantão do CCO** em toda prioridade alta.
5. **Nada se perde:** a solicitação é gravada *antes* do envio. Se o envio falhar, ela continua no registro com status `registrada`.
