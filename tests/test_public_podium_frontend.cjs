const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {createServer}=require("node:http");
const root=path.resolve(__dirname,"..");
const source=fs.readFileSync(path.join(root,"static/app.js"),"utf8").replace(/\nstart\(\);\s*$/, "");
const podium={kind:"weekly",id:82,name:"Bolão <Janeiro>",period:"2026",standings:[
 {rank:1,name:"Francisco Thiago da Silva de Oliveira",team:"Ceará",points:124,exact:6,outcomeCorrect:8,payoutCents:9000},
 {rank:2,name:"Lucas Almeida",team:"Flamengo",points:112,exact:4,outcomeCorrect:7,payoutCents:4500},
 {rank:3,name:"Mariana Costa",team:"Palmeiras",points:105,exact:3,outcomeCorrect:6,payoutCents:0},
]};
const fixtures={podium,catalog:{currentSeason:2027,loadedSeason:"2027",seasons:["2027","2026"],competitions:[],weeklyRounds:[]},
  detail:{kind:"weekly",id:82,name:"Bolão <Janeiro>",status:"finished",rounds:[{id:82,name:"Rodada",number:1}],matches:[],standings:[],participantCount:3,prizePoolCents:13500,prizePoolIsActual:true,positionPrizes:[]}};
const appNode={innerHTML:"",querySelector(){return null},querySelectorAll(){return []}};
const requests=[];
const context=vm.createContext({fixtures,assert,console,Date,Intl,requests,document:{querySelector(s){return s==="#app"?appNode:null},addEventListener(){}},
 window:{addEventListener(){}},fetch:async(url)=>{requests.push(url);return {ok:true,json:async()=>({podium})}}});
vm.runInContext(source,context);
(async()=>{
await vm.runInContext(`
(async()=>{
state.teams=[];
let html=renderPublicPodium(fixtures.podium);
assert.match(html,/Bolão &lt;Janeiro&gt;/);
assert.match(html,/data-positions="123"/);
assert.match(html,/public-podium-gold/);
assert.match(html,/public-podium-silver/);
assert.match(html,/public-podium-bronze/);
assert.match(html,/Sem prêmio registrado/);
assert.match(html,/data-public-podium-detail="weekly:82"/);
assert.doesNotMatch(html,/inline| style=/);
const tied={...fixtures.podium,standings:[fixtures.podium.standings[0],{...fixtures.podium.standings[1],rank:1},fixtures.podium.standings[2]]};
html=renderPublicPodium(tied);
assert.match(html,/1º lugar compartilhado/);
assert.match(html,/data-positions="13"/);
assert.doesNotMatch(html,/public-podium-silver/);
assert.doesNotMatch(renderPublicPodium(null),/data-public-podium-detail/);
assert.match(renderPublicPodium(null),/primeiro bolão/);
assert.match(renderPublicPodium({...fixtures.podium,kind:"competition",period:"2027"}),/Bolão de temporada/);
assert.doesNotMatch(renderPublicPodium({...fixtures.podium,id:'"><script>'}),/data-public-podium-detail/);
state.publicCatalog=fixtures.catalog;
renderPublicHome();
await publicPodiumPending;
renderPublicHome();
assert.equal(requests.filter(r=>r==="/api/public/podium").length,1);
state.publicFilter="finished";
renderPublicHome();
assert.equal(requests.filter(r=>r==="/api/public/podium").length,1);
assert.ok(app.innerHTML.includes("Francisco Thiago"));
assert.ok(app.innerHTML.indexOf("public-hero")<app.innerHTML.indexOf("public-podium panel"));
assert.ok(app.innerHTML.indexOf("public-podium panel")<app.innerHTML.indexOf("public-catalog"));
})()
`,context);
console.log("Pódio: escapamento, desempate, dados registrados, modalidades, filtros e requisição única PASS");
if(process.argv.includes("--browser")) await browserTest();
})().catch(e=>{console.error(e);process.exitCode=1});

async function browserTest(){
 const {chromium}=require("playwright");
 const server=createServer((req,res)=>{
  const url=new URL(req.url,"http://localhost");
  if(url.pathname==="/"){res.setHeader("Content-Type","text/html");res.setHeader("Content-Security-Policy","default-src 'self'; img-src 'self' data: https:; style-src 'self'; script-src 'self'; connect-src 'self'");return res.end('<!doctype html><html lang="pt-BR"><head><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/static/style.css"></head><body><div id="app"></div><div id="toast-region"></div><script src="/static/app.js"></script></body></html>')}
  if(url.pathname==="/static/app.js"){res.setHeader("Content-Type","application/javascript");return res.end(source)}
  if(url.pathname==="/api/public/podium"){res.setHeader("Content-Type","application/json");return res.end(JSON.stringify({podium}))}
  if(url.pathname.startsWith("/api/public/boloes/")){res.setHeader("Content-Type","application/json");return res.end(JSON.stringify(fixtures.detail))}
  if(url.pathname.startsWith("/static/")){
   const file=path.join(root,url.pathname);
   if(fs.existsSync(file)){const mime={".css":"text/css",".webp":"image/webp",".ttf":"font/ttf",".png":"image/png"}[path.extname(file)];if(mime)res.setHeader("Content-Type",mime);return res.end(fs.readFileSync(file))}
  }
  res.statusCode=404;res.end();
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium",headless:true,args:["--no-sandbox"]});
  for(const width of [320,390,768,1440]){
   const page=await browser.newPage({viewport:{width,height:920}});
   const errors=[];page.on("pageerror",e=>errors.push(e.message));
   await page.goto("http://127.0.0.1:"+server.address().port);
   await page.evaluate(catalog=>{state.publicCatalog=catalog;state.teams=[];renderPublicHome()},fixtures.catalog);
   await page.locator(".public-podium-member").first().waitFor();
   assert.equal(await page.locator(".public-podium-member").count(),3);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
   const podiumBox=await page.locator(".public-podium-grid").boundingBox();
   const cards=await page.locator(".public-podium-tier").evaluateAll(nodes=>nodes.map(el=>({width:el.scrollWidth,client:el.clientWidth})));
   cards.forEach(el=>assert(el.width<=el.client+1,JSON.stringify({width,el})));
   if(process.env.PODIUM_SCREENSHOTS)await page.screenshot({path:path.join(process.env.PODIUM_SCREENSHOTS,"podium-"+width+".png"),fullPage:true});
   await page.getByRole("button",{name:"Ver classificação completa"}).click();
   await page.locator(".public-detail-page").waitFor();
   assert.equal(await page.locator('[data-public-detail-tab="standings"]').getAttribute("class"),"active");
   assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log("Chromium: 320, 390, 768, 1440 sem overflow e link funcional PASS");
 }finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve))}
}
