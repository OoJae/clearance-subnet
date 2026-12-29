// Two lengths of cloth, each woven from a real seal, and the clear space between them. Plain WebGL2, no library.
// Everything on screen is a function of one state (see REST) and of time, so a scene can run backwards and be tested.
import { outline } from './weave.js';

export const W = 852, H = 763;              // threads across, threads down: one crossing for each of 650,076 rows
const S = 100;                              // threads in one unit of length

export const REST = {
  cx: 0, cy: 0, view: 9,                    // the camera: what it looks at, and how much width it sees
  gap: .5,                                  // the clear space, in units
  fold: 1, flatR: 0,                        // 1 hangs in folds, 0 lies flat (flatR: the right cloth on its own)
  light: .3, low: .42, key: 1,              // where the light comes from, how low it stands, how strong it is
  bx: 0, bw: 3, band: 0,                    // a band of light: where it stands, how wide it is, how much of the light it is
  dye: 1,                                   // 1 is dyed, 0 is raw cloth: a replay was never sealed
  shine: 1,                                 // the gleam of satin
  lenL: 1, lenR: 1,                         // length of each cloth
  hole: 0, hx: 426.5, hy: 380.5,            // one crossing opened: its radius in threads, and which one
  lock: 0, turn: 0,                         // 1 makes the two inner edges exactly straight; how far the cloth is turned round
  shade: 1, px: 0, py: 0, press: 0, sway: 1, plain: 0,
};

const COMMON = `#version 300 es
precision highp float; precision highp int;
uniform vec4 uCam; uniform vec2 uRes; uniform vec4 uLight; uniform vec4 uPanel; uniform vec4 uMisc; uniform vec4 uHole; uniform vec4 uPoint; uniform float uTime; uniform vec2 uTurn;
const float PI2=6.2831853;`;

const VERT = COMMON + `
layout(location=0) in vec2 aUV; out vec3 vPos; out vec3 vN; out vec3 vTu; out vec3 vTv; out vec2 vT; out float vSh; out float vAo;
// uPanel: side (-1 left, 1 right), fold, length, gap. A panel hangs from its inner edge outwards, so that the clear space stays put.
float hash(float n){return fract(sin(n*91.7)*4375.5);}
vec2 drape(float a,float b,float f,float seed,float t){
  float ph=a*.92+.36*sin(a*1.15+seed)+.17*sin(a*2.7+seed*1.7)+.10*sin(b*.42+a*.55+seed+t*.31)+.03*sin(b*1.15-a*.8+t*.47);
  float p=ph*PI2, dep=mix(.62,1.12,smoothstep(0.,6.,b))*(.78+.32*sin(a*.83+seed*2.));
  float A=.235*f*dep, B=.045*f*dep, q=p*2.+1.2+.6*sin(b*.4+seed);
  return vec2(a*mix(1.,.70,f)-A*.92*sin(p)-B*.6*sin(q)+f*.03*sin(b*.6+seed+t*.27)*smoothstep(0.,5.,b), A*cos(p)+B*cos(q)+f*.05*sin(b*.9+a*.35+seed+t*.22));
}
vec3 at(vec2 q){
  float side=uPanel.x, f=uPanel.y, seed=side*2.1+3., t=uTime*uMisc.w;
  vec2 g=drape(q.x,q.y,f,seed,t); if(uTurn.y>0.) g-=drape(0.,q.y,f,seed,t)*vec2(1.,exp(-q.x*3.))*uTurn.y;
  vec3 P=vec3(side*(uPanel.w*.5+g.x),uCam.w-q.y*uPanel.z,g.y);
  vec2 d=(P.xy-uPoint.xy)/vec2(.95,1.25); P.z-=uPoint.z*exp(-dot(d,d))*.42*max(f,.18);
  P.x=uCam.x+(P.x-uCam.x)*uTurn.x; return P;
}
void main(){
  float w=${(W / S).toFixed(2)}, h=${(H / S).toFixed(2)};
  vec2 q=vec2(aUV.x*w,aUV.y*h);
  vec3 P=at(q), Pu=at(q+vec2(.012,0)), Pv=at(q+vec2(0,.02));
  vec3 U=normalize(Pu-P)*uPanel.x, V=normalize(P-Pv);
  vN=normalize(cross(U,V)); vTu=U; vTv=V; vPos=P;
  // threads are counted from the outer edge on the left cloth and from the inner edge on the right one
  float tu=uPanel.x<0.?(1.-aUV.x):aUV.x; vT=vec2(tu*${W}.,aUV.y*${H}.);
  vec3 L=normalize(uLight.xyz); float occ=0.; float dir=sign(L.x*uPanel.x);
  for(int i=1;i<=9;i++){ float s=float(i)*.085; vec3 Q=at(q+vec2(dir*s,0.)); float ray=P.z+abs(Q.x-P.x)*L.z/max(abs(L.x),.12); occ=max(occ,(Q.z-ray)/(.04+s*.16)); }
  vSh=1.-smoothstep(0.,1.,occ);
  float up=(at(q+vec2(.16,0.)).z+at(q-vec2(.16,0.)).z+at(q+vec2(.34,0.)).z+at(q-vec2(.34,0.)).z)*.25-P.z;
  vAo=clamp(1.-up*3.2,.16,1.);
  // perspective: the picture plane z=0 is uCam.z units wide
  float asp=uRes.x/uRes.y, D=uCam.z*2.05; vec2 e=(P.xy-uCam.xy); float k=D/(D-P.z);
  gl_Position=vec4(e.x*k/(uCam.z*.5),e.y*k/(uCam.z*.5/asp),-P.z*.02,1.);
}`;

