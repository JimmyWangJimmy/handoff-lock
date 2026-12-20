// Pure JS smoke test. No browser, network, DOM package or user data.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const page = fs.readFileSync(__dirname + '/../docs/index.html', 'utf8');
const ids = Array.from(page.matchAll(/ id="([^"]+)"/g), x => x[1]);
function element() {
  return {children: [], setAttribute(k,v){this[k]=v}, appendChild(b){this.children.push(b)},
    querySelectorAll(){return []},querySelector(){return {focus(){}}}};
}
const nodes = Object.fromEntries(ids.map(k => [k,element()]));
const context = vm.createContext({document:{getElementById:id=>nodes[id],createElement:element}});
vm.runInContext(page.split('<script>')[1].split('</script>')[0],context);
assert.equal(nodes.controls.children.length,6);
assert.equal(nodes.badge.textContent,'符合约定');
nodes.livemode.onclick();
assert.equal(nodes.badge.textContent,'3 处偏差');
nodes.reset.onclick();
assert.equal(nodes.badge.textContent,'符合约定');
for (const b of nodes.controls.children) b.onclick();
assert.equal(nodes.badge.textContent,'3 处偏差');
vm.runInContext("selected='query';draw()",context);
assert.equal(nodes.badge.textContent,'符合约定');
nodes.pinmode.onclick();
assert.equal(nodes.badge.textContent,'3 处偏差');
assert(!nodes.rows.innerHTML.includes('undefined'));
console.log('Demo controls OK');
