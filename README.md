# Fut Scores

Uma versão independente, em Python e SQLite, do bolão semanal de futebol.
Inclui cadastro e login, palpites por partida, classificação com comparação,
histórico e um painel administrativo para gerenciar times e escudos, participantes,
rodadas, partidas, resultados e pagamentos. Palpites de outros participantes só
são enviados ao navegador depois do início da respectiva partida. Não precisa
instalar dependências externas.

Nos jogos, o status indica quando os palpites estão abertos, quando a partida está
ao vivo desde o horário de início até o administrador salvar o resultado final.
Os cartões destacam cada estado com uma borda colorida.
Se uma partida não puder ser realizada, o administrador pode anulá-la no painel.
O jogo e os palpites são preservados para consulta, mas não aceita novos palpites
nem conta pontos ou placares exatos. Partidas anuladas não impedem o encerramento
quando todos os jogos restantes tiverem resultado; o prazo de pagamento passa a
ser o início do primeiro jogo não anulado.

Também é possível publicar na Vercel usando PostgreSQL externo. O modo local
continua usando SQLite; em produção, configure `DATABASE_URL` para apontar para
um PostgreSQL persistente.

No painel, o administrador pode incluir, renomear e excluir times, além de
fornecer um endereço HTTP/HTTPS para a imagem do escudo. Se um time for excluído,
ele deixa de ser oferecido em novos cadastros e partidas; nomes já associados a
perfis e registros antigos são preservados. O administrador também pode bloquear,
desbloquear ou excluir participantes. Excluir um participante remove suas sessões,
palpites e pagamentos. Excluir uma rodada remove também suas partidas, palpites e
pagamentos.

O administrador também pode cadastrar, renomear e excluir torneios e associá-los
às partidas. O torneio aparece abaixo da data e do horário do jogo para os
participantes. Partidas existentes permanecem sem torneio até serem atualizadas;
excluir um torneio remove apenas a associação, sem apagar partidas ou palpites.
O painel de resultados mostra os escudos dos times e campos de placar em destaque.

Participantes podem informar telefone e chave Pix no cadastro ou editar esses
dados na área de palpites. Ambos são opcionais e só são exibidos no painel
administrativo para os campeões de rodadas encerradas; não aparecem para outros
participantes. O telefone recebe a máscara brasileira ao digitar, como
`(85) 98870-9060`.

Os palpites são salvos automaticamente jogo a jogo assim que os dois placares
forem preenchidos; não é necessário completar todos os jogos para salvar. A tela
mostra o progresso dos palpites da rodada e o estado de salvamento de cada jogo.
O usuário pode corrigir um palpite até o horário de início daquela partida; após
o início, o jogo fica bloqueado. A classificação considera somente os resultados
e pagamentos elegíveis da rodada exibida, sem acumular pontos de rodadas anteriores.
O histórico mantém a classificação e o prêmio próprios de cada rodada encerrada;
exibe inicialmente as cinco rodadas mais recentes e permite pesquisar as demais
pelo nome ou período. A classificação abre sempre na rodada atual e permite
selecionar rodadas passadas. O ícone de olho compara os palpites do participante
e do jogador selecionado; na rodada atual, os palpites só aparecem após o início
de cada partida, enquanto nas rodadas encerradas os palpites e resultados ficam
disponíveis para consulta.
Quando o resultado oficial for informado, cada partida mostra o placar final, os
pontos conquistados e os critérios pontuados no palpite.

As rodadas criadas a partir da nova regra usam pontuação acumulada por critérios:
3 pontos por acertar vitória ou empate, 2 por acertar os gols do mandante, 2
pelos gols do visitante e 3 pela diferença de gols. Um palpite correto no
resultado que menos de 10% dos demais palpites elegíveis previram recebe mais 5
pontos. O cálculo considera somente os outros participantes elegíveis e exclui
o palpite da própria pessoa: por exemplo, 1 acerto entre 12 outros participantes
é 8,3% e se qualifica se o resultado estiver correto. Sem outros palpites
elegíveis não há bônus de azarão. Cada participante escolhe um único jogo para
dobrar todos os pontos, inclusive o bônus. A escolha
pode ser alterada enquanto a partida escolhida não começar, mesmo que outros
jogos da rodada já tenham começado; após o início do jogo escolhido, ela fica
travada. O 2× só é aplicado ao cálculo quando o resultado oficial dessa partida
é informado. Marcar um jogo como final da competição não escolhe o bônus
automaticamente. Para esses cálculos, vale
o placar ao fim dos 90 minutos (ou 120 minutos com prorrogação): gols de uma
disputa de pênaltis não entram e o resultado conta como empate. Rodadas antigas
e seus resultados continuam usando a regra anterior; somente novas rodadas
adotam esta pontuação.