const FRAG = COMMON + `
in vec3 vPos; in vec3 vN; in vec3 vTu; in vec3 vTv; in vec2 vT; in float vSh; in float vAo; out vec4 o;
uniform sampler2D uFig; uniform vec3 uWarp,uWeft,uGleam; uniform vec4 uText; uniform vec3 uBand;
float n2(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);vec4 h=fract(sin(vec4(0,1,57,58)+dot(i,vec2(1,57)))*43758.5);return mix(mix(h.x,h.y,f.x),mix(h.z,h.w,f.x),f.y);}
float figure(vec2 t){return texture(uFig,vec2((t.x-10.)/416.,(t.y-29.5)/352.)).r;}
bool top(vec2 c,float fig){float k=mod(c.x*3.+c.y,8.);return fig>.5?k>.5:k<.5;}
float gg(vec3 T,vec3 H,float n){float d=dot(T,H);return pow(max(0.,1.-d*d),n);}
void main(){
  vec2 t=vT; float cover=1.; vec2 hv=t-uHole.xy; float r=length(hv/vec2(1.,1.)), R=uHole.z;
  if(R>0.){ float k=R*.55+1.2; cover=clamp((r-R)/max(fwidth(r),1e-5)+.5,0.,1.); if(cover<=0.)discard; float rs=max(r-R,0.)+R-R*exp(-max(r-R,0.)/k); t=uHole.xy+hv/max(r,1e-4)*rs; }
  vec2 px=fwidth(vT); float fw=max(px.x,px.y);
  float yarn=1.-smoothstep(.10,.36,fw);                       // single threads show only when they are several pixels wide
  bool backside=uMisc.y>.5;
  vec2 c=floor(t); vec2 snap=mix(t,c+.5,yarn);
  float raw=figure(snap); float ew=clamp(fw/13.*1.6,.03,.5);
  float fig=yarn>.5?step(.5,raw):smoothstep(.5-ew,.5+ew,raw);
  float sel=step(t.x,9.)+step(${W - 9}.,t.x)+step(t.y,29.)+step(${H - 29}.,t.y); if(sel>0.)fig=0.;
  if(uMisc.z>.5)fig=0.;
  if(backside)fig=1.-fig;
  vec3 E=normalize(vec3((uCam.xy-vPos.xy)*.5,uCam.z*1.6)), N=normalize(vN),U=normalize(vTu),V=normalize(vTv); float behind=step(dot(N,E),0.); if(behind>.5)N=-N;
  vec3 warp=uWarp,weft=uWeft; float slub=(n2(vec2(t.x*.9,t.y*.013))-.5)*.16+(n2(vec2(t.x*.011,t.y*.8))-.5)*.12;
  vec3 col=mix(weft,warp,fig); float isWarp=fig, ao=1.;
  vec3 Ny=N;
  if(yarn>0.){
    bool up=top(c,fig); vec2 f=fract(t)-.5; bool upN=top(c+vec2(0,1),fig),upS=top(c-vec2(0,1),fig),upE=top(c+vec2(1,0),fig),upO=top(c-vec2(1,0),fig);
    float across=up?f.x:f.y, along=up?f.y:f.x; bool e1=up?upN:!upE, e2=up?upS:!upO;
    float dip=(e1?0.:smoothstep(.0,.5,along))+(e2?0.:smoothstep(.0,.5,-along));
    float tw=.5+.5*sin((along+across*.8)*PI2*2.);              // the twist of the yarn
    vec3 A=up?U:V,B=up?V:U; float cyl=across*1.75;
    Ny=normalize(N*sqrt(max(.05,1.-cyl*cyl))+A*cyl+B*((e1?0.:smoothstep(0.,.5,along))-(e2?0.:smoothstep(0.,.5,-along)))*.9);
    float edge=1.-smoothstep(.33,.5,abs(across)); ao=mix(1.,edge*(1.-.55*dip)*(.86+.14*tw),yarn);
    vec3 cy=up?warp:weft; col=mix(col,cy*1.12,yarn); isWarp=mix(isWarp,up?1.:0.,yarn); Ny=normalize(mix(N,Ny,yarn));
  } 
  col*=1.+slub;
  vec3 L=normalize(uLight.xyz), Hh=normalize(L+E);
  float nl=dot(Ny,L), dif=clamp((nl+.18)/1.18,0.,1.); dif*=dif*.35+.65; float sh=mix(.10,1.,vSh)*(1.-.8*behind);
  float fr=pow(1.-clamp(dot(Ny,E),0.,1.),3.);
  float bx=(vPos.x-uBand.x)/uBand.y, key=uLight.w*mix(1.,.34+1.05*exp(-bx*bx),uBand.z);
  vec3 lit=col*(dif*sh*1.06*key+.13+.06*N.y)*vAo*ao;
  // satin: the figure floats on the warp and gleams along it, the ground on the weft, so each lights up where the other is dull
  float s=mix(gg(U,Hh,26.)*.55,gg(V,Hh,34.)*pow(clamp(dot(N,Hh),0.,1.),5.),isWarp)*clamp(nl*1.7+.1,0.,1.)*sh*vAo*ao;
  vec3 gl=mix(col*3.4,uGleam,.22*isWarp+.05); lit+=gl*s*.66*uMisc.x*key; lit+=col*fr*.8*vAo*ao*vSh;
  if(R>0.){float q=(r-R)/(R*.5+.6); lit*=mix(.42,1.,smoothstep(0.,1.,q));}
  
  // behind text the cloth never gets brighter than white letters can stand
  vec2 sc=gl_FragCoord.xy/uRes; float m=(1.-smoothstep(uText.x,uText.y,sc.x))*(1.-smoothstep(uText.z,uText.w,sc.y)); float lum=dot(lit,vec3(.2126,.7152,.0722)); lit*=mix(1.,min(1.,.074/max(lum,1e-4)),m);
  o=vec4(pow(clamp(lit,0.,1.),vec3(1./2.2))+(n2(gl_FragCoord.xy*1.7)-.5)*.012,cover);
}`;

