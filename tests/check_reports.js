// Check the dashboard without emitting any source data.
const vm = require("node:vm");
const assert = require("node:assert/strict");
const html = require("node:fs").readFileSync(process.argv[2], "utf8");
function el() {
  return {children:[],value:"",style:{},setAttribute(k,v){this[k]=v},
          append(...children){this.children.push(...children)},replaceChildren(){this.children=[]}};
}
const ids = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(m=>[m[1],el()]));
ids.data.textContent=html.split('id="data">')[1].split("</script>")[0];
const {rows,facts}=JSON.parse(ids.data.textContent);
vm.runInNewContext(html.split("<script>")[1].split("</script>")[0],
                   {document:{getElementById:id=>ids[id],createElement:el}});
assert.equal(ids.count.textContent, facts.reports);
if(facts.reports>12){ids.next.onclick();assert.ok(!ids.prev.disabled);ids.prev.onclick()}
ids.checked.onclick();assert.equal(ids.count.textContent, facts.checked);
ids.rest.onclick();assert.equal(ids.count.textContent, facts.reports-facts.checked);
ids.reset.onclick();
ids.q.value=rows[0].stock_code;ids.q.oninput();
assert.equal(ids.count.textContent,rows.filter(r=>r.stock_code===ids.q.value).length);
ids.reset.onclick();
ids.years.children[0].onclick();
assert.equal(ids.count.textContent,facts.by_year[ids.year.value]);
ids.reset.onclick();
assert.equal(ids.count.textContent, facts.reports);
console.log("Report scope, page, code, year and reset controls OK");
