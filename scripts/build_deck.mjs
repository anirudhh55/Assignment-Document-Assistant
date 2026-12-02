import fs from 'node:fs/promises';
import path from 'node:path';
import { Presentation, PresentationFile } from '@oai/artifact-tool';

const OUT = path.resolve('outputs/assignment3_project_document_assistant.pptx');
const QA = path.resolve('outputs/deck-preview');
const P = Presentation.create({slideSize:{width:1280,height:720}});
const C = {ink:'#111111',muted:'#505960',line:'#B8BCC4',panel:'#F2F2F2',blue:'#3D8DFF',pale:'#D0EDFA',white:'#FFFFFF'};

function text(slide, value, x,y,w,h,size=24,bold=false,color=C.ink,align='left') {
  const s=slide.shapes.add({geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:{style:'solid',fill:'none',width:0}});
  s.text=value;
  s.text.style={fontSize:size,bold,color,alignment:align,verticalAlignment:'middle',typeface:'Helvetica Neue'};
  return s;
}
function rect(slide,x,y,w,h,fill=C.panel,line='none',radius=false) {
  return slide.shapes.add({geometry:radius?'roundRect':'rect',position:{left:x,top:y,width:w,height:h},fill,line:{style:'solid',fill:line,width:line==='none'?0:1}});
}
function rule(slide,x,y,w,color=C.line){rect(slide,x,y,w,2,color);}
function base(title,num,kicker='ASSIGNMENT 3 / PROJECT DOCUMENT ASSISTANT'){
  const s=P.slides.add();s.background.fill=C.white;
  text(s,kicker,50,24,750,28,17,true,C.muted);
  text(s,title,50,66,1160,92,41,true,C.ink);
  rule(s,50,163,1180);
  text(s,String(num).padStart(2,'0'),1165,665,65,25,15,false,C.muted,'right');
  return s;
}
function body(slide,value,x,y,w,h,size=24,color=C.ink){return text(slide,value,x,y,w,h,size,false,color);}
function tag(slide,value,x,y){text(slide,value,x,y,350,28,16,true,C.blue);}

