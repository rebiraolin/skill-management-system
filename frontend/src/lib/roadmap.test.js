import test from 'node:test';
import assert from 'node:assert/strict';
import { buildRoadmap, layoutRoadmap } from './roadmap.js';
const graph = { nodes: [{id:'a',label:'A',tier:0},{id:'b',label:'B',tier:1},{id:'c',label:'C',tier:2},{id:'d',label:'D',tier:0}], links: [{source:'a',target:'b',kind:'requires',required_level:2},{source:'b',target:'c',kind:'requires',required_level:3},{source:'d',target:'c',kind:'related',required_level:1}] };
test('roadmap includes prerequisites, ignores related skills, and preserves saved input', () => {
 const original=JSON.stringify(graph), levels={a:2,b:1};
 const result=buildRoadmap(graph,[{skill:'c',required_level:4}],levels);
 assert.deepEqual(result.nodes.map(n=>n.id),['a','b','c']);
 assert.deepEqual(result.nodes.map(n=>n.required),[2,3,4]);
 assert.deepEqual(result.nodes.map(n=>n.met),[true,false,false]);
 assert.deepEqual(result.nodes.map(n=>n.unlocked),[true,true,false]);
 assert.equal(JSON.stringify(graph),original);
 assert.deepEqual(levels,{a:2,b:1});
});
test('direct role requirement retains its higher level',()=>{
 const result=buildRoadmap(graph,[{skill:'a',required_level:5},{skill:'c',required_level:4}],{});
 assert.equal(result.nodes[0].required,5);
});
test('layout wraps broad tiers without overlapping cards and keeps prerequisites above dependents',()=>{
 const nodes=Array.from({length:9},(_,i)=>({id:String(i),tier:i<7?0:1}));
 const layout=layoutRoadmap(nodes);
 const points=[...layout.positions.values()];
 for(let i=0;i<points.length;i++) for(let j=i+1;j<points.length;j++) assert.ok(Math.abs(points[i].x-points[j].x)>=220 || Math.abs(points[i].y-points[j].y)>=92);
 assert.ok(layout.positions.get('7').y > layout.positions.get('6').y+92);
 assert.ok(points.every(p=>p.x+220<=layout.width && p.y+92<=layout.height));
});
test('no selected path produces an empty roadmap',()=>assert.deepEqual(buildRoadmap(graph,[],{}),{nodes:[],links:[]}));
