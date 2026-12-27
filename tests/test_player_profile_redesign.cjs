const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {createServer} = require("node:http");

const root = path.resolve(__dirname, "..");
const source = fs.readFileSync(path.join(root,"static/app.js"),"utf8").replace(/\nstart\(\);\s*$/, "");
const fixture = () => {
 const own={id:1, name:"Usuário atual", team:"Flamengo", role:"player",rank:2,points:2,exact:0};
 const target={id:2, name:"Francisco Thiago da Silva de Oliveira <nome muito longo>", team:"Ceará",rank:1,points:10,exact:1};
 const dates=["2026-12-05","2026-12-12","2026-12-19","2026-12-26","2027-01-02","2027-01-09","2027-01-16","2027-01-23","2027-01-30"];
 const ids=[70,11,99,30,22,5,44,15,3]; // not the calendar order
 const rounds=dates.map((date,i)=>({
  id:ids[i],name:"Rodada "+(i+1),dateRange:date,seasonYear:Number(date.slice(0,4)),status:"finished",
  competitionId:i%2===1?77:null,competitionName:i%2===1?"Brasileirão":null,
  competitionSeason:i%2===1?"2027":null,scoringVersion:2,
  standings:[{...target,points:10},{...own}],payouts:i===0||i===7?[{userId:2,amountCents:900}]:[],
  matches:[{startsAt:date+"T18:00:00Z",started:true,homeResult:2,awayResult:1,pick:[1,0],otherPicks:[{userId:2,pick:[2,1]}]},
   {startsAt:date+"T20:00:00Z",started:true,homeResult:1,awayResult:1,pick:[2,0],otherPicks:[{userId:2,pick:[1,0]}]},
   {startsAt:date+"T21:00:00Z",started:true,homeResult:1,awayResult:1,cancelled:true,pick:[1,1],otherPicks:[{userId:2,pick:[1,1]}]}]
 }));
 // Duplicate current finished round deliberately omits its payout field.
 const {payouts,standings,...current}=rounds[7];
 return {user:own,target, data:{user:own,round:current,standings,history:rounds,availableRounds:rounds,competition:null}, teams:[]};
};
const data=fixture();
const ctx=vm.createContext({fixture:data,console,assert,document:{querySelector(){return null},addEventListener(){}},window:{addEventListener(){}},Date});
vm.runInContext(source,ctx);
vm.runInContext(`
state.user=fixture.user;state.data=fixture.data;state.teams=fixture.teams;state.playerProfileId=2;
const profile=getPlayerProfileStats(2);
assert.equal(profile.rounds.length,9);
assert.deepEqual(JSON.stringify(profile.rounds.map(r=>r.name)),JSON.stringify(["Rodada 9","Rodada 8","Rodada 7","Rodada 6","Rodada 5","Rodada 4","Rodada 3","Rodada 2","Rodada 1"]));
assert.equal(profile.points,90);
assert.equal(profile.completedPicks,18);
assert.equal(profile.outcomePercent,50);
assert.equal(profile.exactPercent,50);
assert.equal(profile.paidPrizeCents,1800);
assert.equal(filterPlayerProfile(profile,"weekly").rounds.length,5);
assert.equal(filterPlayerProfile(profile,"weekly").paidPrizeCents,900);
assert.equal(filterPlayerProfile(profile,"competition").rounds.length,4);
assert.equal(filterPlayerProfile(profile,"competition").paidPrizeCents,900);
assert.equal(playerProfileVisibleRounds(profile,"").length,5);
assert.equal(playerProfileVisibleRounds(profile,"70")[0].name,"Rodada 1");
assert.equal(playerProfileVisibleRounds(profile,"unknown").length,0);
assert.notEqual(playerProfilePalette("Ceará")[0],playerProfilePalette("Flamengo")[0]);
assert.equal(playerProfilePalette("  CEARÁ ")[0],playerProfilePalette("Ceará")[0]);
assert.equal(playerProfilePalette("Clube novo")[0],"#a8b4c4");
let markup=renderPlayerProfile();
assert.match(markup,/&lt;nome muito longo&gt;/);
assert.equal((markup.match(/class="player-profile-round"/g)||[]).length,5);
assert.doesNotMatch(markup,/ style=/);
assert.match(markup,/value="70"/);
assert.equal(getPlayerProfileStats(1).completedPicks,18);
assert.equal(getPlayerProfileStats(999).rounds.length,0);
`,ctx);
console.log("Unit: scopes, 5-round limit, paid payouts, chronology independent of IDs, duplicates, cancelled matches and escaping PASS");

