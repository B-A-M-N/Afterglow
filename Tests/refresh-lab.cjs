// Update only the generated runtime in the adjacent, self-contained lab.
const fs=require('fs');
const src=fs.readFileSync(__dirname+'/movies.cjs','utf8');
const {code:model}=require('./movies.cjs');
const helpers=src.slice(src.indexOf('const TokenType='),src.indexOf('const ctx='));
const init=src.slice(src.indexOf('nextRequest=0;'),src.indexOf('ToggleMovies();\n`);'));
const runtime=helpers+`
const Mathf={Min:Math.min,Max:Math.max},string={IsNullOrEmpty:s=>!s},Utilities={IsValid:x=>x!=null},VRCStringDownloader={LoadUrl:x=>loads.push(x)};
let playerFeedback,mediaGraph,mediaInput,catalogPanel,submitEvent,nextRequest;
`+model+init+`
controlUrl=url("https://vrchat.github.io/packages/index.json");ToggleMovies();
`;
const path=__dirname+'/../Afterglow-Lab.html';
const prev=fs.readFileSync(path,'utf8');
const start='// BEGIN MOVIE MODEL', end='// END MOVIE MODEL';
const a=prev.indexOf(start), b=prev.indexOf(end);
if(a<0||b<a||!helpers||!init||!model)throw Error('Missing source marker');
const html=prev.slice(0,a)+start+'\n'+runtime+'\n'+prev.slice(b);
if(html!==prev)fs.writeFileSync(path,html);
console.log('Movie lab model is current.');
