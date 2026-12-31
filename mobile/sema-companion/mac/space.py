#!/usr/bin/env python3
"""The room as the phone walked it (sense/Space.kt writes it), as a page to turn with the mouse.

usage: space.py ROOM PAGE.html [ORGAN=name ...]   the names by which bodies are shown
"""
import base64, html, json, sys, time

def read(data):
    head, _, body = data.partition(b"\n\n")
    lines = [l.split("|") for l in head.decode().split("\n")]
    first, cells = lines[0], int(lines[-1][1])
    if first[:2] != ["space", "1"] or len(body) != cells * 9: raise ValueError("not a room")
    at, cube, north, place = int(first[2]), int(first[3]) / 1000, float(first[4]), first[5]
    long, wide, high, floor = map(float, first[6:10])
    stands = [dict(kind=k, name=n, sure=float(s), at=[float(x), float(y), float(z)]) for k, n, s, x, y, z in lines[1:-1]]
    return dict(at=at, cube=cube, north=north, place=place, size=[long, wide, high], floor=floor, cells=cells, stands=stands), body

PAGE = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>The room</title>
<style>body{margin:0;background:#0b0f14;color:#dce5ee;font:14px system-ui;overflow:hidden}canvas{display:block;width:100vw;height:100vh;cursor:grab;touch-action:none}
#a{position:fixed;left:18px;top:14px;pointer-events:none}h1{font-size:19px;margin:0 0 4px}p{margin:0;color:#8a98a8}label{pointer-events:auto;display:block;margin-top:8px;color:#8a98a8}</style>
<canvas id="c"></canvas><div id="a"><h1>TITLE</h1><p>WHEN</p><label><input type="checkbox" id="roof"> show what is above two metres</label></div>
<script>
const R=ROOM, raw=Uint8Array.from(atob("CELLS"),c=>c.charCodeAt(0)), view=new DataView(raw.buffer), n=R.cells, P=new Float32Array(n*3), C=new Uint32Array(n);
for(let i=0;i<n;i++){for(let k=0;k<3;k++)P[i*3+k]=(view.getInt16(i*9+k*2)+.5)*R.cube;C[i]=0xff000000|raw[i*9+8]<<16|raw[i*9+7]<<8|raw[i*9+6]}
const mid=k=>{const a=Array.from({length:n},(_,i)=>P[i*3+k]).sort((a,b)=>a-b);return a[n>>1]||0}, M=[mid(0),R.floor+1,mid(2)];
let turn=.6,tilt=.6,near=1,still=false;const c=document.getElementById("c"),g=c.getContext("2d"),roof=document.getElementById("roof");roof.onchange=()=>draw();
function draw(){const s=Math.min(devicePixelRatio,2)*.75,W=c.width=innerWidth*s|0,H=c.height=innerHeight*s|0,im=g.createImageData(W,H),px=new Uint32Array(im.data.buffer).fill(0xff140f0b),D=new Float32Array(W*H).fill(1e9);
const ct=Math.cos(turn),st=Math.sin(turn),cp=Math.cos(tilt),sp=Math.sin(tilt),lens=Math.min(W,H)*1.1,off=Math.max(2,Math.hypot(R.size[0],R.size[1]))*1.35/near,top=roof.checked?1e9:R.floor+2;
const see=(x,y,z)=>{const dx=x-M[0],dy=y-M[1],dz=z-M[2],a=dx*ct+dz*st,b=dz*ct-dx*st,u=dy*cp-b*sp,f=off-(b*cp+dy*sp);return f<.2?null:[W/2+a/f*lens,H/2-u/f*lens,f]};
for(let i=0;i<n;i++){if(P[i*3+1]>top)continue;const q=see(P[i*3],P[i*3+1],P[i*3+2]);if(!q)continue;const h=Math.max(1,R.cube/q[2]*lens*.6|0),X=q[0]|0,Y=q[1]|0;
for(let y=Math.max(0,Y-h);y<=Math.min(H-1,Y+h);y++)for(let x=Math.max(0,X-h);x<=Math.min(W-1,X+h);x++)if(q[2]<D[y*W+x]){D[y*W+x]=q[2];px[y*W+x]=C[i]}}
g.putImageData(im,0,0);g.font=`${15*s}px system-ui`;for(const o of R.stands){const q=see(...o.at);if(!q)continue;const b=o.kind=="body";g.fillStyle=b?"#e8c069":"#7fd8c8";g.beginPath();g.arc(q[0],q[1],(b?8:4)*s,0,7);g.fill();g.fillText(o.name,q[0]+11*s,q[1]+5*s)}
const w=-R.north*Math.PI/180,a=see(M[0],R.floor,M[2]),L=Math.max(...R.size)/2+.4,b=see(M[0]+Math.sin(w)*L,R.floor,M[2]-Math.cos(w)*L);if(a&&b){g.fillStyle="#ce7b91";g.fillText("N",b[0],b[1])}}
const hands=new Map;c.onpointerdown=e=>{c.setPointerCapture(e.pointerId);hands.set(e.pointerId,[e.clientX,e.clientY]);still=true};c.onpointerup=c.onpointercancel=e=>hands.delete(e.pointerId);
c.onpointermove=e=>{const o=hands.get(e.pointerId);if(!o)return;if(hands.size==1){turn+=(e.clientX-o[0])/200;tilt=Math.max(-.3,Math.min(1.55,tilt+(e.clientY-o[1])/200))}else{const p=[...hands].find(h=>h[0]!=e.pointerId)[1],d=(a)=>Math.hypot(a[0]-p[0],a[1]-p[1]);near=Math.max(.5,Math.min(6,near*d([e.clientX,e.clientY])/Math.max(1,d(o))))}hands.set(e.pointerId,[e.clientX,e.clientY]);draw()};
c.onwheel=e=>{e.preventDefault();still=true;near=Math.max(.5,Math.min(6,near*Math.exp(-e.deltaY/500)));draw()};onresize=draw;draw();
if(!matchMedia("(prefers-reduced-motion: reduce)").matches)setInterval(()=>{if(!still){turn+=.008;draw()}},50);
</script></html>"""

def page(data, names):
    room, cells = read(data)
    for one in room["stands"]: one["name"] = names.get(one["name"], one["name"])
    long, wide, high = room["size"]
    title = f"{room['place'] or 'The room'}: {long:.1f} × {wide:.1f} m, {high:.1f} m high"
    said = {"TITLE": html.escape(title), "WHEN": f"walked {time.strftime('%-d %B, %H:%M', time.localtime(room['at']))} · {room['cells']:,} cubes of {room['cube'] * 100:.0f} cm · drag to turn, scroll to come nearer",
            "ROOM": json.dumps(room).replace("<", "\\u003c"), "CELLS": base64.b64encode(cells).decode()}
    import re
    return re.sub("|".join(said), lambda m: said[m[0]], PAGE)

if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f: made = page(f.read(), dict(a.split("=", 1) for a in sys.argv[3:]))
    with open(sys.argv[2], "w") as f: f.write(made)