// DOM control test, independent of a browser installation.
vm.runInContext(`
const panel={hidden:true,querySelector:()=>({focus(){}})};
const roundList={innerHTML:""},roundCount={textContent:""},content={innerHTML:""};
const listeners={},styleValues={};
function mockButton(dataset={}) {return {dataset,disabled:false,classList:{toggle(){}}, attrs:{},setAttribute(k,v){this.attrs[k]=v},focus(){}}}
const scopeButtons=["all","weekly","competition"].map(profileScope=>mockButton({profileScope}));
const filterButton=mockButton();
const ring={dataset:{profilePercent:"50"},style:{setProperty(k,v){styleValues[k]=v}}};
const dialog={
 style:{setProperty(k,v){styleValues[k]=v}},
 addEventListener(kind,fn){listeners[kind]=fn},
 querySelectorAll(q){return q==="[data-profile-percent]"?[ring]:scopeButtons},
 querySelector(q){return {"#player-profile-round-filter":panel,"[data-profile-content]":content,
 "[data-profile-round-list]":roundList,"[data-profile-round-count]":roundCount,
 "[data-profile-filter-toggle]":filterButton}[q]}
};
state.playerProfileScope="all";state.playerProfileRoundFilter="";
bindPlayerProfileControls(dialog);
assert.equal(styleValues["--profile-club-primary"],"#e8eaf0");
assert.equal(styleValues["--profile-percent"],"50%");
listeners.click({target:{closest(selector){return selector==="[data-profile-filter-toggle]"?filterButton:null}}});
assert.equal(panel.hidden,false);
assert.equal(filterButton.attrs["aria-expanded"],"true");
listeners.change({target:{matches(){return true},value:"70"}});
assert.equal(state.playerProfileRoundFilter,"70");
assert.ok(roundList.innerHTML.includes("Rodada 1</strong>"));
assert.equal((roundList.innerHTML.match(/class="player-profile-round"/g)||[]).length,1);
assert.equal(panel.hidden,true);
assert.equal(roundCount.textContent,"Rodada selecionada");
listeners.change({target:{matches(){return true},value:""}});
assert.equal((roundList.innerHTML.match(/class="player-profile-round"/g)||[]).length,5);
listeners.click({target:{closest(selector){return selector==="[data-profile-scope]"?scopeButtons[2]:null}}});
assert.equal(state.playerProfileScope,"competition");
assert.equal(state.playerProfileRoundFilter,"");
assert.equal(scopeButtons[2].attrs["aria-pressed"],"true");
assert.equal((content.innerHTML.match(/class="player-profile-round"/g)||[]).length,4);
assert.ok(content.innerHTML.includes("Pontos acumulados</span><strong>40</strong>"));
`,ctx);
console.log("Controls: round filter open/close, older round selection, reset, scope updates and palette PASS");

