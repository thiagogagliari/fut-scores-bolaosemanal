"use strict";
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const {MessageChannel}=require("node:worker_threads");
function element(){return {hidden:true,disabled:false,textContent:"",dataset:{},events:{},addEventListener(name,fn){this.events[name]=fn}}}
const elems=Object.fromEntries(["status","enable","disable","test","close"].map(name=>[name,element()]));
const dialog={...element(),open:false,showModal(){this.open=true},close(){this.open=false},querySelector(sel){return elems[sel.slice(11,-1)]}};
let sub=null,enabled=false,subscriptions=0,requested=[],notificationClosed=0;
const permissions={permission:"default"};
const key=Buffer.alloc(65,1).toString("base64url");
const reg={active:{postMessage(msg,ports){ports[0].postMessage({type:"FUTSCORES_PUSH_READY",version:2})}},
  pushManager:{async getSubscription(){return sub},async subscribe(){subscriptions++; permissions.permission="granted"; sub={endpoint:"https://fcm.googleapis.com/fcm/send/test",toJSON(){return {keys:{p256dh:"test",auth:"test"}}},async unsubscribe(){sub=null;enabled=false}}; return sub}},
  async getNotifications(){return [{close(){notificationClosed++}}]}
};
const document={events:{},querySelector(){return dialog},addEventListener(name,fn){this.events[name]=fn}};
const window={isSecureContext:true,PushManager:function(){},Notification:permissions,matchMedia(){return {matches:false}}};
const ctx=vm.createContext({document,window,navigator:{userAgent:"Android",platform:"Linux",serviceWorker:{async getRegistration(){return reg}}},Notification:permissions,MessageChannel,Uint8Array,atob,setTimeout,clearTimeout,
  fetch:async(url,options)=>{requested.push(url);const action=url.split("/").at(-1);if(action==="subscribe")enabled=true;if(action==="unsubscribe")enabled=false;return {ok:true,json:async()=>action==="status"?{configured:true,publicKey:key,enabled}:{ok:true}}}
});
vm.runInContext(fs.readFileSync("static/push.js","utf8"),ctx);
const pause=()=>new Promise(resolve=>setTimeout(resolve,50));
(async()=>{
 assert.equal(subscriptions,0);assert.deepEqual(requested,[]);
 document.events.click({target:{closest:()=>({})},preventDefault(){}});await pause();
 assert.equal(subscriptions,0);assert.deepEqual(requested,["/api/push/status"]);assert.equal(elems.enable.hidden,false);
 elems.enable.events.click();await pause();assert.equal(subscriptions,1);assert.equal(enabled,true);assert.equal(elems.test.hidden,false);
 elems.test.events.click();await pause();assert.equal(requested.at(-1),"/api/push/test");
 elems.disable.events.click();await pause();assert.equal(enabled,false);assert.equal(sub,null);assert.equal(elems.enable.hidden,false);
 window.futscoresPush.onLogout();await pause();assert.equal(dialog.open,false);assert.ok(notificationClosed>=1);
 console.log("Push settings: no implicit consent or background requests, explicit enable/test/disable, logout cleanup PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
