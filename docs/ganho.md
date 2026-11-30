# Estimativa de ganho em relação ao processo manual

> As premissas de tempo são **estimativas do grupo**, não medições na Motiva. Ficam em `config/ganho.json`
> e podem ser trocadas por números reais. O comando `python -m solicitacoes ganho` refaz a conta.
> Para validar, a sugestão é cronometrar cerca de 20 encerramentos reais no processo atual.

## Premissas

| Parâmetro | Valor |
|---|---|
| Fichas encerradas por dia | 40 |
| Dias úteis por mês | 22 |
| Fichas com alguma exceção (devolução, pendência, atraso, leitura ruim) | 30% |
| Horas produtivas de um operador por dia | 6 |

## Tempo de operador por ficha

| Etapa | Manual | Automatizado |
|---|---:|---:|
| Receber a ficha e localizar o protocolo | 3,0 min | sistema |
| Conferir local, datas, assinatura e prazo | 4,0 min | sistema |
| Digitar a execução e atualizar o status | 5,0 min | sistema |
| Redigir o relatório de encerramento | 8,0 min | IA |
| Responder ao solicitante | 4,0 min | IA |
| Supervisor lê a sugestão e aprova | – | 1,5 min |
| Tratar exceção (12 min manual × 30%; 4 min automatizado × 30%) | 3,6 min | 1,2 min |
| **Total por ficha** | **27,6 min** | **2,7 min** |

## Resultado

| | Manual | Automatizado |
|---|---:|---:|
| Por dia (40 fichas) | 18,4 h | 1,8 h |
| Por mês (22 dias úteis) | 405 h | 40 h |

* **Redução de cerca de 90% no tempo de operador** no encerramento: em torno de **365 h por mês**, o
  equivalente a **2,8 operadores** em tempo integral que podem ir para a supervisão da via.
* **Tempo até o solicitante ter resposta:** no processo manual, a resposta costuma ficar para o fim do turno
  ou para o dia seguinte. No automatizado, a ficha é lida e conferida em segundos e a resposta sai assim que o
  supervisor aprova.
* **Qualidade e segurança:** toda ficha passa pelas mesmas 8 conferências. Uma pendência com risco no local
  vira OS complementar de prioridade alta no ato da aprovação, sem depender de alguém lembrar. Cada decisão
  fica registrada com autor, data e justificativa.

## Medido no protótipo

Com as fichas da demo, o processamento automático (leitura, conferências e textos) leva menos de 0,1 s por
ficha no modo sem IA. Com a API da IA (Claude ou Gemini), cada ficha faz duas chamadas (leitura e redação), que
levaram de 3 a 15 s no teste com o Gemini (incluindo novas tentativas por sobrecarga). Nos dois casos o tempo é desprezível diante dos minutos de trabalho manual. O comando
`ganho` mostra o tempo médio medido na sua base.

A taxa de exceção da demo (cerca de 70%) não serve como premissa: as fichas de exemplo foram montadas de
propósito para passar por todas as exceções.
