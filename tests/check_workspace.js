// Offline interaction smoke test for the rendered synthetic example.
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const page = readFileSync(process.argv[2], "utf8");
function element(tag, text = "") {
  return {
    tag, textContent: text, children: [], dataset: {}, style: {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    setAttribute(name, value) { this[name] = value; },
    scrollIntoView() {}
  };
}
const ids = Object.fromEntries([...page.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], element(m[1])]));
ids.payload.textContent = page.split('type="application/json">')[1].split("</script>")[0];
const document = {
  getElementById: id => ids[id],
  createElement: element, createElementNS: (_, tag) => element(tag),
  createTextNode: value => element("text", value),
  querySelectorAll: selector => selector === ".node" ?
    ids.map.children.slice(1) : ids.map.children[0].children
};
vm.runInNewContext(page.split("<script>")[1].split("</script>")[0], {document});
assert.equal(ids.name.textContent, "brief@1");
assert.equal(ids.demo.children[0].textContent, "21 + 7 = 28");
assert.equal(ids.diff.children.length, 3);
ids.out.children[1].onclick();
assert.equal(ids.name.textContent, "survey@1");
assert.equal(ids.out.children.length, 3);
ids.tabs.children[0].onclick();
assert.equal(ids.demo.children[0].textContent, "合计 12");
assert.equal(ids.out.children.length, 2);
ids.out.children[0].onclick();
assert.equal(ids.name.textContent, "april@1");
assert.equal(ids.in.children.length, 3);
ids.tabs.children[1].onclick();
assert.equal(ids.in.children.length, 2);
console.log("Workspace view controls OK");