Na classificação, a ordem de desempate é: mais pontos, mais placares exatos e,
por fim, mais resultados corretos (vitória, empate ou derrota). Se todos esses
critérios forem iguais, os participantes compartilham a posição e o prêmio. A
tabela destaca os três primeiros com medalhas e mostra setas de subida ou descida
após o resultado mais recente.

Nos bolões semanais, 10% do valor arrecadado em cada rodada é destinado ao
administrador. O valor restante é distribuído conforme os percentuais por posição
configurados no painel; os percentuais somam 100% e ficam registrados na rodada
quando ela é criada.

Também é possível criar um campeonato por temporada, definir o número de rodadas,
a inscrição única por pessoa (R$ 50 por padrão) e os percentuais de premiação.
O participante solicita a entrada; o administrador confere o pagamento e confirma
a inscrição. Apenas participantes confirmados veem jogos e classificação do
campeonato. A inscrição vale para todas as rodadas, sem novas cobranças por
rodada. O administrador associa as rodadas ao campeonato em ordem.
Na área de palpites, participantes podem deslizar entre todas as rodadas da
temporada; a rodada ativa mais antiga fica marcada como atual até ser encerrada,
sem impedir a consulta de rodadas passadas ou os palpites nas próximas. No painel
administrativo, filtre por campeonato para localizar e gerenciar qualquer rodada
da liga.

Ao final, 10% do total arrecadado com inscrições confirmadas é destinado ao
administrador. Os 90% restantes formam o prêmio líquido, dividido conforme os
percentuais configurados (60% / 30% / 10% por padrão). A classificação geral
soma os pontos de toda a temporada; o prêmio é calculado e pago somente depois
que todas as rodadas e resultados estiverem completos. A administração mostra
os impedimentos para encerrar a temporada. Um campeonato só pode ser excluído
antes de receber solicitações ou ter rodadas cadastradas. O bolão semanal continua
independente e visível a todos, mesmo quando há um campeonato ativo.

O painel administrativo mantém um histórico das alterações de rodadas, partidas,
resultados, pagamentos, prêmios e cadastros, com administrador e data. Dentro do
site, avisos temporários lembram o participante de jogos que começam nas próximas
24 horas e ainda não têm palpite; desaparecem automaticamente e não ocupam a
tela permanentemente. Os resultados finais continuam disponíveis na área da
rodada, sem gerar notificações.

No celular, a navegação principal fica fixa na parte inferior com ícones para
palpites, classificação, histórico e, para administradores, administração. As listas
administrativas de times e participantes podem ser pesquisadas e paginadas.

Ao encerrar uma rodada com resultado oficial em todas as partidas, cada jogador vê
um aviso com o(s) campeão(ões), a pontuação, os palpites exatos e a comparação jogo
a jogo com seus próprios palpites. Os mesmos critérios de desempate da classificação
definem o(s) campeão(ões); somente participantes empatados também em placares exatos
e resultados corretos dividem o prêmio. Eventuais centavos restantes são atribuídos
em ordem alfabética. Palpites de placar exato são destacados em verde. Cada campeão
recebe um código de confirmação no aviso da rodada; o administrador pode conferir
o mesmo código no painel da rodada antes de validar a entrega do prêmio.

No bolão semanal, o pagamento deve ser confirmado pelo administrador antes do início da primeira
partida válida (não anulada) da rodada. O painel administrativo sinaliza quem já palpitou sem pagar e
quantos palpites registrou; ao fim do prazo, essas pessoas ficam fora da
classificação, da disputa pelo prêmio e da comparação pública de palpites, e
também não podem enviar novos palpites em nenhum jogo dessa rodada. Ainda podem
acompanhar os jogos e a classificação. A lista de participantes elegíveis é
exibida aos jogadores; solicitações e pagamentos de campeonatos ficam restritos
ao painel administrativo.

Na administração, configure a chave Pix do bolão e envie o QR Code estático sem
valor predefinido gerado pelo banco (PNG, JPG ou WebP, até 500 KB). No bolão
semanal, os jogadores verão o QR Code e o valor da rodada; em campeonatos, a
inscrição é paga uma única vez. O site não se conecta ao banco: o administrador
deve conferir cada transferência e confirmar o pagamento manualmente no painel.

O painel administrativo apresenta a arrecadação confirmada por rodada e um
relatório de prêmios calculados e efetivamente entregues. Marcar um campeão como
pago registra a entrega confirmada pelo administrador; o histórico do bolão
mostra, para todos os jogadores, quanto foi entregue em cada rodada e o total
acumulado. O valor calculado do prêmio não é considerado pago até essa
confirmação. O painel começa com um resumo verde da rodada selecionada, incluindo
partidas, resultados registrados e participantes com pagamento confirmado; a
navegação de palpites do jogador não é exibida para o administrador.

