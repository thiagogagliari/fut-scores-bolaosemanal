const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "..");
const source = fs.readFileSync(path.join(root, "static/app.js"), "utf8").replace(/\nstart\(\);\s*$/, "");
const dom = {
  innerHTML: "",
  querySelector(selector) { return selector === "#auth-form" ? {addEventListener(){}} : null; },
  querySelectorAll() { return []; }
};
let submitted = null;
const context = vm.createContext({
  document: {querySelector: () => dom, addEventListener(){}},
  window: {clearInterval(){}, addEventListener(){}},
  FormData: class {constructor(target) {this.target = target;} entries() {return Object.entries(this.target);} },
  record(path, payload) {submitted = {path, payload: JSON.parse(payload)};},
  console
});
const run = code => vm.runInContext(code, context);
run(source);
run('bindPhoneMask=()=>{}; toast=()=>{}; api=async (path, options)=>{record(path, options.body); throw new Error("Mock stop after request");};');
const links = ["sobre", "regras", "termos", "privacidade", "cookies", "responsavel", "contato"];
for (const anchor of links) assert.ok(run('renderInstitutionalFooter()').includes('/institucional#'+anchor), anchor);
run('state.register=true; state.teams=[]; renderAuth();');
assert.match(dom.innerHTML,/type="checkbox" name="adultConfirmed" required/);
assert.match(dom.innerHTML,/Declaro ter 18 anos completos ou mais/);
assert.match(dom.innerHTML,/href="\/institucional#privacidade"/);
(async () => {
  await run('submitAuth({preventDefault(){},currentTarget:{email:"test@example.com",adultConfirmed:"on"}})');
  assert.equal(submitted.path, "/api/register");
  assert.equal(submitted.payload.adultConfirmed, true);
  await run('submitAuth({preventDefault(){},currentTarget:{email:"test@example.com"}})');
  assert.equal(submitted.payload.adultConfirmed, false);
  run('state.register=false; renderAuth();');
  assert.doesNotMatch(dom.innerHTML,/name="adultConfirmed"/);
  assert.match(dom.innerHTML,/href="\/institucional#regras"/);
  await run('submitAuth({preventDefault(){},currentTarget:{email:"test@example.com"}})');
  assert.equal(submitted.path, "/api/login");
  assert.equal("adultConfirmed" in submitted.payload, false);
  console.log("Footer links, registration declaration, strict boolean API submission, existing login PASS");
})().catch(e=>{console.error(e); process.exitCode=1;});
