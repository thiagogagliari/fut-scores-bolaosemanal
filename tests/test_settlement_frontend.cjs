"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const app = {querySelectorAll(){return []},querySelector(){return null}};
const ctx = vm.createContext({document:{querySelector(){return app},addEventListener(){}},window:{addEventListener(){}},console});
vm.runInContext(fs.readFileSync("static/app.js","utf8").replace(/\nstart\(\);\s*$/,""),ctx);
const run=code=>vm.runInContext(code,ctx);
run(`
state.user={id:1,role:"player"};
state.data={finishedRound:{competitionId:null,winners:[{id:1,name:"Alice",payoutCents:1800,paidAt:"2027-01-01T12:00:00Z",points:10,exact:1,outcomeCorrect:1}],isWinner:true,userRank:1,userPoints:10,userPayoutCents:1800,userVerificationCode:"ABC",poolCents:1800,matches:[],name:"Teste",dateRange:"2027",settlement:{settledAt:"2027-01-01T12:00:00Z",prizeCents:1800,commissionCents:200}}};
`);
const html=run("renderFinishedRoundAnnouncement()");
assert.match(html,/recebeu na carteira/);
assert.match(html,/Premiação distribuída automaticamente/);
assert.doesNotMatch(html,/Informe este código ao administrador/);
assert.match(html,/Creditado/);
run("state.data.finishedRound.settlement=null;state.data.finishedRound.winners[0].paidAt=null");
const legacy=run("renderFinishedRoundAnnouncement()");
assert.match(legacy,/receberá/);
assert.match(legacy,/Informe este código ao administrador/);
assert.doesNotMatch(legacy,/distribuída automaticamente/);
(async()=>{
 run(`state.data={walletBalanceCents:0};api=async path=>{if(path!=="/api/wallet")throw Error("unexpected");return {balanceCents:200};};
 let lastMessage=""; refreshAdmin=async message=>{lastMessage=message};`);
 await run('refreshAdminSettlement({settlement:{prizeCents:1800,commissionCents:200}},"Encerrado")');
 assert.equal(run("state.data.walletBalanceCents"),200);
 assert.match(run("lastMessage"),/Bolão liquidado/);
 console.log("Settlement UI: credited winner, legacy behavior and administrator wallet refresh PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