// Optional real browser test. Run with --browser and a Chromium installation.
if(process.argv.includes("--browser")) (async()=>{
 const {chromium}=require("playwright");
 const html='<!DOCTYPE html><html lang="pt-BR"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/static/style.css"><body><div id="app"></div><div id="toast-region"></div><script src="/profile.js"></script></body></html>';
 const server=createServer((req,res)=>{
   res.setHeader("Content-Security-Policy","default-src 'self'; img-src 'self' data: http: https:; style-src 'self'; script-src 'self'; connect-src 'self'");
   if(req.url==="/"){res.setHeader("Content-Type","text/html");return res.end(html)}
   if(req.url==="/profile.js"){res.setHeader("Content-Type","application/javascript");return res.end(source)}
   if(req.url==="/static/style.css"){res.setHeader("Content-Type","text/css");return res.end(fs.readFileSync(path.join(root,"static/style.css")))}
   if(req.url==="/static/SofascoreSans-Bold.ttf"){res.setHeader("Content-Type","font/ttf");return res.end(fs.readFileSync(path.join(root,"static/SofascoreSans-Bold.ttf")))}
   if(req.url==="/static/futscores-logo.png"){res.setHeader("Content-Type","image/png");return res.end(fs.readFileSync(path.join(root,"static/futscores-logo.png")))}
   res.statusCode=404;res.end();
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 let browser;
 try {
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",headless:true,args:["--no-sandbox"]});
 const url="http://127.0.0.1:"+server.address().port;
 for(const width of [320,390,768,1440]){
  const page=await browser.newPage({viewport:{width,height:820}});
  const errors=[],csp=[],apiCalls=[];
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{if(r.url().includes("/api/"))apiCalls.push(r.url())});
  await page.goto(url);
  await page.evaluate(({f,url})=>{
   state.user=f.user;state.data=f.data;state.teams=[{name:"Ceará",crestUrl:url+"/static/futscores-logo.png"}];state.playerProfileId=2;state.playerProfileScope="all";state.playerProfileRoundFilter="";
   window.cspErrors=[];
   document.addEventListener("securitypolicyviolation",e=>window.cspErrors.push(e.violatedDirective));
   app.innerHTML=renderPlayerProfile();
   const dialog=app.querySelector(".player-profile-dialog");
   bindPlayerProfileControls(dialog);
   dialog.querySelector("[data-close-player-profile]").addEventListener("click",()=>dialog.close());
   dialog.showModal();
  },{f:fixture(),url});
  const dialog=page.locator(".player-profile-dialog");
  assert.equal(await page.locator(".player-profile-round").count(),5);
  assert.equal(await page.locator(".player-profile-watermark-crest img").count(),1);
  await page.evaluate(()=>document.fonts.ready);
  const layout=await page.evaluate(()=>{
   const d=document.querySelector(".player-profile-dialog");
   const s=d.querySelector(".player-profile-stats");
   const ink=d.querySelector(".player-profile-ring");
   const header=d.querySelector(".player-profile-header");
   const body=d.querySelector(".player-profile-body");
   return {dialogOverflow:d.scrollWidth>d.clientWidth+1,
      statsOverflow:s.scrollWidth>s.clientWidth+1,columns:getComputedStyle(s).gridTemplateColumns.split(" ").length,
      gap:body.getBoundingClientRect().top-header.getBoundingClientRect().bottom,
      ring:getComputedStyle(ink).backgroundImage,
      teamColor:getComputedStyle(d).getPropertyValue("--profile-club-primary").trim()};
  });
  assert.equal(layout.dialogOverflow,false,JSON.stringify({width,layout}));
  assert.equal(layout.statsOverflow,false,JSON.stringify({width,layout}));
  assert.equal(layout.columns,width<=800?2:4);
  assert(layout.gap>=-1);
  assert.match(layout.ring,/50%/);
  assert.equal(layout.teamColor,"#e8eaf0");
  if(process.env.PROFILE_SCREENSHOTS) await page.screenshot({path:path.join(process.env.PROFILE_SCREENSHOTS,"profile-"+width+".png")});
  await page.getByRole("button",{name:"Filtrar rodada"}).click();
  const select=page.locator("[data-profile-round-select]");
  assert(await select.isVisible());
  assert.equal(await select.locator("option").count(),10);
  await select.selectOption("70");
  assert.equal(await page.locator(".player-profile-round").count(),1);
  assert.match(await page.locator(".player-profile-round").innerText(),/Rodada 1/);
  assert.equal(await select.isVisible(),false);
  assert.equal(await page.locator(".player-profile-stat").first().locator("strong").innerText(),"90");
  await page.getByRole("button",{name:"Filtrar rodada"}).click();
  await select.selectOption("");
  assert.equal(await page.locator(".player-profile-round").count(),5);
  await page.getByRole("button",{name:"Semanal",exact:true}).click();
  assert.equal(await page.locator(".player-profile-round").count(),5);
  assert.equal(await page.locator(".player-profile-stat").first().locator("strong").innerText(),"50");
  await page.getByRole("button",{name:"Temporada",exact:true}).click();
  assert.equal(await page.locator(".player-profile-round").count(),4);
  assert.equal(await page.locator(".player-profile-stat").first().locator("strong").innerText(),"40");
  await page.getByRole("button",{name:"Filtrar rodada"}).click();
  assert.equal(await select.locator("option").count(),5);
  await select.selectOption("11");
  assert.match(await page.locator(".player-profile-round").innerText(),/Rodada 2/);
  await page.getByRole("button",{name:"Geral",exact:true}).click();
  assert.equal(await page.locator(".player-profile-round").count(),5);
  await page.evaluate(()=>document.querySelector(".player-profile-dialog").scrollTop=1000);
  await page.getByRole("button",{name:"Fechar perfil"}).click();
  assert.equal(await dialog.isVisible(),false);
  assert.deepEqual(errors,[]);
  assert.deepEqual(await page.evaluate(()=>window.cspErrors),[]);
  assert.deepEqual(apiCalls,[]);
  console.log(width+"px: layout, CSP, watermark, scope buttons, older round, reset, sticky close and no API calls PASS");
  await page.close();
 }
 } finally {if(browser)await browser.close();server.close();}
})().catch(err=>{console.error(err);process.exitCode=1});