// 1 — Cover: the core proposition.
{
 const s=P.slides.add();s.background.fill=C.white;
 text(s,'FULL STACK DEVELOPER CASE STUDY  /  ASSIGNMENT 3',50,36,1150,38,18,true,C.muted);
 text(s,'Project document\nassistant',50,166,1000,220,74,true,C.ink);
 rect(s,50,434,110,8,C.blue);
 body(s,'Cited answers. Current rules. Package-safe retrieval.',50,477,1050,75,30);
 body(s,'Working demo with eight fictional PDFs and a 27-question evaluation.',50,592,1050,38,20,C.muted);
}
// 2 — Problem.
{
 const s=base('Engineers need the rule in force, with proof',2);
 body(s,'Searching hundreds of PDF pages by hand creates three avoidable errors.',50,192,1130,56,27);
 const cols=[
  ['Slow lookup','A clause or test table can be buried across contracts, manuals and minutes.'],
  ['Stale decisions','A later circular may amend the wording that appears in the specification.'],
  ['Restricted context','Package-specific minutes must never reach another package’s engineer.']
 ];
 cols.forEach(([h,b],i)=>{let x=50+i*405;tag(s,`0${i+1}`,x,286);text(s,h,x,326,360,48,29,true);body(s,b,x,391,350,170,23);if(i<2)rect(s,x+380,287,1,278,C.line);});
}
// 3 — Workflow.
{
 const s=base('One flow connects upload, retrieval and evidence',3);
 const steps=[
  ['01  ADMIN UPLOAD','Metadata + PDF enter a durable queue. Index status is visible.'],
  ['02  PAGE INDEX','Text, OCR and table chunks keep page numbers and highlight boxes.'],
  ['03  ENGINEER ASKS','Search filters access first, resolves amendments, then cites source pages.']
 ];
 steps.forEach(([h,b],i)=>{const x=50+i*401;rect(s,x,242,360,292,C.panel);text(s,h,x+23,266,313,42,22,true,C.ink);body(s,b,x+23,327,307,145,23);if(i<2)text(s,'→',x+365,335,32,45,31,true,C.blue);});
 body(s,'A click opens the PDF page with the retrieved passage highlighted.',50,585,1120,51,25);
}
// 4 — Architecture.
{
 const s=base('The server owns every access and citation decision',4);
 const boxes=[['PDF','validate'],['Indexer','text / OCR / tables'],['SQLite FTS5','authorized search'],['Rule engine','as-on + circulars'],['Answer','source citations']];
 boxes.forEach(([h,b],i)=>{const x=50+i*238;rect(s,x,230,211,170,C.panel);text(s,h,x+16,250,180,47,25,true);body(s,b,x+16,313,179,63,19);if(i<4)text(s,'→',x+212,289,27,43,27,true,C.blue);});
 rule(s,50,455,1180);
 text(s,'No source, no answer',50,484,390,55,31,true);
 body(s,'The optional model selects an extract. The server writes the cited answer from retrieved text.',465,484,725,100,24);
}
// 5 — Data model and roles.
{
 const s=base('Documents, versions and permissions stay explicit',5);
 const left=[['documents','status, dates, package, amendment, replacement'],['chunks','page, clause, text, kind, highlight rectangles'],['chunk_fts','search index over current searchable text'],['messages + feedback','conversation history and user ratings']];
 left.forEach(([h,b],i)=>{let y=220+i*83;text(s,h,50,y,260,38,25,true);body(s,b,322,y,475,46,21);rule(s,50,y+59,745);});
 rect(s,835,218,365,353,C.panel);
 text(s,'Who can see what',860,244,310,55,29,true);
 body(s,'Engineer 1  →  all + PKG-1\nEngineer 2  →  all + PKG-2\nHead office  →  all packages\nAdmin  →  uploads + feedback',860,317,310,210,23);
}
// 6 — Amendment example.
{
 const s=base('The amended WMM rule wins on 1 May 2025',6);
 rect(s,50,221,540,350,C.panel);
 tag(s,'BASE CLAUSE',73,245);
 body(s,'“At least 98% of maximum dry density.”',73,284,485,94,27);
 body(s,'Technical Specification, page 2',73,379,480,43,20,C.muted);
 tag(s,'CIRCULAR 06',73,450);
 body(s,'“At least 99% of maximum dry density.”',73,487,486,82,27);
 text(s,'→',620,360,55,53,42,true,C.blue);
 rect(s,710,224,480,310,'#EAF5FF');
 text(s,'As on 30 Apr',738,257,230,40,25,true);body(s,'98% applies',738,299,345,48,28);
 rule(s,738,368,420,'#A5C9E9');
 text(s,'As on 1 May',738,396,230,40,25,true);body(s,'99% applies',738,438,345,48,28);
 body(s,'Both source pages are cited in the current answer.',50,602,1110,42,23);
}
// 7 — Security.
{
 const s=base('Package filtering happens before the model sees text',7);
 rect(s,50,221,544,364,C.panel);
 tag(s,'ENGINEER 1 / PKG-1',78,250);
 text(s,'Accessible',78,302,450,54,30,true);
 body(s,'Contract, specification, quality manual, circulars and PKG-1 minutes.',78,374,460,150,24);
 rect(s,636,221,544,364,'#EAF5FF');
 tag(s,'PKG-2 MINUTES',664,250);
 text(s,'Not retrieved',664,302,450,54,30,true);
 body(s,'No passage is sent to the model. Direct PDF and chunk URLs return 404.',664,374,462,150,24);
 body(s,'The SQL search predicate checks active version, effective date and package ownership.',50,614,1120,47,22);
}
// 8 — Variants.
{
 const s=base('The build covers all four listed variants',8);
 const items=[
  ['A  Exact clause','Clause numbers get a direct lookup boost; source wording is returned verbatim.'],
  ['B  Table answer','A full table is one chunk. The answer shows its header and matching row.'],
  ['C  As-on date','Search excludes documents and circulars not effective on the chosen date.'],
  ['D  Equal-rank conflict','Two same-type clauses without an amendment are shown with both dates.']
 ];
 items.forEach(([h,b],i)=>{const x=50+(i%2)*592,y=220+Math.floor(i/2)*198;rect(s,x,y,548,169,i%2?'#EAF5FF':C.panel);text(s,h,x+22,y+19,510,48,27,true);body(s,b,x+22,y+74,501,79,22);});
}
// 9 — Evaluation.
{
 const s=base('Sample evaluation finds and cites every target page',9);
 const vals=[['27 / 27','Top-5 page recall'],['27 / 27','Answer citation accuracy'],['8','Automated rule tests']];
 vals.forEach(([v,h],i)=>{let x=50+i*401;rect(s,x,245,360,296,C.panel);text(s,v,x+24,291,310,105,53,true,C.ink);body(s,h,x+24,413,304,86,24);});
 body(s,'Measured on 27 questions against eight fictional PDFs. Real project accuracy needs separate evaluation.',50,583,1160,68,21,C.muted);
}
// 10 — Panel scenarios.
{
 const s=base('The hidden panel cases have visible outcomes',10);
 const rows=[
  ['Circular-only answer','Use the effective amendment and cite base + circular.'],
  ['Restricted minutes','Return no restricted passage or file, including direct API calls.'],
  ['No answer in PDFs','Say “could not find it” and show closest authorized passages.'],
  ['Scanned page / table','OCR image-only page; keep a table row with its header.'],
  ['Corrected replacement','Old index deactivates at upload; prior chat answers invalidate.']
 ];
 rows.forEach(([h,b],i)=>{const y=210+i*87;text(s,String(i+1).padStart(2,'0'),50,y,50,45,22,true,C.blue);text(s,h,112,y,370,46,24,true);body(s,b,490,y,690,55,22);rule(s,50,y+65,1130);});
}
// 11 — Run and handoff.
{
 const s=base('Run it locally, then deploy the same container',11);
 tag(s,'ONE COMMAND',50,226);
 rect(s,50,273,1140,95,'#EAF5FF');
 text(s,'docker compose up --build',77,286,1080,69,34,true);
 const lines=[
  ['1','Open localhost:8000 and sign in with the README demo accounts.'],
  ['2','Run pytest and evaluate.py; inspect the 27-question results.'],
  ['3','Push the repo, deploy the Dockerfile on Render and mount /app/data.'],
  ['4','Set the panel’s OPENAI_API_KEY and replace samples with project PDFs.']
 ];
 lines.forEach(([n,t],i)=>{const y=405+i*57;text(s,n,50,y,30,40,21,true,C.blue);body(s,t,90,y,1095,43,22);});
}

await fs.mkdir(path.dirname(OUT),{recursive:true});await fs.mkdir(QA,{recursive:true});
for(const [i,s] of P.slides.items.entries()){
  const png=await P.export({slide:s,format:'png',scale:1});
  await fs.writeFile(path.join(QA,`slide-${String(i+1).padStart(2,'0')}.png`),new Uint8Array(await png.arrayBuffer()));
  const layout=await s.export({format:'layout'});
  await fs.writeFile(path.join(QA,`slide-${String(i+1).padStart(2,'0')}.json`),await layout.text());
}
const pptx=await PresentationFile.exportPptx(P);await pptx.save(OUT);
console.log(OUT);