Os escudos externos precisam ser configurados pelo administrador no catálogo de
times; sem uma URL de imagem válida, a interface mantém o escudo estilizado de
fallback. A área superior da conta do jogador fica verde quando o pagamento da
rodada atual está confirmado. Ela mostra a contribuição individual e o total
arrecadado na rodada, calculado pelo valor da inscrição multiplicado pelo número
de pagamentos confirmados elegíveis.

## Executar

```powershell
python app.py
```

Abra <http://127.0.0.1:8000>. O banco é criado automaticamente em
`data/futscores.sqlite3`.

Conta de demonstração:

- E-mail: `torcedor@futscores.com`
- Senha: `torcida123`

Conta de administrador local:

- E-mail: `admin@futscores.com`
- Senha: `admin123`

O admin entra pela mesma tela de login e é encaminhado ao painel de
administração. Para definir credenciais próprias, configure `FUTSCORES_ADMIN_EMAIL`
e `FUTSCORES_ADMIN_PASSWORD` antes de iniciar; elas também atualizam a conta
admin já provisionada. A senha padrão é apenas para desenvolvimento local:
ao expor o servidor na rede, é obrigatório configurar `FUTSCORES_ADMIN_PASSWORD`.

```powershell
$env:FUTSCORES_ADMIN_EMAIL = "admin@seudominio.com"
$env:FUTSCORES_ADMIN_PASSWORD = "uma-senha-forte"
python app.py
```

Para executar os testes:

```powershell
python -m unittest discover -s tests
```

Defina `PORT` para escolher outra porta. Para permitir acesso pela rede local,
defina `FUTSCORES_HOST=0.0.0.0`.

## Publicar na Vercel

1. Crie um PostgreSQL gerenciado, por exemplo pelo Marketplace da Vercel
   (Neon/Supabase), e use a URL de conexão com pool quando o provedor oferecer
   uma. A aplicação não usa o SQLite local quando `DATABASE_URL` está definido.
2. Antes de publicar ou abrir o site, importe o SQLite local para o banco remoto
   vazio. No PowerShell, carregue a URL sem gravá-la no histórico do shell e
   rode a conferência, que só lê o arquivo local:

   ```powershell
   $secureUrl = Read-Host "URL do PostgreSQL de destino" -AsSecureString
   $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureUrl)
   $env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
   [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
   Remove-Variable secureUrl, pointer
   python .\scripts\import_sqlite.py
   ```

   Confira as contagens. Para importar, mantenha a variável no mesmo terminal e
   execute:

   ```powershell
   python .\scripts\import_sqlite.py --apply
   Remove-Item Env:DATABASE_URL
   ```

   A importação cria o esquema no destino e não altera nem apaga
   `data/futscores.sqlite3`. Se a primeira requisição já inicializou o app no
   PostgreSQL, o importador remove apenas a conta admin e os times padrão quando
   confirma que o banco contém exclusivamente esse bootstrap intacto; qualquer
   outro dado faz a importação abortar. Os tokens de sessão não são migrados por
   segurança; todos os usuários farão login novamente após a migração.
3. Importe este projeto na Vercel. Mantenha `vercel.json` como arquivo de
   configuração e defina o diretório raiz do projeto como a pasta que contém
   `app.py`, `api/`, `static/` e `templates/`.
4. Nas variáveis de ambiente do projeto Vercel, adicione `DATABASE_URL`,
   `FUTSCORES_ADMIN_EMAIL` e `FUTSCORES_ADMIN_PASSWORD`. Use uma senha de
   administrador forte, com pelo menos oito caracteres, e habilite as variáveis
   para Production (e Preview, se também for testar em previews). Cadastre esses
   valores diretamente no painel da Vercel; não os coloque no código, no Git ou
   nesta conversa.
5. Faça o deploy. A primeira requisição inicializa/verifica o esquema. O login
   administrativo configurado atualiza a conta de administrador importada.
   A conta de demonstração de jogador (`torcedor@futscores.com`) existe apenas
   no SQLite local; no PostgreSQL, cada participante deve criar seu perfil pelo
   formulário do site.

O runtime da Vercel precisa de rede até o PostgreSQL; o arquivo SQLite do
computador não é enviado nem usado em produção. A dependência PostgreSQL está
declarada em `requirements.txt`. Se `DATABASE_URL` não estiver configurada no
runtime da Vercel, o app interrompe a inicialização em vez de usar um SQLite
temporário.

### Reimportar dados

O script de importação foi pensado para uma carga inicial em banco vazio. Ele
preserva IDs, cadastros, times, rodadas, partidas, palpites, pagamentos e
histórico de prêmios, mas não migra tokens de sessão; não é uma sincronização
contínua. Para migrar alterações posteriores, faça um backup e prepare uma
migração específica antes de executar novamente.
