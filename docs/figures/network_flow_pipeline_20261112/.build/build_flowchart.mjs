import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { FileBlob, Presentation, PresentationFile } from '@oai/artifact-tool';

const ROOT = '/home/bing6866/work/bing_work/robosim5g';
const workspaceDir = path.join(ROOT, 'docs/figures/network_flow_pipeline_20261112');
const TMP_DIR = path.join(workspaceDir, '.build');
const outputDir = path.join(workspaceDir, 'output');
const SKILL_DIR = '/home/bing6866/.codex/plugins/cache/openai-primary-runtime/presentations/26.1111.10930/skills/presentations';
const RUNTIME_PYTHON = '/home/bing6866/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3';
const stem = '网络监视插件_数据采集与显示流程';
const font = 'Noto Sans CJK SC';
const W = 1600, H = 900;
const C = {
  ink: '#19365A', primary: '#4472C4', muted: '#667085', border: '#B7C8E3',
  white: '#FFFFFF', tint: '#F1F5FB', gui: '#F8FAFD', accent: '#9B651B', pale: '#FFF6E8',
};

await fs.mkdir(TMP_DIR, {recursive: true});
await fs.mkdir(outputDir, {recursive: true});

const presentation = Presentation.create({slideSize: {width: W, height: H}});
const slide = presentation.slides.add();
slide.background.fill = C.white;
const svg = [];
const labelRecords = [];
const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');

function rect(name, x, y, w, h, fill=C.white, stroke=C.border, sw=1.7, radius=0) {
  const shape = slide.shapes.add({
    name, geometry: radius ? 'roundRect' : 'rect',
    position: {left:x, top:y, width:w, height:h}, fill,
    line: {style:'solid', fill:stroke, width:sw},
    ...(radius ? {borderRadius:radius} : {}),
  });
  svg.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${radius}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}"/>`);
  return shape;
}

function text(name, value, x, y, w, h, size=28, color=C.ink, bold=false, align='left') {
  const shape = slide.shapes.add({
    name, geometry:'textbox', position:{left:x,top:y,width:w,height:h},
    fill:'none', line:{fill:'none',width:0},
  });
  shape.text = value;
  shape.text.style = {
    typeface:font, fontSize:size, bold, color, alignment:align,
    verticalAlignment:'middle', insets:0, autoFit:'none', wrap:'none',
  };
  const anchor=align==='center'?'middle':align==='right'?'end':'start';
  const tx=align==='center'?x+w/2:align==='right'?x+w:x;
  svg.push(`<text x="${tx}" y="${y+h/2}" font-family="'${font}', sans-serif" font-size="${size}" font-weight="${bold?700:400}" text-anchor="${anchor}" dominant-baseline="central" fill="${color}">${esc(value)}</text>`);
  labelRecords.push({name,value,x,y,w,h,size,bold});
  return shape;
}

function line(name, x1, y1, x2, y2, {color=C.primary, width=2.6, dashed=false, arrow=false}={}) {
  const shape = slide.shapes.add({
    name, geometry:'connector', kind:'straight',
    position:{left:Math.min(x1,x2),top:Math.min(y1,y2),width:Math.abs(x2-x1),height:Math.abs(y2-y1),
      ...(x2<x1?{horizontalFlip:true}:{}), ...(y2<y1?{verticalFlip:true}:{})},
    line:{style:dashed?'dashed':'solid',fill:color,width},
    ...(arrow?{tail:{type:'triangle',width:'med',length:'med'}}:{}),
  });
  svg.push(`<path d="M ${x1} ${y1} L ${x2} ${y2}" fill="none" stroke="${color}" stroke-width="${width}"${dashed?' stroke-dasharray="9 7"':''}${arrow?` marker-end="url(#arrow-${dashed?'control':'data'})"`:''}/>`);
  return shape;
}

// Functional GUI boundary. The host-side collector and JSON remain outside it.
rect('Gazebo GUI boundary',963,205,580,555,C.gui,C.border,1.7,8);
text('slide title','Gazebo 网络监视插件工作流程',64,59,960,76,50,C.ink,true);
line('title rule',64,157,1536,157,{color:C.primary,width:2});
text('host label','宿主机',64,220,240,45,32,C.ink,true);
text('GUI label','Gazebo GUI',990,232,500,44,32,C.ink,true);
text('plugin name','NetworkFlowPlugin',990,280,500,40,28,C.primary,true);

