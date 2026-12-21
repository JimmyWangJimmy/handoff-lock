// Synthetic offline and live-mode UI smoke test. No browser, real folders or network.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const page = fs.readFileSync(__dirname + "/../assetspace/desk.html", "utf8");
function element() {
  return {
    value:"", children:[], dataset:{}, style:{},
    append(...xs){this.children.push(...xs)}, add(x){this.append(x)},
    replaceChildren(...xs){this.children=xs}, setAttribute(k,v){this[k]=v},
    querySelector(){return undefined}, reset(){}, focus(){}, select(){this.selected=true}
  };
}
function Option(label, value) {return {label,value}}
const sample = {snapshot:"desk-1",items:[
  {kind:"project",id:"p",title:"Example",folder:"~/demo",last_signal:"2020-01-02",
   ref:"p@1",links:[],runtime_snapshot:"runtimes-1",environments:[
     {path:"~/demo/.venv",engine:"python",status:"recovered",count:4,version:"3.13.11",interpreter:"~/recovery/bin/python"}],
   manifests:["package.json"],locks:[],local_env:[],git:true},
  {kind:"skill",id:"s",title:"Skill",folder:"~/skills/a",ref:"s@1",sha256:"abc",
   links:[],copies:1,entries:[{client:"first"},{client:"second",alias:true}]}
]};
async function exercise(live) {
  const dom = Object.fromEntries([...page.matchAll(/ id="([^"]+)"/g)].map(m=>[m[1],element()]));
  dom.payload.textContent=JSON.stringify(live?null:sample);
  let saved=false,clipboard="";
  const context={
    document:{getElementById:id=>dom[id],createElement:element},
    navigator:{clipboard:{writeText:async value=>{if(!live)throw Error("offline");clipboard=value}}},
    Option,window:{addEventListener(){}},location:{hash:"#local"},sessionStorage:{setItem(){}},
    history:{replaceState(){}},innerWidth:1200,confirm:()=>true,
    fetch:async (url,params)=>{
      assert.equal(params.headers.Authorization,"Bearer local");
      if(url==="/overview")return {ok:true,json:()=>sample};
      assert.equal(url,"/note");
      const data=JSON.parse(params.body);
      assert.equal(data.snapshot,"desk-1");assert.equal(data.project,"p");
      assert.deepEqual(data.skills,["s"]);
      saved=true;
      return {ok:true,json:()=>({snapshot:"desk-2",items:[...sample.items,{
        kind:"memory",ref:"m@1",id:"m",links:[{role:"project",ref:"p@1"},{role:"skill",ref:"s@1"}],
        review:[],claim:data.claim,next:data.next,recorded:"2026-01-01T00:00:00Z"
      }]})};
    }
  };
  vm.runInNewContext(page.split("<script>")[1].split("</script>")[0],context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(dom.list.children[0].dataset.key,"p");
  assert.equal(dom.new.hidden,!live);
  assert(dom.detail.children.some(c=>c.textContent==="运行环境 · runtimes-1"));
  const box=()=>dom.detail.children.find(c=>c.children?.[0]?.readOnly);
  const first=box();
  assert(first.children[0].value.includes("p@1"));
  assert(!first.children[0].value.includes("~/"));
  await first.children[1].onclick();
  if(live)assert.equal(clipboard,first.children[0].value);
  else assert(first.children[0].selected);
  dom.facet.value="recovery";dom.facet.onchange();
  assert.equal(dom.count.textContent,"1 项");
  dom.reset.onclick();
  dom.metrics.children[2].onclick();
  assert.equal(dom.list.children[0].dataset.key,"s");
  dom.search.value="no match";dom.search.oninput();
  assert.equal(dom.count.textContent,"0 项");
  dom.reset.onclick();
  dom.nav.children[0].onclick();
  if(live){
    dom.claim.value="Done";dom.next.value="Run again";dom.skill.value="s";dom.new.oninput();
    await dom.new.onsubmit({preventDefault(){}});
    assert(saved);
    assert.equal(dom.stamp.textContent,"desk-2");
    await box().children[1].onclick();
    assert(clipboard.includes("Run again")&&clipboard.includes("s@1")&&clipboard.includes("desk-2"));
    vm.runInNewContext('notes.get("p")[0].review=["s@1"];show()',context);
    assert(!box().children[0].value.includes("Run again"));
    vm.runInNewContext('notes.get("p")[0].review=[];lookup.get("p").ref="p@2";show()',context);
    assert(!box().children[0].value.includes("Run again"));
    dom.nav.children[2].onclick();
    assert.equal(dom.list.children[0].dataset.key,"m");
  }
}
(async()=>{await exercise(false);await exercise(true);console.log("Desk entry, filter and save controls OK")})()
 .catch(error=>{console.error(error);process.exitCode=1});