const PV = `#version 300 es
layout(location=0) in vec2 aUV; out vec2 v; void main(){v=aUV;gl_Position=vec4(aUV*2.-1.,.999,1.);}`;
const PF = `#version 300 es
precision highp float; in vec2 v; out vec4 o; uniform vec4 uL,uR; uniform vec3 uPaper; uniform vec2 uSpan; uniform vec4 uAt; uniform vec2 uShade;
float box(vec2 p,vec4 b){ vec2 c=(b.xy+b.zw)*.5, h=(b.zw-b.xy)*.5, d=abs(p-c)-h; return length(max(d,0.))+min(max(d.x,d.y),0.); }
void main(){ vec2 p=(v-.5)*uSpan; float l=box(p-vec2(.10,-.12),uL), r=box(p-vec2(.10,-.12),uR);
 l=max(l,0.)/uShade.y; r=max(r,0.)/uShade.y; float d=.26*exp(-l*l*2.)+.07*exp(-l*.6)+.20*exp(-r*r*2.)+.05*exp(-r*.6);
 // inside an opened crossing the paper is lit, apart from the shadow of the rim
 float h=length(p-uAt.xy-vec2(.10,-.14)*uAt.z); if(uAt.z>0.&&length(p-uAt.xy)<uAt.z*1.3) d=.34*smoothstep(.62,1.,h/uAt.z);
 d*=uShade.x; o=vec4(uPaper*(1.-d)+vec3(.03,0.,.01)*d+(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233)))*43758.5453)-.5)/255.,1.); }`;