// Launch / deployment path.
rect('launch.py',365,225,250,110,C.primary,C.primary,1.7,7);
text('launch title','启动器 launch.py',379,242,222,40,28,C.white,true,'center');
text('launch body','统一启动与部署',379,286,222,32,25,C.white,false,'center');
line('deploy plugins',615,280,963,280,{dashed:true,arrow:true});
text('deployment label','编译、部署 C++ / QML 插件',626,238,326,33,23,C.primary,false,'center');
line('launch collector',490,335,490,406,{dashed:true,arrow:true});
text('collector startup label','启动后台进程',510,352,184,33,24,C.primary);

// Three named sources converge into the collector.
text('source heading','采集来源',64,341,240,35,25,C.muted,true);
const sources=[
  {name:'Docker',y:392,title:'Docker 容器',body:'运行状态'},
  {name:'UE TUN',y:502,title:'UE TUN 接口',body:'累计收发计数'},
  {name:'Passive observer',y:612,title:'被动观察器',body:'目标链路上下行计数'},
];
for (const s of sources) {
  rect(s.name+' source',64,s.y,240,80,C.white,C.border,1.7,5);
  text(s.name+' title',s.title,76,s.y+7,216,33,27,C.ink,true,'center');
  text(s.name+' metric',s.body,76,s.y+42,216,30,23,C.muted,false,'center');
  line(s.name+' input',304,s.y+40,335,s.y+40,{color:C.primary,width:2.6});
}
line('source bus',335,432,335,652,{color:C.primary,width:2.6});
line('collector input',335,542,365,542,{arrow:true});

rect('collector.py',365,406,250,270,C.tint,C.primary,2,7);
text('collector title','collector.py',381,428,218,43,31,C.primary,true,'center');
text('collector action 1','读取状态与计数',381,496,218,38,27,C.ink,false,'center');
text('collector action 2','管理被动观察器',381,544,218,38,27,C.ink,false,'center');
text('collector action 3','汇总上下行统计',381,592,218,38,27,C.ink,false,'center');

// Snapshot transfer is deliberately distinct from the startup arrows.
line('write snapshot',615,542,715,542,{arrow:true});
text('write label','定期写入',619,493,92,32,23,C.primary,false,'center');
rect('live.json',715,487,180,110,C.pale,C.accent,1.8,7);
text('snapshot file','live.json',724,502,162,38,31,C.accent,true,'center');
text('snapshot meaning','实时快照',724,550,162,32,25,C.ink,false,'center');
line('read snapshot',895,542,990,542,{arrow:true});
text('read label','定时读取',897,493,91,32,23,C.primary,false,'center');

rect('C++ bridge',990,406,230,270,C.white,C.primary,2,7);
text('C++ title','C++ 数据桥接',1003,428,204,43,28,C.primary,true,'center');
text('C++ action 1','QTimer 定时读取',1003,496,204,38,25,C.ink,false,'center');
text('C++ action 2','校验 JSON 快照',1003,544,204,38,25,C.ink,false,'center');
text('C++ action 3','更新界面属性',1003,592,204,38,27,C.ink,false,'center');
line('property notification',1220,542,1290,542,{arrow:true});
text('notification label','通知',1226,493,58,32,23,C.primary,false,'center');

rect('QML presentation',1290,406,230,270,C.white,C.primary,2,7);
text('QML title','QML 界面刷新',1303,428,204,43,28,C.primary,true,'center');
text('QML action 1','文字与颜色',1303,496,204,38,27,C.ink,false,'center');
text('QML action 2','流向连线',1303,544,204,38,27,C.ink,false,'center');
text('QML action 3','统计面板',1303,592,204,38,27,C.ink,false,'center');
text('GUI update relationship','属性变化驱动界面更新',990,701,530,37,25,C.muted,false,'center');

// Legend and one presentation-ready explanation.
line('legend control',1044,117,1093,117,{dashed:true,arrow:true});
text('legend control label','启动 / 部署',1109,100,158,33,22,C.muted);
line('legend data',1310,117,1359,117,{arrow:true});
text('legend data label','数据更新',1375,100,151,33,22,C.muted);
line('footer rule',64,798,1536,798,{color:C.border,width:1.3});
text('slide explanation','后台采集生成快照，GUI 插件读取快照并刷新展示',64,814,1472,46,29,C.ink,false,'center');

