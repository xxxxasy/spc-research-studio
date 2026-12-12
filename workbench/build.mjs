import fs from 'node:fs/promises';
await fs.mkdir('dist/server',{recursive:true});
let html=await fs.readFile('src/index.html','utf8');const cleanup=await fs.readFile('src/demo-cleanup.js','utf8');
const css=await fs.readFile('src/style.css','utf8'),js=cleanup+'\n'+(await fs.readFile('src/app.js','utf8')).replace(/\ninit\(\);\s*$/,'')+'\n'+await fs.readFile('src/enhancements.js','utf8')+'\n'+(await fs.readFile('src/classic-engine.js','utf8')).replace('export const Classic','const Classic')+'\n'+await fs.readFile('src/classic-ui.js','utf8')+'\nconst RESEARCH_SPEC='+await fs.readFile('src/research-rules/spec.json','utf8')+';\nconst RESEARCH_PROVENANCE='+await fs.readFile('src/research-rules/provenance.json','utf8')+';\n'+(await fs.readFile('src/research.js','utf8')).replace('export const Research','const Research')+'\n'+(await fs.readFile('src/research-protocol.js','utf8')).replace('export const Protocol','const Protocol')+'\n'+await fs.readFile('src/research-ui.js','utf8')+'\ninit();';
html=html.replace('/* APP_CSS */',()=>css).replace('/* APP_JS */',()=>js);
const assets={'/':{body:html,type:'text/html; charset=utf-8'},'/simulation.js':{body:await fs.readFile('src/simulation.js','utf8'),type:'text/javascript; charset=utf-8'}};
await fs.writeFile('dist/server/index.js','const assets='+JSON.stringify(assets)+';\n'+await fs.readFile('src/server.js','utf8'));
await fs.mkdir('dist/client',{recursive:true});
console.log('已构建中文科研工作台');

await fs.mkdir('companion/www',{recursive:true});
await fs.writeFile('companion/www/index.html',html.replaceAll('云端','本机磁盘').replace('仅自己可见 · 中文空间','同步版 · 本机文件保存'));
await fs.copyFile('src/simulation.js','companion/www/simulation.js');
