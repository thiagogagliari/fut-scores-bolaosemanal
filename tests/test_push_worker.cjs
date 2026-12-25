const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const events={},origin="https://futscores.example.test";
const notices=[];let closed=0,focused=0,opened=[],activated=0;
const ctx=vm.createContext({URL,Set,self:{location:{origin},registration:{async showNotification(title,options){notices.push({title,...options})}},
  clients:{async matchAll(){return [{url:"https://other.test/"},{url:origin+"/",async focus(){focused++}}]},async openWindow(p){opened.push(p)}},
  async skipWaiting(){activated++},addEventListener(name,fn){events[name]=fn;}}});
vm.runInContext(fs.readFileSync("static/pwa-sw.js","utf8"),ctx);
async function run(name,obj){let work;events[name]({...obj,waitUntil(p){work=p}});await work}
(async()=>{
  await run("push",{data:{json:()=>({event:"player_support",body:"private",url:"https://evil.test"})}});
  assert.equal(notices[0].title,"FUTSCORES");assert.match(notices[0].body,/suporte respondeu/);assert.ok(!JSON.stringify(notices).includes("private"));
  await run("push",{data:{json:()=>({event:"__proto__"})}});assert.match(notices[1].body,/nova atualização/);
  const id1="Abcdef0123456789", id2="Xbcdef0123456789";
  await run("push",{data:{json:()=>({event:"admin_deposit",deliveryId:id1})}});
  await run("push",{data:{json:()=>({event:"admin_deposit",deliveryId:id2})}});
  await run("push",{data:{json:()=>({event:"admin_deposit",deliveryId:id1})}});
  assert.notEqual(notices[2].tag,notices[3].tag);
  assert.equal(notices[2].tag,notices[4].tag);
  await run("notificationclick",{notification:{close(){closed++},data:{url:"https://evil.test"}}});assert.equal(focused,1);assert.equal(closed,1);assert.deepEqual(opened,[]);
  ctx.self.clients.matchAll=async()=>[];await run("notificationclick",{notification:{close(){closed++}}});assert.deepEqual(opened,["/"]);
  let message;await run("message",{data:{type:"FUTSCORES_PUSH_CHECK"},ports:[{postMessage(v){message=v}}]});assert.equal(message.type,"FUTSCORES_PUSH_READY");assert.equal(message.version,2);
  await run("message",{data:{type:"FUTSCORES_PUSH_ACTIVATE"}});assert.equal(activated,1);
  console.log("Push worker: allowlisted message, no private data, same-origin click and safe activation PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
