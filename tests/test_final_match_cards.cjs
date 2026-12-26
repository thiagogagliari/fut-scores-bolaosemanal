const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict"), path = require("node:path");
const fakeApp = {querySelectorAll(){return []},querySelector(){return null}};
const ctx = vm.createContext({document:{querySelector:()=>fakeApp,addEventListener(){}},window:{addEventListener(){},clearInterval(){}},assert,console});
vm.runInContext(fs.readFileSync(path.resolve(__dirname,"../static/app.js"),"utf8").replace(/\nstart\(\);\s*$/,""),ctx);
vm.runInContext(`
  state.user = {id:1,role:"player"};
  state.teams = [];
  state.data = {walletBalanceCents:1000, round:{status:"active",eligible:true,paymentPaid:true,paymentOpen:true,picksLocked:false,boostLocked:true,scoringVersion:2,prizeCents:1000,matches:[]}};
  const base = {id:1, home:"Hull City",away:"Liverpool",tournament:"INGLATERRA - PREMIER LEAGUE",startsAt:"2026-12-26T17:30:00Z",started:true,live:false,cancelled:false,homeResult:1,awayResult:1,pick:[1,2],pickBoosted:false,pickPoints:2,pickBreakdown:[{label:"Gols do mandante",points:2}],otherPicks:[]};
  const exact = {...base,id:2,home:"Newcastle",away:"Manchester City",homeResult:1,awayResult:2,pickBoosted:true,pickPoints:20,pickBreakdown:[{label:"Resultado correto",points:6},{label:"Gols do mandante",points:4},{label:"Gols do visitante",points:4},{label:"Diferença de gols",points:6}]};
  const render = (m,live=null) => {
    state.data.round.matches=[m];
    state.liveScores=live ? {[m.id]:live} : {};
    return renderMatches();
  };
  let html=render(base);
  assert.match(html,/match-earned-points is-partial is-single/);
  assert.match(html,/\\+2 <span>pts<\\/span>/);
  assert.match(html,/Gols do mandante <b>\\+2<\\/b>/);
  assert.match(html,/Seu palpite<\\/span><strong>1 × 2<\\/strong>/);
  assert.match(html,/<progress class="match-pick-share-track"[^>]*max="100" value="100"/);
  assert.match(html,/100%<\\/b>/);
  assert.doesNotMatch(html,/style="width|Placar exato|match-points-exact/);
  html=render(exact);
  assert.match(html,/match-points-exact/);
  assert.match(html,/match-earned-points is-exact/);
  assert.match(html,/\\+20 <span>pts<\\/span>/);
  assert.match(html,/Placar exato/);
  assert.match(html,/★ 2×/);
  assert.match(html,/Bônus 2× aplicado neste jogo/);
  for(const text of ["Resultado correto","Gols do mandante","Gols do visitante","Diferença de gols"]) assert.ok(html.includes(text));
  assert.doesNotMatch(html,/\\+40 <span>pts/); // 2x is already included on the server.
  html=render({...base,pickPoints:0,pickBreakdown:[],pick:[0,3]});
  assert.match(html,/match-earned-points is-zero/);
  assert.match(html,/0 <span>pts<\\/span>/);
  assert.match(html,/Nenhum critério pontuado/);
  assert.doesNotMatch(html,/match-points-exact/);
  html=render({...base,pick:null,pickPoints:null,pickBreakdown:[]});
  assert.match(html,/Você não enviou palpite/);
  assert.match(html,/Ainda não há palpites elegíveis/);
  assert.doesNotMatch(html,/match-earned-points/);
  state.data.round.eligible=false;
  html=render(exact);
  assert.match(html,/Fora da disputa por falta de pagamento confirmado/);
  assert.doesNotMatch(html,/match-earned-points|match-points-exact/);
  state.data.round.eligible=true;
  html=render({...base,cancelled:true});
  assert.match(html,/Partida anulada/);
  assert.doesNotMatch(html,/match-earned-points|match-pick-distribution/);
  html=render({...base,homeResult:null,awayResult:null,live:true},
    {statusType:"finished",clockLabel:"Finalizado",homeScore:1,awayScore:1});
  assert.match(html,/após o resultado oficial/);
  assert.doesNotMatch(html,/match-earned-points/);
  html=render({...base,homeResult:null,awayResult:null,live:true},
    {statusType:"inprogress",clockLabel:"25'",homeScore:1,awayScore:0});
  assert.match(html,/Ao vivo/);
  assert.doesNotMatch(html,/match-earned-points/);
  html=render({...base,started:false,homeResult:null,awayResult:null,otherPicks:[],pick:null});
  assert.match(html,/score-input/);
  assert.doesNotMatch(html,/match-pick-share-track|match-earned-points/);
  html=render({...base,otherPicks:[{pick:[1,2]},{pick:[0,0]},{pick:[2,3]}]});
  assert.match(html,/4 palpites revelados/);
  assert.equal((html.match(/value="50"/g)||[]).length,1);
  assert.equal((html.match(/value="25"/g)||[]).length,2);
  html=render({...base,pickBreakdown:[{label:"<unsafe>",points:"<unsafe>"}]});
  assert.match(html,/&lt;unsafe&gt;/);
  assert.doesNotMatch(html,/<unsafe>/);
  // The completed-round comparison remains available with the same winner names and scores.
  state.data.finishedRound={winners:[],isWinner:false,dateRange:"Janeiro",name:"Rodada 1",userRank:1,userPoints:20,poolCents:10000,matches:[{
    ...exact,userExact:true,userPick:exact.pick,userPoints:20,userBoosted:true,userBreakdown:exact.pickBreakdown,
    winnerPicks:[{userId:2,name:"Outro participante",pick:[1,1],points:2,exact:false,boosted:false,breakdown:[{label:"Gols do mandante",points:2}]}]
  }]};
  html=renderFinishedRoundAnnouncement();
  assert.match(html,/match-earned-points is-exact/);
  assert.match(html,/\\+20 <span>pts<\\/span>/);
  assert.match(html,/Outro participante<\\/span><strong>1 × 1/);
  assert.match(html,/2 pt/);
  state.data.round.eligible=false;
  html=renderFinishedRoundAnnouncement();
  assert.match(html,/Fora da disputa/);
  assert.match(html,/Outro participante/);
  assert.doesNotMatch(html,/match-earned-points/);
  state.data.round.eligible=true;
  // Fixture for optional responsive browser inspection.
  state.data.round.matches=[base,exact,{...base,id:3,home:"Associação Desportiva de Nome Muito Extenso",away:"Clube Atlético de Nome Muito Extenso",pick:[10,12],pickPoints:0,pickBreakdown:[],otherPicks:[{pick:[1,2]},{pick:[0,0]},{pick:[20,20]},{pick:[1,2]}]}];
  state.liveScores={};
  fixtureHtml=renderMatches();
`,ctx);
if (process.env.FUTSCORES_FINAL_FIXTURE) fs.writeFileSync(process.env.FUTSCORES_FINAL_FIXTURE,ctx.fixtureHtml);
console.log("Final match cards: exact, partial, zero, excluded, cancelled, missing picks, pregame, live, official validation, percentages, escaping and archived comparison PASS");