const lin = h => [1, 3, 5].map(i => Math.pow(parseInt(h.slice(i, i + 2), 16) / 255, 2.2));

export class Cloth {
  constructor(canvas, { left, right, paper = '#EDF0F3', warp = '#A3183A', weft = '#6E0F27', gleam = '#FFC9BE', rawWarp = '#A9A59F', rawWeft = '#8D8881', quality = 1, keep = false }) {
    const gl = this.gl = canvas.getContext('webgl2', { antialias: true, alpha: false, powerPreference: 'high-performance', failIfMajorPerformanceCaveat: !keep, preserveDrawingBuffer: keep });
    if (!gl) throw new Error('no WebGL2');
    this.canvas = canvas; this.colors = { warp: lin(warp), weft: lin(weft), gleam: lin(gleam), rawWarp: lin(rawWarp), rawWeft: lin(rawWeft), paper: [1, 3, 5].map(i => parseInt(paper.slice(i, i + 2), 16) / 255) };
    this.cloth = this.program(VERT, FRAG); this.bg = this.program(PV, PF);
    const nx = quality > .7 ? 420 : 260, ny = quality > .7 ? 72 : 48, v = [], ix = [];
    for (let y = 0; y <= ny; y++) for (let x = 0; x <= nx; x++) v.push(x / nx, y / ny);
    for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) { const a = y * (nx + 1) + x; ix.push(a, a + 1, a + nx + 1, a + 1, a + nx + 2, a + nx + 1); }
    this.grid = this.mesh(v, ix); this.quad = this.mesh([0, 0, 1, 0, 0, 1, 1, 1], [0, 1, 2, 1, 3, 2]);
    this.figs = [left, right].map(r => this.figure(r));
    gl.enable(gl.DEPTH_TEST); gl.enable(gl.SAMPLE_ALPHA_TO_COVERAGE); gl.depthFunc(gl.LEQUAL);
  }

  program(vs, fs) {
    const gl = this.gl, p = gl.createProgram();
    for (const [k, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const h = gl.createShader(k); gl.shaderSource(h, s); gl.compileShader(h); gl.attachShader(p, h);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('shader: ' + gl.getAttachedShaders(p).map(h => gl.getShaderInfoLog(h)).join(' ') + gl.getProgramInfoLog(p));
    const u = {};
    for (let i = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i--;) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
    return { p, u };
  }

  mesh(v, ix) {
    const gl = this.gl, a = gl.createVertexArray();
    gl.bindVertexArray(a);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(ix), gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    return { a, n: ix.length };
  }

  figure(root) {
    const gl = this.gl, c = document.createElement('canvas'), n = c.width = c.height = 512, g = c.getContext('2d');
    g.fillStyle = '#000'; g.fillRect(0, 0, n, n); g.scale(n / 64, n / 64); g.filter = 'blur(1.6px)'; g.fillStyle = '#fff'; g.fill(new Path2D(outline(root)));
    const t = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.REPEAT], [gl.TEXTURE_WRAP_T, gl.REPEAT]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    const x = gl.getExtension('EXT_texture_filter_anisotropic'); if (x) gl.texParameterf(gl.TEXTURE_2D, x.TEXTURE_MAX_ANISOTROPY_EXT, 8);
    return t;
  }

  // Where a crossing lies when the left cloth is flat: put the camera there to look at it.
  static spot(s) { return { cx: -(s.gap / 2 + (W - s.hx) / S), cy: H / S / 2 - s.hy / S }; }

  size(w, h, dpr) {
    w = Math.round(w * dpr); h = Math.round(h * dpr);
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
  }

  // `text` is the part of the screen that carries white words: [full until x, none from x, full until y, none from y]
  draw(state, time = 0, text = [0, 0.001, 0, 0.001]) {
    const s = { ...REST, ...state }, gl = this.gl, w = this.canvas.width, h = this.canvas.height, C = this.colors;
    gl.viewport(0, 0, w, h); gl.clearColor(...C.paper, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const k = Math.max(Math.abs(Math.cos(Math.PI * s.turn)), .002), X = x => (x - s.cx) * k, top = H / S / 2 - s.cy, wide = f => W / S * (1 - .3 * f), fr = s.fold * (1 - s.flatR), b = this.bg.u, hang = .06 * s.fold * (1 - s.lock);
    gl.useProgram(this.bg.p); gl.uniform3f(b.uPaper, ...C.paper); gl.uniform2f(b.uSpan, s.view, s.view * h / w); gl.uniform2f(b.uShade, s.shade * Math.min(1, .3 + s.gap * .5), Math.min(.5, .06 + s.gap * .11));
    gl.uniform4f(b.uAt, -(s.gap / 2 + (W - s.hx) / S) - s.cx, H / S / 2 - s.hy / S - s.cy, s.hole / S, 0);
    gl.uniform4f(b.uL, X(-s.gap / 2 - wide(s.fold)), top - H / S * s.lenL, X(-s.gap / 2 - hang), top); gl.uniform4f(b.uR, X(s.gap / 2 + hang), top - H / S * s.lenR, X(s.gap / 2 + wide(fr)), top);
    gl.bindVertexArray(this.quad.a); gl.drawElements(gl.TRIANGLES, this.quad.n, gl.UNSIGNED_SHORT, 0);
    const { p, u } = this.cloth;
    gl.useProgram(p); gl.bindVertexArray(this.grid.a);
    gl.uniform4f(u.uCam, s.cx, s.cy, s.view, H / S / 2); gl.uniform2f(u.uRes, w, h);
    const az = s.light * Math.PI; gl.uniform4f(u.uLight, -Math.cos(az), .34, Math.max(.05, s.low) * 1.5, s.key);
    const turn = Math.cos(Math.PI * s.turn); gl.uniform2f(u.uTurn, Math.max(Math.abs(turn), .002), s.lock); gl.uniform4f(u.uMisc, s.shine, s.turn > .5 ? 1 : 0, s.plain, s.sway); gl.uniform1f(u.uTime, time); gl.uniform4f(u.uPoint, s.px, s.py, s.press, 0);
    gl.uniform4f(u.uText, ...text); gl.uniform3f(u.uBand, s.bx, s.bw, s.band);
    const raw = (a, b) => a.map((v, i) => b[i] + (v - b[i]) * s.dye); gl.uniform3f(u.uWarp, ...raw(C.warp, C.rawWarp)); gl.uniform3f(u.uWeft, ...raw(C.weft, C.rawWeft)); gl.uniform3f(u.uGleam, ...C.gleam); gl.uniform1i(u.uFig, 0);
    for (const side of [0, 1]) {
      const f = side ? s.fold * (1 - s.flatR) : s.fold;
      gl.bindTexture(gl.TEXTURE_2D, this.figs[side]);
      gl.uniform4f(u.uPanel, side ? 1 : -1, f, side ? s.lenR : s.lenL, s.gap); gl.uniform4f(u.uHole, s.hx, s.hy, side ? 0 : s.hole, 0);
      gl.drawElements(gl.TRIANGLES, this.grid.n, gl.UNSIGNED_SHORT, 0);
    }
  }
}