const alt='宿主机 launch.py 编译部署插件并启动 collector.py。collector.py 收集 Docker 容器状态、UE TUN 累计计数与被动观察器的链路上下行计数，定期写入 live.json。Gazebo GUI 的 NetworkFlowPlugin 通过 C++ 定时读取校验快照、更新属性并发出通知，由 QML 刷新文字、颜色、连线与统计面板。虚线表示启动部署，实线表示数据更新。';
const svgText=`<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900" viewBox="0 0 1600 900" role="img" aria-labelledby="title desc">
<title id="title">Gazebo 网络监视插件工作流程</title>
<desc id="desc">${esc(alt)}</desc>
<defs>
<marker id="arrow-data" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto" markerUnits="userSpaceOnUse"><path d="M 0 0 L 9 5 L 0 10 Z" fill="${C.primary}"/></marker>
<marker id="arrow-control" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto" markerUnits="userSpaceOnUse"><path d="M 0 0 L 9 5 L 0 10 Z" fill="${C.primary}"/></marker>
</defs>
<rect width="1600" height="900" fill="white"/>
${svg.join('\n')}
</svg>\n`;
await fs.writeFile(path.join(outputDir,stem+'.svg'),svgText);
await fs.writeFile(path.join(TMP_DIR,'text-layout.json'),JSON.stringify(labelRecords,null,2));
slide.speakerNotes.text = `图意：${alt}\n讲解建议：先讲虚线启动部署，再沿实线介绍采集、快照传递与显示。\n来源：用户提供的实现流程。文件职责已对照本地 tools/network_flow/launch.py、tools/network_flow/collector.py、phine-plugins/src/phine_plugins/src/NetworkFlowPlugin.{cc,hh,qml}。\n本图展示监视插件内部工作流程，箭头表示采集结果与属性通知的传递。`;

const draft = path.join(TMP_DIR,'candidate-final.pptx');
await (await PresentationFile.exportPptx(presentation)).save(draft);
console.log('Draft exported:',draft);
try {
  const blob = await presentation.export({slide,format:'png',scale:2});
  await fs.writeFile(path.join(outputDir,stem+'.png'),new Uint8Array(await blob.arrayBuffer()));
  console.log('PNG rendered');
} catch(error) {
  console.error('Native rendering failed:',error.message);
  await fs.writeFile(path.join(TMP_DIR,'render-error.txt'),String(error.stack));
}
await fs.writeFile(path.join(TMP_DIR,'slide-layout.json'),await (await slide.export({format:'layout'})).text());

const {finalizePresentation} = await import(pathToFileURL(path.join(SKILL_DIR,'container_tools/artifact_tool_utils.mjs')).href);
const finalPath=path.join(outputDir,stem+'_可编辑.pptx');
const result=await finalizePresentation({
  workspaceDir, candidatePath:draft, finalPath,
  pythonExecutable:RUNTIME_PYTHON,
  integrityValidatorPath:path.join(SKILL_DIR,'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath:path.join(SKILL_DIR,'container_tools/inspect_presentation_layout_geometry.py'),
  layoutArgs:['--expected-slide-size-emu','15240000,8572500','--validate-bullet-geometry','--validate-heading-fit'],
  explicitTotalSlideCount:1,
  requiredNativeTableOwnerSlides:[],
  requiredNativeChartOwnerSlides:[],
  fontPolicy:{basis:'design',families:[font]},
  verifyArtifactToolImport:true,
  receiptPath:path.join(TMP_DIR,'validation-final.json'),
});
console.log('Finalized:',JSON.stringify(result));
const finalDeck=await PresentationFile.importPptx(await FileBlob.load(finalPath));
const finalSlide=finalDeck.slides.items[0];
const finalPreview=await finalDeck.export({slide:finalSlide,format:'png',scale:2});
await fs.writeFile(path.join(outputDir,stem+'.png'),new Uint8Array(await finalPreview.arrayBuffer()));
console.log('Final PPTX reimported and rendered.');
