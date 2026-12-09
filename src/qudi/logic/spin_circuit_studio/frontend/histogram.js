/* Idealized, hardware-independent probability histogram; never represents measured data. */
'use strict';
(() => {
  const complex = (re, im=0) => [re, im];
  const mul = (a,b) => [a[0]*b[0]-a[1]*b[1], a[0]*b[1]+a[1]*b[0]];
  const add = (a,b) => [a[0]+b[0], a[1]+b[1]];
  const sub = (a,b) => [a[0]-b[0], a[1]-b[1]];
  const phase = a => complex(Math.cos(a),Math.sin(a));
  function simulate(circ) {
    const n=circ.qubits;
    if (n<1 || n>4) return null;
    const size=1<<n, a=Array.from({length:size}, (_,i)=>complex(Number(i===0))), gates=[...circ.gates].sort((a,b)=>a.col-b.col || a.row-b.row);
    function one(q,m,control=null) {
      const bit=1<<q;
      for(let i=0;i<size;i++) if (!(i&bit) && (control===null || (i&(1<<control)))) {
        const j=i|bit, x=a[i],y=a[j];
        a[i]=add(mul(m[0],x),mul(m[1],y));
        a[j]=add(mul(m[2],x),mul(m[3],y));
      }
    }
    function rx(t,ctrl=null,q=0) { const c=Math.cos(t/2),s=Math.sin(t/2);one(q,[complex(c),complex(0,-s),complex(0,-s),complex(c)],ctrl); }
    function ry(t,ctrl=null,q=0) { const c=Math.cos(t/2),s=Math.sin(t/2);one(q,[complex(c),complex(-s),complex(s),complex(c)],ctrl); }
    function rz(t,ctrl=null,q=0) {one(q,[phase(-t/2),complex(0),complex(0),phase(t/2)],ctrl);}
    for (const g of gates) {
      const q=g.row, t=g.target, theta=Number(g.angle ?? Math.PI/2), typ=g.type;
      if (typ==='rx')rx(theta,null,q);
      else if(typ==='ry')ry(theta,null,q);
      else if(typ==='rz')rz(theta,null,q);
      else if(typ==='x')one(q,[complex(0),complex(1),complex(1),complex(0)]);
      else if(typ==='y')one(q,[complex(0),complex(0,-1),complex(0,1),complex(0)]);
      else if(typ==='z')one(q,[complex(1),complex(0),complex(0),complex(-1)]);
      else if(typ==='h')one(q,[complex(1/Math.sqrt(2)),complex(1/Math.sqrt(2)),complex(1/Math.sqrt(2)),complex(-1/Math.sqrt(2))]);
      else if(typ==='s' || typ==='sdg' || typ==='t' || typ==='tdg')rz({s:Math.PI/2,sdg:-Math.PI/2,t:Math.PI/4,tdg:-Math.PI/4}[typ],null,q);
      else if(typ==='cx')one(t,[complex(0),complex(1),complex(1),complex(0)],q);
      else if(typ==='cy')one(t,[complex(0),complex(0,-1),complex(0,1),complex(0)],q);
      else if(typ==='cz')one(t,[complex(1),complex(0),complex(0),complex(-1)],q);
      else if(typ==='ch')one(t,[complex(1/Math.sqrt(2)),complex(1/Math.sqrt(2)),complex(1/Math.sqrt(2)),complex(-1/Math.sqrt(2))],q);
      else if(typ==='crz')rz(theta,q,t);
      else if(typ==='swap') {const x=1<<q,y=1<<t;for(let i=0;i<size;i++)if(!(i&x)&&(i&y)){const j=(i^x)^y;[a[i],a[j]]=[a[j],a[i]];}}
      else if(typ==='ddrf') {
        // Conditionally rotate the nuclear target by ±angle. First act on control=1,
        // then on control=0 using X-conjugation of the control bit.
        const dir=theta*(g.sign || 1),axis=g.axis || 'x';
        if(axis==='x')rx(-dir,q,t);else ry(-dir,q,t);
        one(q,[complex(0),complex(1),complex(1),complex(0)]);
        if(axis==='x')rx(dir,q,t);else ry(dir,q,t);
        one(q,[complex(0),complex(1),complex(1),complex(0)]);
      }
      else if(typ==='barrier'||typ==='id'||typ==='measure'){} // no readout model
      else return null;  // reset and unsupported operations are not unitary
    }
    return a.map(v=>v[0]*v[0]+v[1]*v[1]);
  }
  function render() {
    const el=document.getElementById('studio-histogram');if(!el)return;
    let circ;
    try {circ=JSON.parse(window.SpinStudioGetCircuit?.() || '{}');}catch {circ=null;}
    const values=circ&&simulate(circ);
    if(!values){el.textContent='Ideal-state preview available for 1–4 qubits with supported unitary gates. Measurements and reset are not simulated.';return;}
    const n=circ.qubits;el.replaceChildren();
    values.forEach((v,i)=>{
      const label='|'+i.toString(2).padStart(n,'0').split('').reverse().join('')+'⟩';
      const col=document.createElement('div');col.className='hist-col';
      const val=document.createElement('small');val.textContent=(100*v).toFixed(1)+'%';
      const track=document.createElement('div');track.className='hist-track';
      const bar=document.createElement('div');bar.className='hist-bar';bar.style.height=(100*Math.max(0,Math.min(1,v)))+'%';
      bar.title=label+' · '+(100*v).toFixed(2)+'%';
      track.append(bar);
      const text=document.createElement('span');text.textContent=label;
      col.append(val,track,text);el.append(col);
    });
  }
  window.SpinStudioHistogram={render,simulate};
  document.addEventListener('DOMContentLoaded',()=>document.getElementById('hist-refresh')?.addEventListener('click',render));
})();
