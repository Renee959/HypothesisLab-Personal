import {arbitrate} from './arbitration.js';
import {documentSearch} from './evidence.js';

export const source='https://arxiv.org/pdf/1512.03385#page=5';
export const title='Deep Residual Learning for Image Recognition';
// Top-1 error in hundredths of a percentage point. He et al., Table 2, p. 5.
export const rows=[{depth:18,plain:2794,residual:2788},{depth:34,plain:2854,residual:2503}];
export const pct=n=>(n/100).toFixed(2);
export const choices=[
 {id:'mixed',a:18,b:34,label:'跨深度比较'},
 {id:'34',a:34,b:34,label:'固定 34 层'},
 {id:'18',a:18,b:18,label:'固定 18 层'}
];
const fragments=[
 ['表 2 · 第 5 页',rows.map(x=>x.depth+' 层普通网络与残差网络的 Top-1 错误率分别为 '+pct(x.plain)+'% 和 '+pct(x.residual)+'%。同深度下，残差网络没有增加参数。').join(' ')],
 ['§4.1 · 第 4 页','ImageNet 2012 分类实验使用 1000 个类别，验证集包含 5 万张图像。表 2 使用验证集，不能把表中数字称为测试集结果。'],
 ['§3.4 · 第 4 页','论文比较实验使用 10-crop 测试，训练采用 SGD，初始学习率 0.1，批大小 256。对比模型时须保持相同的评估口径。']
];
export const docs=fragments.map(([locator,text],i)=>({id:'paper'+i,name:title,kind:'md',chunks:[{id:'chunk'+i,text,locator}],url:source}));
export function compare(id){
 const spec=choices.find(x=>x.id===id);
 if(!spec)throw Error('未知对照');
 const {a,b}=spec,plain=rows.find(x=>x.depth===a).plain,residual=rows.find(x=>x.depth===b).residual;
 const gap=pct(plain-residual),confounded=a!==b;
 const pair='普通网络 '+a+' 层 → ResNet '+b+' 层';
 const conclusion=confounded?'两组相差 '+gap+' 个百分点。深度与连接方式同时改变，只能描述两组的差异。':
  '在 '+a+' 层、相同评估条件下，ResNet 的 Top-1 错误率比普通网络低 '+gap+' 个百分点。';
 return {...spec,plain,residual,gap,confounded,pair,conclusion};
}
export const draft=compare('mixed');
export const plan={
 question:'残差连接能否降低 ImageNet 分类错误率？',
 comparison:draft.pair,controls:'网络层数、训练设置和评估方式',dataset:'ImageNet 2012',
 split:'验证集',training:'SGD，批大小 256',metrics:'Top-1 错误率，10-crop 测试'
};
export const claim='残差连接使错误率下降了 '+draft.gap+' 个百分点。';
export function review(){
 const sources=documentSearch(plan,docs);
 const quote={source_id:'plan:comparison',kind:'plan',name:'演示草稿',locator:'对照组',quote:plan.comparison};
 const propose=(id,dimension,severity,title,recommendation)=>({
   id,dimension,field:'comparison',judgment:'potential',severity,title,recommendation,evidence:[quote]
 });
 const findings=[
  propose('method','method','high','深度和连接方式同时改变，归因存在混杂','改用相同深度的普通网络作为基线，再比较残差连接。'),
  propose('repro','repro','medium','多个变量同时变化，复核时难以分离贡献','可以保留这组结果作描述性对比，但应删去单一因素的归因。')
 ];
 return {sources,issues:arbitrate(findings),findings};
}
export function report(id){
 const result=compare(id),{issues,sources}=review();
 return ['# ResNet 对照实验审查记录','',title+' · He 等 · CVPR 2016','[原文表 2]('+source+')','',
  '## 待审草稿','',draft.pair+'。'+claim,'','## 视角意见与裁决','',
  ...issues.flatMap(issue=>['- 分歧依据　'+issue.reason,...issue.proposals.map(p=>'- '+(p.dimension==='method'?'方法':'复现')+'　'+p.title+'。'+p.recommendation)]),
  '- 数据　ImageNet 2012 验证集','- 指标　Top-1 错误率，10-crop 测试','',
  '## 采用的对照','',result.pair+'，'+pct(result.plain)+'% → '+pct(result.residual)+'%。',result.conclusion,'',
  '## 论文依据（中文转述）','',...sources.map(s=>'- '+s.locator+'　'+s.text),'',
  '本记录为教学演示。审查意见为预设，表中数字来自原论文，未重新训练模型。错误归因来自演示草稿。'].join('\n');
}
