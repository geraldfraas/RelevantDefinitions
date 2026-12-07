// PDF text reader with no library. Lifted from geraldfraas/NE-Redliner (app.html, PDF reader) and kept as
// close to the original as possible so fixes can flow both ways. Only the export and pdfToText are new.

import { INS_START, INS_END, DEL_START, DEL_END, withoutMarks } from "./marks.js";

export const PDFR=(()=>{
const WSP=new Set([0,9,10,12,13,32]), DELIM='()<>[]{}/%';
const NUM=/[+-]?(?:\d+\.?\d*|\.\d+)/y, REF=/\s+(\d+)\s+R(?![A-Za-z])/y, OBJ=/(\d+)\s+(\d+)\s+obj/y;
const latin=u8=>{let s='';for(let i=0;i<u8.length;i+=8192)s+=String.fromCharCode.apply(null,u8.subarray(i,i+8192));return s;};
function skip(s,i){for(;;){const c=s.charCodeAt(i);if(c===37){while(i<s.length){const d=s.charCodeAt(i);if(d===10||d===13)break;i++;}}else if(WSP.has(c))i++;else return i;}}
function parse(s,i,refs){
  i=skip(s,i); const ch=s[i];
  if(i>=s.length) throw new Error('unexpected end');
  if(ch==='/'){let j=i+1;while(j<s.length&&!WSP.has(s.charCodeAt(j))&&!DELIM.includes(s[j]))j++;
    return [{name:s.slice(i+1,j).replace(/#([0-9a-fA-F]{2})/g,(_,h)=>String.fromCharCode(parseInt(h,16)))},j];}
  if(ch==='<'&&s[i+1]==='<'){const d={};i+=2;for(;;){i=skip(s,i);if(s[i]==='>'&&s[i+1]==='>'){i+=2;break;}
    const [k,j]=parse(s,i,refs);const [v,j2]=parse(s,j,refs);d[k.name]=v;i=j2;}return [d,i];}
  if(ch==='<'){const j=s.indexOf('>',i);let h=s.slice(i+1,j).replace(/\s+/g,'');if(h.length%2)h+='0';
    const b=new Uint8Array(h.length/2);for(let k=0;k<b.length;k++)b[k]=parseInt(h.substr(2*k,2),16);return [{str:b},j+1];}
  if(ch==='('){const out=[];let depth=1;i++;
    while(i<s.length&&depth>0){let c=s[i];
      if(c==='\\'){const n=s[i+1];i+=2;
        if(n==='n')out.push(10);else if(n==='r')out.push(13);else if(n==='t')out.push(9);else if(n==='b')out.push(8);else if(n==='f')out.push(12);
        else if(/[0-7]/.test(n)){let o=n;while(o.length<3&&/[0-7]/.test(s[i])){o+=s[i];i++;}out.push(parseInt(o,8)&255);}
        else if(n==='\r'){if(s[i]==='\n')i++;}else if(n==='\n'){}else out.push(n.charCodeAt(0));continue;}
      if(c==='(')depth++;else if(c===')'){depth--;if(!depth){i++;break;}}
      out.push(c.charCodeAt(0));i++;}
    return [{str:Uint8Array.from(out)},i];}
  if(ch==='['){const a=[];i++;for(;;){i=skip(s,i);if(s[i]===']'){i++;break;}const [v,j]=parse(s,i,refs);a.push(v);i=j;}return [a,i];}
  NUM.lastIndex=i; const m=NUM.exec(s);
  if(m){let j=i+m[0].length;const n=parseFloat(m[0]);
    if(refs&&/^\d+$/.test(m[0])){REF.lastIndex=j;const r=REF.exec(s);if(r)return [{ref:parseInt(m[0]),gen:parseInt(r[1])},j+r[0].length];}
    return [n,j];}
  let j=i;while(j<s.length&&!WSP.has(s.charCodeAt(j))&&!DELIM.includes(s[j]))j++;
  if(j===i)j=i+1;
  const w=s.slice(i,j); return [w==='true'?true:w==='false'?false:w==='null'?null:{kw:w},j];
}
async function inflate(u8){
  if(typeof DecompressionStream==='undefined') throw new Error('This browser cannot unpack PDF streams');
  const st=new Blob([u8]).stream().pipeThrough(new DecompressionStream('deflate'));
  return new Uint8Array(await new Response(st).arrayBuffer());
}
function unpredict(d,parms){
  const pr=parms.Predictor||1; if(pr<10) return d;
  const cols=parms.Columns||1, bpp=Math.max(1,Math.ceil((parms.Colors||1)*(parms.BitsPerComponent||8)/8)), rb=Math.ceil(cols*(parms.Colors||1)*(parms.BitsPerComponent||8)/8);
  const rows=Math.floor(d.length/(rb+1)), out=new Uint8Array(rows*rb);
  for(let r=0;r<rows;r++){const ft=d[r*(rb+1)];
    for(let c=0;c<rb;c++){const x=d[r*(rb+1)+1+c], a=c>=bpp?out[r*rb+c-bpp]:0, b=r?out[(r-1)*rb+c]:0, cc=(r&&c>=bpp)?out[(r-1)*rb+c-bpp]:0;
      let v=x; if(ft===1)v=x+a;else if(ft===2)v=x+b;else if(ft===3)v=x+((a+b)>>1);
      else if(ft===4){const p=a+b-cc,pa=Math.abs(p-a),pb=Math.abs(p-b),pc=Math.abs(p-cc);v=x+(pa<=pb&&pa<=pc?a:pb<=pc?b:cc);}
      out[r*rb+c]=v&255;}}
  return out;
}
class Reader{
  constructor(u8){this.u8=u8;this.s=latin(u8);this.x=new Map();this.cache=new Map();this.trailer=null;this.fonts=new Map();this.os=new Map();}
  async init(){
    const s=this.s,k=s.lastIndexOf('startxref'); if(k<0) throw new Error('This does not look like a PDF file');
    let off=parseInt(s.slice(k+9).trim().split(/\s+/)[0]); const seen=new Set();
    while(off!=null&&!isNaN(off)&&!seen.has(off)){seen.add(off);off=await this.readXref(off);}
    if(!this.trailer||!this.trailer.Root) throw new Error('Could not find the PDF catalog');
  }
  async readXref(off){
    const s=this.s; let i=skip(s,off);
    if(s.startsWith('xref',i)){
      i+=4;
      for(;;){i=skip(s,i); if(s.startsWith('trailer',i)){i+=7;break;}
        const [a,j]=parse(s,i);const [n,j2]=parse(s,j);i=j2;
        for(let k=0;k<n;k++){i=skip(s,i);const o=parseInt(s.substr(i,10)),t=s[i+17];i+=18;
          if(t==='n'&&!this.x.has(a+k))this.x.set(a+k,{t:1,o});}}
      const [d]=parse(s,i,true); if(!this.trailer)this.trailer=d;
      if(d.XRefStm!=null) await this.readXref(d.XRefStm);
      return d.Prev;
    }
    const r=await this.readAt(off), d=r.dict, data=await this.decode(r);
    if(!this.trailer)this.trailer=d;
    const W=d.W, idx=d.Index||[0,d.Size]; let p=0;
    const rd=n=>{let v=0;for(let k=0;k<n;k++)v=v*256+data[p++];return v;};
    for(let q=0;q<idx.length;q+=2)for(let k=0;k<idx[q+1];k++){
      const t=W[0]?rd(W[0]):1,a=rd(W[1]),b=rd(W[2]);
      if(!this.x.has(idx[q]+k)){if(t===1)this.x.set(idx[q]+k,{t:1,o:a});else if(t===2)this.x.set(idx[q]+k,{t:2,stm:a,i:b});}}
    return d.Prev;
  }
  async readAt(off){
    const s=this.s; let i=skip(s,off); OBJ.lastIndex=i; const m=OBJ.exec(s); if(!m) throw new Error('bad object at '+off);
    i+=m[0].length; let [val,j]=parse(s,i,true); j=skip(s,j);
    if(val&&typeof val==='object'&&!Array.isArray(val)&&s.startsWith('stream',j)){
      j+=6; if(s[j]==='\r'&&s[j+1]==='\n')j+=2;else if(s[j]==='\n'||s[j]==='\r')j++;
      let len=await this.res(val.Length);
      if(typeof len!=='number'||s.substr(j+len,20).search(/endstream/)<0){const e=s.indexOf('endstream',j);len=e-j;if(s[j+len-1]==='\n')len--;if(s[j+len-1]==='\r')len--;}
      return {num:parseInt(m[1]),dict:val,data:this.u8.subarray(j,j+len),stream:true};
    }
    return {num:parseInt(m[1]),val};
  }
  async getObj(n){
    if(this.cache.has(n)) return this.cache.get(n);
    const e=this.x.get(n); let out=null;
    if(e&&e.t===1){const r=await this.readAt(e.o);out=r.stream?r:r.val;}
    else if(e&&e.t===2){let os=this.os.get(e.stm);
      if(!os){const st=await this.getObj(e.stm);const data=await this.decode(st);const txt=latin(data);const N=st.dict.N,F=st.dict.First;
        const hdr=[];let p=0;for(let k=0;k<N*2;k++){const [v,j]=parse(txt,p);hdr.push(v);p=j;}
        os={txt,F,hdr};this.os.set(e.stm,os);}
      const num=os.hdr[2*e.i],o=os.hdr[2*e.i+1];[out]=parse(os.txt,os.F+o,true);}
    this.cache.set(n,out); return out;
  }
  async res(v){let d=0;while(v&&typeof v==='object'&&v.ref!==undefined&&d++<20)v=await this.getObj(v.ref);return v;}
  async decode(st){
    let f=await this.res(st.dict.Filter); if(f==null) return st.data; const fl=Array.isArray(f)?f:[f];
    let pm=await this.res(st.dict.DecodeParms); const pms=Array.isArray(pm)?pm:[pm];
    let d=st.data;
    for(let k=0;k<fl.length;k++){const nm=(await this.res(fl[k])).name;
      if(nm==='FlateDecode'||nm==='Fl'){d=await inflate(d);const p=await this.res(pms[k]);if(p&&typeof p==='object')d=unpredict(d,{Predictor:await this.res(p.Predictor),Columns:await this.res(p.Columns),Colors:await this.res(p.Colors),BitsPerComponent:await this.res(p.BitsPerComponent)});}
      else throw new Error('Unsupported PDF stream filter: '+nm);}
    return d;
  }
  async pages(){
    const root=await this.res(this.trailer.Root), out=[];
    const walk=async(node,inh)=>{node=await this.res(node);const i2={...inh};
      for(const k of ['Resources','MediaBox'])if(node[k]!==undefined)i2[k]=node[k];
      const kids=await this.res(node.Kids);
      if(kids)for(const kid of kids)await walk(kid,i2);else out.push({node,inh:i2});};
    await walk(root.Pages,{}); return out;
  }
  async loadFont(ref){
    const key=ref&&ref.ref!==undefined?ref.ref:null; if(key!=null&&this.fonts.has(key))return this.fonts.get(key);
    const f=await this.res(ref), sub=(await this.res(f.Subtype)).name;
    let base=((await this.res(f.BaseFont))||{}).name||'';
    const info={bold:false,cmap:new Map(),w:new Map(),dw:600,bytes:1};
    if(sub==='Type0'){info.bytes=2;const d=await this.res((await this.res(f.DescendantFonts))[0]);
      base+=' '+(((await this.res(d.BaseFont))||{}).name||'');
      const dw=await this.res(d.DW); info.dw=typeof dw==='number'?dw:1000;
      const W=await this.res(d.W)||[];
      for(let i=0;i<W.length;){const a=await this.res(W[i]),b=await this.res(W[i+1]);
        if(Array.isArray(b)){for(let k=0;k<b.length;k++)info.w.set(a+k,await this.res(b[k]));i+=2;}
        else{const w=await this.res(W[i+2]);for(let c=a;c<=b&&c-a<70000;c++)info.w.set(c,w);i+=3;}}}
    else{const fc=await this.res(f.FirstChar),ws=await this.res(f.Widths);info.dw=600;
      if(Array.isArray(ws))for(let k=0;k<ws.length;k++)info.w.set(fc+k,await this.res(ws[k]));}
    info.bold=/bold/i.test(base);
    const tu=await this.res(f.ToUnicode);
    if(tu&&tu.stream){const txt=latin(await this.decode(tu));
      const hexs=h=>{let o='';for(let k=0;k+3<h.length+1;k+=4)o+=String.fromCharCode(parseInt(h.substr(k,4),16));return o;};
      for(const blk of txt.matchAll(/beginbfchar([\s\S]*?)endbfchar/g))
        for(const m of blk[1].matchAll(/<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>/g))info.cmap.set(parseInt(m[1],16),hexs(m[2]));
      for(const blk of txt.matchAll(/beginbfrange([\s\S]*?)endbfrange/g))
        for(const m of blk[1].matchAll(/<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*(<[0-9a-fA-F]+>|\[[^\]]*\])/g)){
          const lo=parseInt(m[1],16),hi=parseInt(m[2],16);
          if(m[3][0]==='<'){const base=hexs(m[3].slice(1,-1));
            for(let c=lo;c<=hi;c++)info.cmap.set(c,base.slice(0,-1)+String.fromCharCode(base.charCodeAt(base.length-1)+c-lo));}
          else{const arr=[...m[3].matchAll(/<([0-9a-fA-F]+)>/g)];for(let c=lo;c<=hi&&c-lo<arr.length;c++)info.cmap.set(c,hexs(arr[c-lo][1]));}}}
    if(key!=null)this.fonts.set(key,info); return info;
  }
  async content(page){
    const c=await this.res(page.node.Contents); const list=Array.isArray(c)?c:[c]; let out='';
    for(const r of list){const st=await this.res(r);out+=latin(await this.decode(st))+'\n';}
    return out;
  }
}
const mul=(A,B)=>[A[0]*B[0]+A[1]*B[2],A[0]*B[1]+A[1]*B[3],A[2]*B[0]+A[3]*B[2],A[2]*B[1]+A[3]*B[3],A[4]*B[0]+A[5]*B[2]+B[4],A[4]*B[1]+A[5]*B[3]+B[5]];
function cmyk(c,m,y,k){return [(1-c)*(1-k),(1-m)*(1-k),(1-y)*(1-k)];}
async function readPage(rd,page){
  const mb=(await Promise.all((await rd.res(page.inh.MediaBox)||[0,0,612,792]).map(v=>rd.res(v))));
  const H=mb[3]-mb[1], W=mb[2]-mb[0];
  const res=await rd.res(page.inh.Resources)||{}; const fdict=await rd.res(res.Font)||{}; const fonts={};
  for(const k of Object.keys(fdict)) fonts[k]=await rd.loadFont(fdict[k]);
  const s=await rd.content(page); const chars=[],lines=[];
  let ctm=[1,0,0,1,-mb[0],-mb[1]], stack=[], tm=[1,0,0,1,0,0], tlm=tm, font=null, size=1, tc=0, tw=0, th=1, tl=0, rise=0;
  let fill=[0,0,0], stroke=[0,0,0], path=[], rects=[], clip=false, cur=null, lw=1;
  const toDev=(x,y)=>[ctm[0]*x+ctm[2]*y+ctm[4],ctm[1]*x+ctm[3]*y+ctm[5]];
  const show=bytes=>{
    if(!font)return; const step=font.bytes;
    for(let i=0;i+step<=bytes.length;i+=step){
      const code=step===2?(bytes[i]<<8|bytes[i+1]):bytes[i];
      const w0=(font.w.has(code)?font.w.get(code):font.dw)/1000;
      const T=mul(tm,ctm), vs=Math.hypot(T[2],T[3])*size, hs=Math.hypot(T[0],T[1])*th;
      const txt=font.cmap.has(code)?font.cmap.get(code):(step===1?String.fromCharCode(code):'?');
      const y=T[5]+rise*Math.hypot(T[2],T[3]);
      chars.push({text:txt,x0:T[4],x1:T[4]+w0*size*hs,top:(H-y)-0.7*vs,size:vs,bold:font.bold,color:fill.slice()});
      const tx=(w0*size+tc+(step===1&&code===32?tw:0))*th; tm=mul([1,0,0,1,tx,0],tm);
    }
  };
  let i=0; const ops=[]; let args=[];
  while(true){
    i=skip(s,i); if(i>=s.length)break;
    if(s.startsWith('BI',i)&&/\s/.test(s[i+2]||' ')){const e=s.indexOf('EI',i+2);i=e<0?s.length:e+2;args=[];continue;}
    const [v,j]=parse(s,i,false); i=j;
    if(!(v&&typeof v==='object'&&v.kw!==undefined)){args.push(v);continue;}
    const op=v.kw, a=args; args=[];
    switch(op){
      case 'q':stack.push({ctm,fill,stroke,font,size,tc,tw,th,tl,rise,lw});break;
      case 'Q':{const t=stack.pop();if(t)({ctm,fill,stroke,font,size,tc,tw,th,tl,rise,lw}=t);break;}
      case 'cm':ctm=mul(a.slice(0,6),ctm);break;
      case 'w':lw=a[0];break;
      case 'BT':tm=[1,0,0,1,0,0];tlm=tm;break;
      case 'Tf':font=fonts[a[0].name]||null;size=a[1];break;
      case 'Tc':tc=a[0];break;case 'Tw':tw=a[0];break;case 'Tz':th=a[0]/100;break;case 'TL':tl=a[0];break;case 'Ts':rise=a[0];break;
      case 'Tm':tm=a.slice(0,6);tlm=tm;break;
      case 'Td':tlm=mul([1,0,0,1,a[0],a[1]],tlm);tm=tlm;break;
      case 'TD':tl=-a[1];tlm=mul([1,0,0,1,a[0],a[1]],tlm);tm=tlm;break;
      case 'T*':tlm=mul([1,0,0,1,0,-tl],tlm);tm=tlm;break;
      case 'Tj':show(a[0].str);break;
      case "'":tlm=mul([1,0,0,1,0,-tl],tlm);tm=tlm;show(a[0].str);break;
      case '"':tw=a[0];tc=a[1];tlm=mul([1,0,0,1,0,-tl],tlm);tm=tlm;show(a[2].str);break;
      case 'TJ':for(const e of a[0]){if(typeof e==='number')tm=mul([1,0,0,1,-e/1000*size*th,0],tm);else if(e&&e.str)show(e.str);}break;
      case 'rg':fill=a.slice(0,3);break;case 'g':fill=[a[0],a[0],a[0]];break;case 'k':fill=cmyk(...a);break;
      case 'RG':stroke=a.slice(0,3);break;case 'G':stroke=[a[0],a[0],a[0]];break;
      case 'm':path=[[[a[0],a[1]]]];cur=path[0];break;
      case 'l':if(!cur){cur=[[a[0],a[1]]];path=[cur];}else cur.push([a[0],a[1]]);break;
      case 're':rects.push(a.slice(0,4));break;
      case 'W':case 'W*':clip=true;break;
      case 'S':case 's':case 'B':case 'b':
        if(!clip)for(const sp of path)for(let k=0;k+1<sp.length;k++){const p=toDev(...sp[k]),q=toDev(...sp[k+1]);
          if(Math.abs(p[1]-q[1])<0.3)lines.push({x0:Math.min(p[0],q[0]),x1:Math.max(p[0],q[0]),top:H-(p[1]+q[1])/2,color:stroke.slice()});}
        path=[];cur=null;clip=false;rects=[];break;
      case 'f':case 'F':case 'f*':
        if(!clip)for(const r of rects){const p=toDev(r[0],r[1]),q=toDev(r[0]+r[2],r[1]+r[3]);
          if(Math.abs(p[1]-q[1])<1.5)lines.push({x0:Math.min(p[0],q[0]),x1:Math.max(p[0],q[0]),top:H-(p[1]+q[1])/2,color:fill.slice()});}
        path=[];cur=null;clip=false;rects=[];break;
      case 'n':path=[];cur=null;clip=false;rects=[];break;
    }
  }
  return {width:W,height:H,chars,lines};
}
async function readAll(u8){
  const rd=new Reader(u8); await rd.init(); const pages=await rd.pages(), out=[];
  for(const p of pages) out.push(await readPage(rd,p));
  return out;
}
return {readAll};
})();

// Text of a PDF as one string. Bills from the Legislature's drafting system carry line numbers in the
// left margin, a running header and a page number; those rows are dropped. Any other PDF is read as is.
//
// Redline marks are read too: underlined words are new, struck-through words are deleted, and words
// that are both count as nothing (new text already struck). They are written into `marked` as private-use
// characters (see marks.js). `text` is the same without the marks and WITHOUT the deleted words, which is
// how the bill would read if enacted. Returns { text, marked, pages, struckLines, insertedLines }.
export async function pdfToText(u8) {
  const pages = await PDFR.readAll(u8);
  const UL = 8.3, ST = 4.6, TOL = 1.4;
  const out = [];
  let struckLines = 0, insertedLines = 0;
  const rowsOf = (pg) => {
    const chars = pg.chars.slice().sort((a, b) => a.top - b.top || a.x0 - b.x0);
    const rows = [];
    for (const c of chars) {
      const r = rows[rows.length - 1];
      if (r && Math.abs(c.top - r.top) < 1.0) r.cs.push(c);
      else rows.push({ top: c.top, cs: [c] });
    }
    for (const r of rows) r.cs.sort((a, b) => a.x0 - b.x0);
    return rows;
  };
  const numbered = (row) => {
    const n = row.cs.filter((c) => c.x1 <= 90);
    return n.length > 0 && /^\d+$/.test(n.map((c) => c.text).join(""));
  };
  const allRows = pages.map(rowsOf);
  const total = allRows.reduce((n, r) => n + r.length, 0);
  const withNumbers = allRows.reduce((n, r) => n + r.filter(numbered).length, 0);
  const draftingLayout = total > 0 && withNumbers / total >= 0.5;

  pages.forEach((pg, pi) => {
    for (const row of allRows[pi]) {
      const top = Math.round(row.top);
      let cs = row.cs;
      if (top > 750) continue; // page footer
      if (draftingLayout) {
        if (top < 55) continue; // running header
        if (!numbered(row)) continue; // not a numbered text line
        cs = cs.filter((c) => c.x0 >= 90);
      }
      // per-character flags: 1 = new, 2 = deleted, 0 = plain or both
      const flagOf = (c) => {
        const mid = (c.x0 + c.x1) / 2;
        const hit = (off) => pg.lines.some((l) => Math.abs(l.top - (c.top + off)) < TOL && l.x0 - 1 <= mid && mid <= l.x1 + 1);
        const u = hit(UL), s = hit(ST);
        return u && s ? 3 : s ? 2 : u ? 1 : 0;
      };
      let t = "", px = null, prev = 0, any2 = false, any1 = false;
      const items = [];
      for (const c of cs) {
        if (px !== null && c.x0 - px > 2 && c.text !== " ") items.push({ text: " ", f: null });
        items.push({ text: c.text, f: c.text.trim() ? flagOf(c) : null });
        px = c.x1;
      }
      // a space takes the flag of its neighbours when they agree
      for (let i = 0; i < items.length; i++) {
        if (items[i].f !== null) continue;
        let a = i - 1; while (a >= 0 && items[a].f === null) a--;
        let b = i + 1; while (b < items.length && items[b].f === null) b++;
        items[i].f = a >= 0 && b < items.length && items[a].f === items[b].f ? items[a].f : 0;
      }
      let cur = 0;
      const open = (f) => (f === 1 ? INS_START : f === 2 ? DEL_START : "");
      const close = (f) => (f === 1 ? INS_END : f === 2 ? DEL_END : "");
      for (const it of items) {
        const f = it.f === 3 ? 4 : it.f; // 4: new but struck, dropped
        if (f === 4) { if (cur) { t += close(cur); cur = 0; } continue; }
        if (f !== cur) { t += close(cur) + open(f); cur = f; }
        if (f === 2) any2 = true; else if (f === 1) any1 = true;
        t += it.text;
      }
      t += close(cur);
      t = t.replace(/\s+/g, " ").trim();
      if (!withoutMarks(t).trim()) continue;
      if (any2) struckLines++;
      if (any1) insertedLines++;
      out.push(t);
    }
    out.push("");
  });
  const marked = out.join("\n").trim();
  const text = withoutMarks(marked.replace(new RegExp(DEL_START + "[^" + DEL_END + "]*" + DEL_END, "g"), ""))
    .replace(/[ \t]{2,}/g, " ");
  return { text, marked, pages: pages.length, struckLines, insertedLines };
}
